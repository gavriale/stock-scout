from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.embeddings import EmbeddingProvider
from app.clients.llm import LlmClient
from app.models.company import Company
from app.models.filing import Filing
from app.repositories import fact_repo, filing_repo
from app.services import brief_llm, brief_sources, filing_service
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


@dataclass
class BriefResult:
    company: Company
    filing: Filing
    generator: str  # "extractive" or the LLM client's name
    disclaimer: str
    sections: list[BriefSection]


@dataclass
class _Gathered:
    """Everything a section is allowed to say, collected before any LLM call."""

    spec: BriefSectionConfig
    sources: list[Source]
    gaps: list[str]
    has_text: bool
    needs_facts: bool


def _gather(
    db: Session, embedder: EmbeddingProvider, ticker: str
) -> tuple[Company, Filing, list[_Gathered]]:
    """All the DB and embedding work, in one sync function so the caller can
    run it in a worker thread with a single run_in_threadpool.
    """
    company, filing = filing_service.get_searchable_filing(db, embedder, ticker)
    facts = fact_repo.get_for_filing(db, filing.id)
    labels = {m.name: m.label for m in load_financial_metrics_config().metrics}

    gathered: list[_Gathered] = []
    for spec in load_brief_config().sections:
        sources: list[Source] = []
        has_text = False
        if spec.query:
            vector = embedder.embed([spec.query])[0]
            matches = filing_repo.search_chunks(
                db,
                filing_id=filing.id,
                query_embedding=vector,
                limit=spec.top_k,
                section_item=spec.section_item,
            )
            sources += [brief_sources.chunk_source(m) for m in matches]
            has_text = bool(matches)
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
    return company, filing, gathered


async def generate_brief(
    db: Session, embedder: EmbeddingProvider, llm: LlmClient | None, ticker: str
) -> BriefResult:
    """Build a cited brief from the company's latest stored 10-K and XBRL facts.

    With `llm=None` (extractive mode) nothing is generated: each section is
    the matching passages quoted verbatim plus the stored numbers, every one
    with its citation. With an LLM, the model may only restate the numbered
    sources, and any claim without a valid citation is dropped.

    Same async/sync split as the other services: DB and embedding work runs
    in a worker thread (`_gather`); only the LLM call is awaited.
    """
    company, filing, gathered = await run_in_threadpool(_gather, db, embedder, ticker)

    sections = [await _write_section(g, llm) for g in gathered]
    return BriefResult(
        company=company,
        filing=filing,
        generator="extractive" if llm is None else llm.name,
        disclaimer=load_brief_config().disclaimer,
        sections=sections,
    )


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
    raw = await llm.complete(brief_llm.SYSTEM_PROMPT, prompt)
    by_id = {s.id: s for s in g.sources}
    parsed = brief_llm.parse_claims(raw, set(by_id))
    if not parsed.claims:
        return _not_supported(
            g,
            "The model returned no claim backed by a valid citation.",
            dropped=parsed.dropped,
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


def _not_supported(g: _Gathered, reason: str, dropped: int = 0) -> BriefSection:
    return BriefSection(
        id=g.spec.id,
        title=g.spec.title,
        status="not_supported",
        items=[],
        reason=reason,
        gaps=g.gaps,
        dropped_claims=dropped,
    )
