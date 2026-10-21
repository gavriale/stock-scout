from dataclasses import dataclass

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.sec import SecFilingClient
from app.core.exceptions import CompanyNotFoundError, FilingNotFoundError
from app.models.company import Company
from app.models.filing import Filing
from app.models.financial_fact import FinancialFact
from app.repositories import company_repo, fact_repo, filing_repo
from app.services.config_loader import load_financial_metrics_config
from app.services.xbrl_facts import extract_facts


@dataclass
class FinancialsResult:
    company: Company
    filing: Filing
    facts: list[FinancialFact]
    metrics_missing: list[str]
    already_ingested: bool


def _company_and_filing(db: Session, ticker: str) -> tuple[Company, Filing]:
    company = company_repo.get_by_ticker(db, ticker)
    if company is None:
        raise CompanyNotFoundError(f"Unknown ticker '{ticker.upper()}' -- is it in the seed lists?")
    filing = filing_repo.get_latest_for_company(db, company.id)
    if filing is None:
        # The numbers are tied to a specific stored filing, so they can be
        # cited against the same document the narrative text came from.
        raise FilingNotFoundError(
            f"No 10-K ingested for {company.ticker} yet -- POST /companies/{company.ticker}"
            "/filings/ingest first"
        )
    return company, filing


def _build_result(
    db: Session, company: Company, filing: Filing, already_ingested: bool
) -> FinancialsResult:
    facts = fact_repo.get_for_filing(db, filing.id)
    found = {f.metric for f in facts}
    config = load_financial_metrics_config()
    return FinancialsResult(
        company=company,
        filing=filing,
        facts=facts,
        metrics_missing=[m.name for m in config.metrics if m.name not in found],
        already_ingested=already_ingested,
    )


async def ingest_financials(
    db: Session, sec_client: SecFilingClient, ticker: str
) -> FinancialsResult:
    """Fetch SEC's structured XBRL numbers for the company's latest stored
    10-K and keep the configured metrics (cash, debt, revenue, ...).

    Why not read the numbers out of the 10-K text: the parser flattens HTML
    tables into plain lines (column headers get separated from their numbers)
    and deliberately skips Item 8. XBRL is the same data in structured form,
    already labelled with the period and the filing it belongs to.

    Idempotent like filing ingestion: if facts are already stored for this
    filing, SEC is not called again.
    """
    company, filing = await run_in_threadpool(_company_and_filing, db, ticker)

    existing = await run_in_threadpool(fact_repo.get_for_filing, db, filing.id)
    if existing:
        return await run_in_threadpool(_build_result, db, company, filing, True)

    payload = await sec_client.get_company_facts(company.cik)
    extraction = extract_facts(payload, filing.accession_number, load_financial_metrics_config())
    await run_in_threadpool(fact_repo.replace_facts, db, filing.id, extraction.facts)
    await run_in_threadpool(db.commit)
    return await run_in_threadpool(_build_result, db, company, filing, False)


def get_financials(db: Session, ticker: str) -> FinancialsResult:
    """Stored facts for the company's latest ingested 10-K (sync: DB only)."""
    company, filing = _company_and_filing(db, ticker)
    return _build_result(db, company, filing, True)
