"""Turns stored data into numbered, citable "sources" for a brief section.

Everything here is a pure function (no DB, no network, no LLM), so each rule
is unit-testable by hand. A Source is one thing a brief sentence may rest on:
a passage of the 10-K, or one XBRL number. Its citations say where it came
from.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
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
        label=f"{fact.xbrl_tag}, {fact.period_end.isoformat()}",
        metric=fact.metric,
        xbrl_tag=fact.xbrl_tag,
        period_end=fact.period_end,
    )


def _money(fact: FinancialFact) -> str:
    return f"{fact.value:,.0f} {fact.unit}"


def _period(fact: FinancialFact) -> str:
    if fact.period_start is None:
        return f"as of {fact.period_end.isoformat()}"
    return f"{fact.period_start.isoformat()} to {fact.period_end.isoformat()}"


def fact_sources(
    facts: Sequence[FinancialFact], metrics: Sequence[str], labels: dict[str, str]
) -> tuple[list[Source], list[str]]:
    """One source per stored figure of the wanted metrics (current and prior
    year). Also returns the labels of wanted metrics with no stored figure,
    so the brief can say "not reported" instead of silently omitting them.
    """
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
    """For every metric with figures for two fiscal years, one line comparing
    the latest with the one before. The change is computed here in code, never
    by an LLM. A percentage is omitted when the prior value is zero (undefined).
    """
    sources: list[Source] = []
    for metric in dict.fromkeys(f.metric for f in facts):  # unique, in stored order
        rows = sorted(
            (f for f in facts if f.metric == metric), key=lambda f: -f.period_end.toordinal()
        )
        if len(rows) < 2:
            continue
        current, prior = rows[0], rows[1]
        change = current.value - prior.value
        text = (
            f"{labels.get(metric, metric)}: {_money(current)} ({_period(current)}) vs. "
            f"{_money(prior)} ({_period(prior)}); change {change:+,.0f} {current.unit}"
        )
        if prior.value != 0:
            text += f" ({change / abs(prior.value) * 100:+.1f}%)"
        sources.append(
            Source(
                id="", text=text + ".", citations=(_fact_citation(current), _fact_citation(prior))
            )
        )
    return sources


def number_sources(sources: Sequence[Source]) -> list[Source]:
    """Give each source its id (S1, S2, ...) in order."""
    return [replace(s, id=f"S{i}") for i, s in enumerate(sources, start=1)]
