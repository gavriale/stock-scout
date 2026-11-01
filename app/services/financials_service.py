from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.sec import SecFilingClient
from app.core.exceptions import CompanyNotFoundError, FilingNotFoundError
from app.models.company import Company
from app.models.filing import Filing
from app.models.financial_fact import FinancialFact
from app.repositories import company_repo, fact_repo, filing_repo
from app.services.config_loader import load_financial_metrics_config
from app.services.xbrl_facts import ExtractedFact, extract_facts, extract_quarterly_facts


@dataclass
class LatestQuarter:
    """The newest quarterly report whose figures are stored."""

    form: str  # "10-Q"
    fiscal_period: str | None  # "Q1".."Q3"
    period_end: date
    accession: str | None
    filed: date | None


@dataclass
class FinancialsResult:
    company: Company
    filing: Filing
    facts: list[FinancialFact]
    metrics_missing: list[str]  # annual metrics with no value; a missing quarter is not "missing"
    already_ingested: bool  # figures were already stored before this call
    latest_quarter: LatestQuarter | None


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
    # Reload the two objects the route still reads: a commit marks loaded objects stale,
    # and this runs in a worker thread, so the event loop never makes the query itself.
    db.refresh(company)
    db.refresh(filing)
    facts = fact_repo.get_for_filing(db, filing.id)
    annual = [f for f in facts if f.source_form == "10-K"]
    found = {f.metric for f in annual}
    config = load_financial_metrics_config()
    return FinancialsResult(
        company=company,
        filing=filing,
        facts=facts,
        metrics_missing=[m.name for m in config.metrics if m.name not in found],
        already_ingested=already_ingested,
        latest_quarter=_latest_quarter(facts),
    )


def _latest_quarter(facts: list[FinancialFact]) -> LatestQuarter | None:
    quarterly = [f for f in facts if f.source_form != "10-K"]
    if not quarterly:
        return None
    newest = max(quarterly, key=lambda f: f.period_end)
    return LatestQuarter(
        form=newest.source_form,
        fiscal_period=newest.fiscal_period,
        period_end=newest.period_end,
        accession=newest.source_accession,
        filed=newest.source_filed,
    )


async def ingest_financials(
    db: Session, sec_client: SecFilingClient, ticker: str
) -> FinancialsResult:
    """Fetch SEC's structured XBRL numbers for the company and keep the configured
    metrics (cash, debt, revenue, ...): the annual figures from the stored 10-K,
    and the figures of the latest quarterly report (10-Q) filed after it.

    Why not read the numbers out of the 10-K text: the parser flattens HTML
    tables into plain lines (column headers get separated from their numbers)
    and deliberately skips Item 8. XBRL is the same data in structured form,
    already labelled with the period and the filing it belongs to.

    Unlike filing ingestion, this fetches again every time (one request to SEC)
    and replaces what was stored. The annual figures cannot change, but a new
    10-Q appears every quarter, and a stored copy would never pick it up. The
    result is that a brief's cache key (which covers the figures) changes by
    itself when a new quarter arrives.
    """
    company, filing = await run_in_threadpool(_company_and_filing, db, ticker)
    existing = await run_in_threadpool(fact_repo.get_for_filing, db, filing.id)

    payload = await sec_client.get_company_facts(company.cik)
    config = load_financial_metrics_config()
    annual = extract_facts(payload, filing.accession_number, config)
    facts: list[ExtractedFact] = list(annual.facts)
    if annual.fiscal_year_end is not None:
        facts += extract_quarterly_facts(payload, config, annual.fiscal_year_end).facts

    await run_in_threadpool(fact_repo.replace_facts, db, filing.id, facts)
    await run_in_threadpool(db.commit)
    return await run_in_threadpool(_build_result, db, company, filing, bool(existing))


def get_financials(db: Session, ticker: str) -> FinancialsResult:
    """Stored facts for the company's latest ingested 10-K (sync: DB only)."""
    company, filing = _company_and_filing(db, ticker)
    return _build_result(db, company, filing, True)
