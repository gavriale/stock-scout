from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import TypeAdapter
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.embeddings import EmbeddingProvider
from app.clients.llm import LlmClient
from app.core.exceptions import ValuationRequiredError
from app.models.brief import Brief
from app.models.company import Company
from app.models.filing import Filing, FilingChunk
from app.models.financial_fact import FinancialFact
from app.repositories import brief_repo, fact_repo, filing_repo, valuation_repo
from app.services import (
    brief_cache,
    brief_llm,
    brief_sources,
    data_notice,
    filing_service,
    keyword_rank,
)
from app.services.brief_sources import Citation, Source
from app.services.config_loader import load_brief_config, load_financial_metrics_config
from app.services.config_models import BriefSectionConfig


@dataclass
class BriefItem:
    text: str
    citations: list[Citation]


@dataclass
class BriefSection:
    id: str
    title: str
    status: Literal["supported", "not_supported"]
    items: list[BriefItem]
    reason: str | None = None  # why a section is not_supported
    gaps: list[str] = field(default_factory=list)  # wanted figures the filing has no tag for
    dropped_claims: int = 0  # LLM claims rejected for missing/unknown citations
    # What the model call for this section cost. Tokens are spent even when every
    # claim is then rejected, so they are recorded on not_supported sections too.
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class BriefResult:
    company: Company
    filing: Filing
    generator: str  # "extractive" or the LLM client's name
    disclaimer: str
    sections: list[BriefSection]
    data_notice: str = ""  # how current the numbers are (services/data_notice.py)
    cached: bool = False  # True = served from storage, no model was called
    generated_at: datetime | None = None  # when a stored brief was written (None = not stored)

    @property
    def input_tokens(self) -> int:
        """What generating this brief cost. For a cached brief, the original cost."""
        return sum(s.input_tokens for s in self.sections)

    @property
    def output_tokens(self) -> int:
        return sum(s.output_tokens for s in self.sections)


# Sections go in and out of the database as JSON. Pydantic reads our plain
# dataclasses directly (including the nested ones and the dates), so there is no
# hand-written to_dict / from_dict to keep in step with the fields.
_SECTIONS_JSON = TypeAdapter(list[BriefSection])


@dataclass
class _Gathered:
    """Everything a section is allowed to say, collected before any LLM call."""

    spec: BriefSectionConfig
    sources: list[Source]
    gaps: list[str]
    has_text: bool
    needs_facts: bool


def _prepare(
    db: Session, embedder: EmbeddingProvider, ticker: str
) -> tuple[Company, Filing, list[FinancialFact]]:
    """The cheap lookups every brief needs, including the cache check: the
    company, its latest searchable filing, and its stored figures. A brief is only offered for a
    company that has a stored valuation (the valuation is the product; the brief reads the 10-K
    it stored), so that is checked first.
    """
    if valuation_repo.latest(db, ticker) is None:
        raise ValuationRequiredError(
            f"No valuation has been built for {ticker.upper()} yet: a brief is only available "
            "for a company that has one. Build its valuation first."
        )
    company, filing = filing_service.get_searchable_filing(db, embedder, ticker)
    return company, filing, fact_repo.get_for_filing(db, filing.id)


def _find_chunks(
    db: Session, embedder: EmbeddingProvider, filing: Filing, spec: BriefSectionConfig
) -> list[FilingChunk]:
    """The section's passages: by keywords if the section sets them, else by vector similarity."""
    if spec.keywords:
        chunks = filing_repo.get_chunks(db, filing_id=filing.id, section_item=spec.section_item)
        # Plurals folded: 10-Ks write both "revenue increased" and "revenues increased".
        order = keyword_rank.bm25_rank(spec.keywords, [c.text for c in chunks], fold_plurals=True)
        return [chunks[i] for i in order[: spec.top_k]]
    if spec.query:
        vector = embedder.embed([spec.query])[0]
        matches = filing_repo.search_chunks(
            db,
            filing_id=filing.id,
            query_embedding=vector,
            limit=spec.top_k,
            section_item=spec.section_item,
        )
        return [m.chunk for m in matches]
    return []


def _gather(
    db: Session, embedder: EmbeddingProvider, filing: Filing, facts: list[FinancialFact]
) -> list[_Gathered]:
    """The search and source-building work, in one sync function so the caller
    can run it in a worker thread with a single run_in_threadpool. Only reached
    on a cache miss.
    """
    labels = {m.name: m.label for m in load_financial_metrics_config().metrics}

    gathered: list[_Gathered] = []
    for spec in load_brief_config().sections:
        sources: list[Source] = []
        has_text = False
        found = _find_chunks(db, embedder, filing, spec)
        sources += [brief_sources.chunk_source(c) for c in found]
        has_text = bool(found)
        if spec.facts or spec.yoy:
            # Newest first: the latest quarterly report (for the same metrics; every metric
            # for the year-on-year section) comes before the older annual figures. Empty
            # when no 10-Q newer than the 10-K is stored. Order matters because a caller
            # that shows only the first few items (the agent does) must see the newest.
            sources += brief_sources.quarterly_sources(facts, labels, spec.facts or None)
        fact_list, gaps = brief_sources.fact_sources(facts, spec.facts, labels)
        sources += fact_list
        if spec.yoy:
            sources += brief_sources.yoy_sources(facts, labels)
        gathered.append(
            _Gathered(
                spec=spec,
                sources=brief_sources.number_sources(sources),
                gaps=gaps,
                has_text=has_text,
                needs_facts=bool(spec.facts) or spec.yoy,
            )
        )
    return gathered


async def generate_brief(
    db: Session,
    embedder: EmbeddingProvider,
    llm: LlmClient | None,
    ticker: str,
    refresh: bool = False,
) -> BriefResult:
    """Build a cited brief from the company's latest stored 10-K and XBRL facts.

    With `llm=None` (extractive mode) nothing is generated: each section is
    the matching passages quoted verbatim plus the stored numbers, every one
    with its citation. With an LLM, the model may only restate the numbered
    sources, and any claim without a valid citation is dropped.

    Caching: an LLM-written brief costs money, so it is stored and the same
    request returns the stored one with no model call. The key covers the
    filing, the model, the stored figures, the brief config and the prompt
    (services/brief_cache.py), so changing any of them produces a fresh brief.
    `refresh=True` skips the lookup and replaces the stored brief. The
    extractive mode is free and deterministic, so it is never stored.

    Same async/sync split as the other services: DB and embedding work runs
    in a worker thread; only the LLM calls are awaited.
    """
    company, filing, facts = await run_in_threadpool(_prepare, db, embedder, ticker)
    config = load_brief_config()
    generator = "extractive" if llm is None else llm.name
    cache_key = brief_cache.brief_cache_key(config, facts, brief_llm.SYSTEM_PROMPT)
    notice = data_notice.build_data_notice(filing, facts)

    if llm is not None and not refresh:
        stored = await run_in_threadpool(brief_repo.get, db, filing.id, generator, cache_key)
        if stored is not None:
            return _from_stored(company, filing, generator, notice, stored)

    gathered = await run_in_threadpool(_gather, db, embedder, filing, facts)
    sections = [await _write_section(g, llm) for g in gathered]
    result = BriefResult(
        company=company,
        filing=filing,
        generator=generator,
        disclaimer=config.disclaimer,
        data_notice=notice,
        sections=sections,
    )
    if llm is not None:
        result.generated_at = await run_in_threadpool(_store, db, result, cache_key)
    return result


def _from_stored(
    company: Company, filing: Filing, generator: str, notice: str, stored: Brief
) -> BriefResult:
    return BriefResult(
        company=company,
        filing=filing,
        generator=generator,
        disclaimer=stored.disclaimer,
        data_notice=notice,
        sections=_SECTIONS_JSON.validate_python(stored.sections),
        cached=True,
        generated_at=stored.created_at,
    )


def find_stored_brief(
    db: Session, embedder: EmbeddingProvider, llm: LlmClient | None, ticker: str
) -> BriefResult | None:
    """The stored brief the same request would return, or None. Never calls the model and never
    writes. Uses the same cache key as `generate_brief`, so "stored" here means exactly "that
    request would be free". Raises like `generate_brief` does when there is no ingested filing.
    """
    if llm is None:  # the extractive mode stores nothing
        return None
    company, filing, facts = _prepare(db, embedder, ticker)
    cache_key = brief_cache.brief_cache_key(load_brief_config(), facts, brief_llm.SYSTEM_PROMPT)
    stored = brief_repo.get(db, filing.id, llm.name, cache_key)
    if stored is None:
        return None
    return _from_stored(
        company, filing, llm.name, data_notice.build_data_notice(filing, facts), stored
    )


def _store(db: Session, result: BriefResult, cache_key: str) -> datetime:
    """Save a freshly written brief (replacing any with the same key) and commit."""
    row = brief_repo.replace(
        db,
        filing_id=result.filing.id,
        generator=result.generator,
        config_hash=cache_key,
        sections=_SECTIONS_JSON.dump_python(result.sections, mode="json"),
        disclaimer=result.disclaimer,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
    created_at = row.created_at
    db.commit()
    # A commit expires loaded objects; reload the two the caller still reads, here
    # in the worker thread, so the event loop never triggers a surprise DB query.
    db.refresh(result.company)
    db.refresh(result.filing)
    return created_at


async def _write_section(g: _Gathered, llm: LlmClient | None) -> BriefSection:
    spec = g.spec
    if not g.sources:
        # Nothing to say it from, so we say nothing -- and we don't ask an LLM.
        return _not_supported(g, _why_empty(g))

    if llm is None:
        items = [BriefItem(text=s.text, citations=list(s.citations)) for s in g.sources]
        return BriefSection(
            id=spec.id, title=spec.title, status="supported", items=items, gaps=g.gaps
        )

    prompt = brief_llm.build_user_prompt(spec.title, spec.instruction, g.sources)
    reply = await llm.complete(brief_llm.SYSTEM_PROMPT, prompt)
    by_id = {s.id: s for s in g.sources}
    parsed = brief_llm.parse_claims(reply.text, set(by_id))
    if not parsed.claims:
        return _not_supported(
            g,
            "The model returned no claim backed by a valid citation.",
            dropped=parsed.dropped,
            tokens=(reply.input_tokens, reply.output_tokens),
        )
    items = [
        BriefItem(
            text=claim.text,
            # Flatten the cited sources' citations; dict.fromkeys drops duplicates, keeps order.
            citations=list(
                dict.fromkeys(c for sid in claim.source_ids for c in by_id[sid].citations)
            ),
        )
        for claim in parsed.claims
    ]
    return BriefSection(
        id=spec.id,
        title=spec.title,
        status="supported",
        items=items,
        gaps=g.gaps,
        dropped_claims=parsed.dropped,
        input_tokens=reply.input_tokens,
        output_tokens=reply.output_tokens,
    )


def _why_empty(g: _Gathered) -> str:
    parts = []
    if g.spec.query:
        where = f"Item {g.spec.section_item}" if g.spec.section_item else "the filing"
        parts.append(f"No text from {where} was found in the stored filing")
    if g.needs_facts:
        parts.append(
            "no matching financial figures are stored (run POST /companies/{ticker}"
            "/financials/ingest, or the filing does not report them)"
        )
    return "; ".join(parts) + "."


def _not_supported(
    g: _Gathered, reason: str, dropped: int = 0, tokens: tuple[int, int] = (0, 0)
) -> BriefSection:
    return BriefSection(
        id=g.spec.id,
        title=g.spec.title,
        status="not_supported",
        items=[],
        reason=reason,
        gaps=g.gaps,
        dropped_claims=dropped,
        input_tokens=tokens[0],
        output_tokens=tokens[1],
    )
