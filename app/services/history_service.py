"""The valuation report's Step 1 (data) and Step 2 (history) for one company.

`assemble_history` is the pure part (payload in, report out). `build_history` fetches SEC's
company-facts payload for a known company and calls it. Nothing is stored: the figures are read
fresh each time, one request to SEC, the same way ingest_financials gets a new quarter.
"""

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.sec import SecFilingClient
from app.core.exceptions import CompanyNotFoundError
from app.repositories import company_repo
from app.services.config_loader import load_valuation_history_config
from app.services.config_models import ValuationHistoryConfig
from app.services.history_anomalies import Anomaly, detect_anomalies
from app.services.history_calc import Block, Growth, analyse, build_columns
from app.services.history_facts import HistoryFacts, extract_history


@dataclass
class DataRow:
    item: str
    value: str | None
    source: str | None
    as_of: date | None
    missing: bool = False
    note: str | None = None


@dataclass
class ColumnReport:
    label: str
    inputs: dict[str, float | None]
    derived: dict[str, float | None]


@dataclass
class HistoryReport:
    ticker: str
    company_name: str
    units: str
    fiscal_years: list[str]
    data_title: str
    data_what_we_do: str
    data_why: str
    data_transition: str
    data_table: list[DataRow]
    anomalies: list[Anomaly]
    columns: list[ColumnReport]
    growth: list[Growth]
    blocks: list[Block]
    metrics_missing: list[str]
    notes: list[str] = field(default_factory=list)


def assemble_history(
    ticker: str, company_name: str, payload: dict[str, Any], config: ValuationHistoryConfig
) -> HistoryReport:
    facts = extract_history(payload, config)
    columns, notes = build_columns(facts)
    analysis = analyse(columns, config, notes)
    anomalies = detect_anomalies(columns, analysis.derived, config.thresholds)
    text = config.blocks["1"]
    return HistoryReport(
        ticker=ticker,
        company_name=company_name,
        units="billions of dollars; shares in billions",
        fiscal_years=[c.label for c in columns if c.label != "TTM"],
        data_title=text.title,
        data_what_we_do=text.what_we_do,
        data_why=text.why,
        data_transition=text.transition,
        data_table=_data_table(facts, columns),
        anomalies=anomalies,
        columns=[
            ColumnReport(
                label=c.label,
                inputs={k: v for k, v in asdict(c).items() if k != "label"},
                derived=asdict(analysis.derived[c.label]),
            )
            for c in columns
        ],
        growth=analysis.growth,
        blocks=analysis.blocks,
        metrics_missing=facts.metrics_missing,
        notes=notes,
    )


def _data_table(facts: HistoryFacts, columns: list[Any]) -> list[DataRow]:
    years = [c.label for c in columns if c.label != "TTM"]
    has_ttm = any(c.label == "TTM" for c in columns)
    latest_end = facts.quarter_end or (
        facts.fiscal_year_ends[max(facts.fiscal_year_ends)] if facts.fiscal_year_ends else None
    )
    span = f"{years[0]}–{years[-1]} annual" + (
        " and the last four quarters (TTM)" if has_ttm else ""
    )
    rows = [
        DataRow(
            item="Income statement, cash flow, balance sheet",
            value=span if years else None,
            source="SEC XBRL company facts (data.sec.gov)" if years else None,
            as_of=latest_end,
            missing=not years,
            note=None if years else "SEC has no annual figures for this company.",
        ),
        # No price source exists yet: the market-data clients return fundamentals, not a quote.
        DataRow(
            item="Price",
            value=None,
            source=None,
            as_of=None,
            missing=True,
            note="No price source is configured for the report yet.",
        ),
    ]
    cover = facts.cover_shares
    rows.append(
        DataRow(
            item="Shares outstanding (cover page)",
            value=None if cover is None else f"{int(cover.value):,}",
            source=None if cover is None else f"cover page ({cover.tag})",
            as_of=None if cover is None else cover.end,
            missing=cover is None,
            note=None if cover is not None else "SEC has no cover-page share count.",
        )
    )
    return rows


async def build_history(db: Session, sec_client: SecFilingClient, ticker: str) -> HistoryReport:
    company = await run_in_threadpool(company_repo.get_by_ticker, db, ticker)
    if company is None:
        raise CompanyNotFoundError(f"Unknown ticker '{ticker.upper()}' -- is it in the seed lists?")
    payload = await sec_client.get_company_facts(company.cik)
    return assemble_history(company.ticker, company.name, payload, load_valuation_history_config())
