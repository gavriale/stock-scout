"""Turns stored data into numbered, citable "sources" for a brief section.

Everything here is a pure function (no DB, no network, no LLM), so each rule
is unit-testable by hand. A Source is one thing a brief sentence may rest on:
a passage of the 10-K, or one XBRL number. Its citations say where it came
from.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Literal

from app.models.financial_fact import FinancialFact
from app.repositories.filing_repo import ChunkMatch

EXCERPT_CHARS = 240


@dataclass(frozen=True)  # frozen = immutable and hashable, so citations can be de-duplicated
class Citation:
    kind: Literal["filing_chunk", "xbrl_fact"]
    label: str  # human-readable: "Item 1A Risk Factors, chunk 14"
    # kind == "filing_chunk"
    chunk_id: int | None = None
    section_item: str | None = None
    section_name: str | None = None
    chunk_index: int | None = None
    excerpt: str | None = None  # start of the passage, so a reader can spot-check it
    # kind == "xbrl_fact"
    metric: str | None = None
    xbrl_tag: str | None = None
    period_end: date | None = None


@dataclass(frozen=True)
class Source:
    id: str  # "S1", "S2", ... numbered per section; what an LLM cites
    text: str
    citations: tuple[Citation, ...]


def chunk_source(match: ChunkMatch) -> Source:
    chunk = match.chunk
    citation = Citation(
        kind="filing_chunk",
        label=f"Item {chunk.section_item} {chunk.section_name}, chunk {chunk.chunk_index}",
        chunk_id=chunk.id,
        section_item=chunk.section_item,
        section_name=chunk.section_name,
        chunk_index=chunk.chunk_index,
        excerpt=chunk.text[:EXCERPT_CHARS],
    )
    return Source(id="", text=chunk.text, citations=(citation,))


def _fact_citation(fact: FinancialFact) -> Citation:
    return Citation(
        kind="xbrl_fact",
        label=_fact_label(fact),
        metric=fact.metric,
        xbrl_tag=fact.xbrl_tag,
        period_end=fact.period_end,
    )


def _fact_label(fact: FinancialFact) -> str:
    """Annual figures: "us-gaap:Assets, 2025-12-31" (unchanged). Quarterly ones add the
    span and the report, because "...NetIncomeLoss, 2026-06-30" would otherwise read as a
    full year: "us-gaap:NetIncomeLoss, 2026-01-01 to 2026-06-30 (Q2 10-Q)".
    """
    if not is_quarterly(fact):
        return f"{fact.xbrl_tag}, {fact.period_end.isoformat()}"
    span = (
        f"{fact.period_start.isoformat()} to {fact.period_end.isoformat()}"
        if fact.period_start
        else fact.period_end.isoformat()
    )
    return f"{fact.xbrl_tag}, {span} ({fact.fiscal_period or 'quarterly'} {fact.source_form})"


def _money(fact: FinancialFact) -> str:
    return f"{fact.value:,.0f} {fact.unit}"


def _period(fact: FinancialFact) -> str:
    if fact.period_start is None:
        return f"as of {fact.period_end.isoformat()}"
    return f"{fact.period_start.isoformat()} to {fact.period_end.isoformat()}"


def is_quarterly(fact: FinancialFact) -> bool:
    """True for a figure taken from a quarterly report (10-Q). `None` counts as
    annual: a fact that was never saved has no source_form yet (the column's
    default applies on insert), and everything stored before quarterly support
    was annual.
    """
    return fact.source_form not in (None, "10-K")


def _annual(facts: Sequence[FinancialFact]) -> list[FinancialFact]:
    return [f for f in facts if not is_quarterly(f)]


def _change(current: Decimal, prior: Decimal, unit: str) -> str:
    """ "change +50,000,000 USD (+50.0%)". The percentage is relative to the size
    of the prior value, so a loss that shrinks reads as an improvement, and it is
    left out when the prior value is zero (undefined).
    """
    delta = current - prior
    text = f"change {delta:+,.0f} {unit}"
    if prior != 0:
        text += f" ({delta / abs(prior) * 100:+.1f}%)"
    return text


def fact_sources(
    facts: Sequence[FinancialFact], metrics: Sequence[str], labels: dict[str, str]
) -> tuple[list[Source], list[str]]:
    """One source per stored ANNUAL figure of the wanted metrics (current and
    prior year). Also returns the labels of wanted metrics with no stored
    figure, so the brief can say "not reported" instead of silently omitting
    them. Quarterly figures come from `quarterly_sources`.
    """
    facts = _annual(facts)
    sources: list[Source] = []
    gaps: list[str] = []
    for metric in metrics:
        rows = [f for f in facts if f.metric == metric]
        if not rows:
            gaps.append(labels.get(metric, metric))
            continue
        for fact in sorted(rows, key=lambda f: f.period_end, reverse=True):
            label = labels.get(metric, metric)
            text = f"{label}: {_money(fact)} ({_period(fact)})."
            sources.append(Source(id="", text=text, citations=(_fact_citation(fact),)))
    return sources, gaps


def yoy_sources(facts: Sequence[FinancialFact], labels: dict[str, str]) -> list[Source]:
    """For every metric with ANNUAL figures for two fiscal years, one line
    comparing the latest with the one before. The change is computed here in
    code, never by an LLM.
    """
    facts = _annual(facts)
    sources: list[Source] = []
    for metric in dict.fromkeys(f.metric for f in facts):  # unique, in stored order
        rows = sorted(
            (f for f in facts if f.metric == metric), key=lambda f: -f.period_end.toordinal()
        )
        if len(rows) < 2:
            continue
        current, prior = rows[0], rows[1]
        text = (
            f"{labels.get(metric, metric)}: {_money(current)} ({_period(current)}) vs. "
            f"{_money(prior)} ({_period(prior)}); "
            f"{_change(current.value, prior.value, current.unit)}"
        )
        sources.append(
            Source(
                id="", text=text + ".", citations=(_fact_citation(current), _fact_citation(prior))
            )
        )
    return sources


# A fiscal year's last day and the next period's first day are one day apart; allow a
# week for 52/53-week fiscal years, which end on a weekday rather than the 31st.
ADJACENT_DAYS = 7


def quarterly_sources(
    facts: Sequence[FinancialFact],
    labels: dict[str, str],
    metrics: Sequence[str] | None = None,
) -> list[Source]:
    """Lines built from the latest quarterly report (10-Q), all arithmetic in code:

      - a balance-sheet value at the quarter end, against the last fiscal year end;
      - a flow (revenue, net income, cash flow) for the year to date, against the
        same period a year earlier;
      - trailing twelve months = last fiscal year + this year to date - the same
        period last year. Only when the year to date starts right after that
        fiscal year ends, and all three figures exist.

    `metrics` restricts which metrics get lines (None = every one with quarterly data).
    """
    annual = _annual(facts)
    quarterly = [f for f in facts if is_quarterly(f)]
    wanted = (
        list(metrics) if metrics is not None else list(dict.fromkeys(f.metric for f in quarterly))
    )
    sources: list[Source] = []
    for metric in wanted:
        label = labels.get(metric, metric)
        newest_first = sorted(
            (f for f in quarterly if f.metric == metric), key=lambda f: f.period_end, reverse=True
        )
        year_rows = sorted(
            (f for f in annual if f.metric == metric), key=lambda f: f.period_end, reverse=True
        )
        balances = [f for f in newest_first if f.period_start is None]
        flows = [f for f in newest_first if f.period_start is not None]
        year_end_balance = next((f for f in year_rows if f.period_start is None), None)
        full_year = next((f for f in year_rows if f.period_start is not None), None)

        if balances:
            sources.append(_balance_line(label, balances[0], year_end_balance))
        if flows:
            to_date, last_year = flows[0], (flows[1] if len(flows) > 1 else None)
            sources.append(_year_to_date_line(label, to_date, last_year))
            if last_year is not None and full_year is not None:
                trailing = _trailing_line(label, full_year, to_date, last_year)
                if trailing is not None:
                    sources.append(trailing)
    return sources


def _balance_line(label: str, now: FinancialFact, year_end: FinancialFact | None) -> Source:
    text = f"{label}: {_money(now)} {_period(now)} ({_report(now)})"
    if year_end is None:
        return _source(text + ".", [now])
    text += (
        f" vs. {_money(year_end)} at the fiscal year end {year_end.period_end.isoformat()}; "
        f"{_change(now.value, year_end.value, now.unit)}."
    )
    return _source(text, [now, year_end])


def _year_to_date_line(
    label: str, to_date: FinancialFact, last_year: FinancialFact | None
) -> Source:
    text = f"{label}, year to date ({_period(to_date)}; {_report(to_date)}): {_money(to_date)}"
    if last_year is None:
        return _source(text + ".", [to_date])
    text += (
        f" vs. {_money(last_year)} for the same period a year earlier ({_period(last_year)}); "
        f"{_change(to_date.value, last_year.value, to_date.unit)}."
    )
    return _source(text, [to_date, last_year])


def _trailing_line(
    label: str, full_year: FinancialFact, to_date: FinancialFact, last_year: FinancialFact
) -> Source | None:
    """Trailing twelve months, or None when the periods do not join up: the year to
    date must begin right after the fiscal year ended, or the sum would double count
    or skip months."""
    assert to_date.period_start is not None
    if not 0 <= (to_date.period_start - full_year.period_end).days <= ADJACENT_DAYS:
        return None
    total = full_year.value + to_date.value - last_year.value
    text = (
        f"{label}, trailing twelve months to {to_date.period_end.isoformat()}: "
        f"{total:,.0f} {to_date.unit} (the fiscal year ended {full_year.period_end.isoformat()}, "
        f"{full_year.value:,.0f}, plus the year to date, {to_date.value:,.0f}, "
        f"minus the same period a year earlier, {last_year.value:,.0f})."
    )
    return _source(text, [full_year, to_date, last_year])


def _report(fact: FinancialFact) -> str:
    """ "Q2 10-Q filed 2026-08-06"."""
    filed = f" filed {fact.source_filed.isoformat()}" if fact.source_filed else ""
    return f"{fact.fiscal_period or 'quarterly'} {fact.source_form}{filed}"


def _source(text: str, facts: Sequence[FinancialFact]) -> Source:
    return Source(id="", text=text, citations=tuple(_fact_citation(f) for f in facts))


def number_sources(sources: Sequence[Source]) -> list[Source]:
    """Give each source its id (S1, S2, ...) in order."""
    return [replace(s, id=f"S{i}") for i, s in enumerate(sources, start=1)]
