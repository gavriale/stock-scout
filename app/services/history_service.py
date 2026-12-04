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

from app.clients.market_data.prices import PriceData
from app.clients.sec import SecFilingClient
from app.core.exceptions import CompanyNotFoundError
from app.repositories import company_repo
from app.services.config_loader import load_valuation_history_config
from app.services.config_models import ValuationHistoryConfig
from app.services.history_anomalies import Anomaly, detect_anomalies
from app.services.history_calc import Column, Growth, HistoryAnalysis, analyse, build_columns
from app.services.history_facts import (
    HistoryFacts,
    Point,
    adjust_shares_for_splits,
    extract_history,
)
from app.services.report_doc import Block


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


@dataclass
class HistoryContext:
    """Everything computed from one company's SEC payload, kept for the later steps."""

    facts: HistoryFacts
    columns: list[Column]
    analysis: HistoryAnalysis
    anomalies: list[Anomaly]
    notes: list[str]


def prepare_history(
    payload: dict[str, Any],
    config: ValuationHistoryConfig,
    splits: list[tuple[date, float]] | None = None,
    dividends: list[tuple[date, float]] | None = None,
    cover_shares: Point | None = None,
) -> HistoryContext:
    facts = extract_history(payload, config)
    notes: list[str] = []
    if facts.cover_shares is None and cover_shares is not None:
        # SEC's company-facts data had no cover-page count (several share classes): this one was
        # read from the filing's own cover page.
        facts.cover_shares = cover_shares
        notes.append(
            f"The share count ({int(cover_shares.value):,}) was read from the cover page of the "
            f"filing itself ({cover_shares.tag}), because SEC's company-facts data has none."
        )
    if splits:
        changed = adjust_shares_for_splits(facts, splits)
        if changed:
            notes.append(
                f"{changed} share counts were expressed in today's shares using the stock-split "
                "list (Yahoo Finance), since SEC reports each count as it stood at the time."
            )
    columns, column_notes = build_columns(facts)
    analysis = analyse(columns, config, column_notes)
    anomalies = detect_anomalies(columns, analysis.derived, config.thresholds, dividends)
    return HistoryContext(facts, columns, analysis, anomalies, notes + column_notes)


def history_report(
    ticker: str,
    company_name: str,
    context: HistoryContext,
    config: ValuationHistoryConfig,
    price: PriceData | None = None,
) -> HistoryReport:
    facts, columns, analysis = context.facts, context.columns, context.analysis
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
        data_table=_data_table(facts, columns, price),
        anomalies=context.anomalies,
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
        notes=context.notes,
    )


def assemble_history(
    ticker: str, company_name: str, payload: dict[str, Any], config: ValuationHistoryConfig
) -> HistoryReport:
    return history_report(ticker, company_name, prepare_history(payload, config), config)


def _data_table(
    facts: HistoryFacts, columns: list[Any], price: PriceData | None = None
) -> list[DataRow]:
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
        _price_row(price),
    ]
    first_year_close = _first_year_close(facts, price)
    if first_year_close is not None:
        rows.append(first_year_close)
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


def _price_row(price: PriceData | None) -> DataRow:
    if price is None:
        return DataRow(
            "Price",
            None,
            None,
            None,
            True,
            "No price is available (price provider off or unreachable).",
        )
    return DataRow(f"Price ${price.quote.price:,.2f}", None, price.source, price.quote.as_of)


def first_year_close(
    facts: HistoryFacts, price: PriceData | None
) -> tuple[int, float, date] | None:
    """(first fiscal year, its split-adjusted year-end close, the year-end date), if known."""
    if price is None or not facts.fiscal_year_ends:
        return None
    year = min(facts.fiscal_year_ends)
    end = facts.fiscal_year_ends[year]
    bar = next((m for m in price.monthly if (m.on.year, m.on.month) == (end.year, end.month)), None)
    return None if bar is None else (year, bar.close, end)


def _first_year_close(facts: HistoryFacts, price: PriceData | None) -> DataRow | None:
    """The price at the end of the first fiscal year shown (Buffett's dollar test, Step 9)."""
    found = first_year_close(facts, price)
    if found is None or price is None:
        return None
    year, close, end = found
    return DataRow(
        f"End-{year} price: ${close:,.2f} (split-adjusted)",
        None,
        f"{price.source} monthly closes",
        end,
    )
