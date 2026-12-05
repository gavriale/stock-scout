from dataclasses import dataclass

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.embeddings import EmbeddingProvider
from app.clients.sec import SecFilingClient
from app.config import settings
from app.core.exceptions import (
    CompanyNotFoundError,
    EmbeddingModelMismatchError,
    FilingNotFoundError,
    FilingParseError,
)
from app.models.company import Company
from app.models.filing import Filing
from app.repositories import company_repo, filing_repo, valuation_repo
from app.repositories.filing_repo import ChunkMatch, ChunkToStore
from app.services.chunker import chunk_text
from app.services.filing_parser import KEPT_SECTIONS, html_to_text, split_sections


@dataclass
class IngestResult:
    company: Company
    filing: Filing
    already_ingested: bool
    chunk_count: int
    sections_found: list[str]
    sections_missing: list[str]


@dataclass
class SearchResult:
    company: Company
    filing: Filing
    matches: list[ChunkMatch]


def _get_company_or_404(db: Session, ticker: str) -> Company:
    company = company_repo.get_by_ticker(db, ticker)
    if company is None:
        raise CompanyNotFoundError(
            f"Unknown ticker '{ticker.upper()}': build its valuation first (that adds the company)."
        )
    return company


async def ensure_company(db: Session, sec_client: SecFilingClient, ticker: str) -> Company:
    """The company's row. A company that was valued but has no row (the arithmetic-only valuation
    does not add one) is added from SEC's own ticker list, which is where the valuation found it.
    A ticker with neither a row nor a stored valuation is unknown here."""
    company = await run_in_threadpool(company_repo.get_by_ticker, db, ticker)
    if company is not None:
        return company
    if await run_in_threadpool(valuation_repo.latest, db, ticker) is None:
        raise CompanyNotFoundError(
            f"Unknown ticker '{ticker.upper()}': build its valuation first (that adds the company)."
        )
    listed = await sec_client.resolve_ticker(ticker)
    if listed is None:
        raise CompanyNotFoundError(
            f"Unknown ticker '{ticker.upper()}': SEC has no company listed under it."
        )
    return await run_in_threadpool(add_company, db, listed.cik, listed.ticker, listed.name)


def add_company(db: Session, cik: str, ticker: str, name: str) -> Company:
    company = company_repo.upsert_company(db, cik=cik, ticker=ticker.upper(), name=name)
    db.commit()
    return company


async def ingest_latest_10k(
    db: Session,
    sec_client: SecFilingClient,
    embedder: EmbeddingProvider,
    ticker: str,
) -> IngestResult:
    """Fetch a company's latest 10-K, split it into sections, chunk and embed
    them, and store everything. Idempotent: a filing already stored (by SEC
    accession number) is returned as-is without downloading or embedding.

    Same async/sync split as screening_service.run_screen: SEC calls are
    awaited directly, while DB work and embedding (CPU-bound) go through
    run_in_threadpool so they don't block the event loop.
    """
    company = await ensure_company(db, sec_client, ticker)

    ref = await sec_client.get_latest_10k_ref(company.cik)

    existing = await run_in_threadpool(filing_repo.get_by_accession, db, ref.accession_number)
    if existing is not None:
        chunk_count = await run_in_threadpool(filing_repo.count_chunks, db, existing.id)
        found = await run_in_threadpool(_section_names_present, db, existing.id)
        return IngestResult(
            company=company,
            filing=existing,
            already_ingested=True,
            chunk_count=chunk_count,
            sections_found=found,
            sections_missing=[n for n in KEPT_SECTIONS.values() if n not in found],
        )

    html = await sec_client.download_document(ref)
    parsed = split_sections(html_to_text(html))
    if not parsed.sections:
        raise FilingParseError(
            f"Downloaded {ref.accession_number} for {company.ticker} but found no recognizable "
            "10-K sections (Items 1, 1A, 3, 7, 7A)"
        )

    pieces: list[tuple[str, str, str]] = []  # (item, section name, chunk text)
    for section in parsed.sections:
        for chunk in chunk_text(section.text, settings.chunk_max_chars):
            pieces.append((section.item, section.name, chunk))

    vectors = await run_in_threadpool(embedder.embed, [text for _, _, text in pieces])

    filing = await run_in_threadpool(
        filing_repo.create_filing_with_chunks,
        db,
        company_id=company.id,
        accession_number=ref.accession_number,
        form_type=ref.form_type,
        filing_date=ref.filing_date,
        source_url=ref.source_url,
        source=sec_client.name,
        embedding_model=embedder.name,
        chunks=[
            ChunkToStore(item, name, text, vector)
            for (item, name, text), vector in zip(pieces, vectors, strict=True)
        ],
    )
    await run_in_threadpool(db.commit)

    return IngestResult(
        company=company,
        filing=filing,
        already_ingested=False,
        chunk_count=len(pieces),
        sections_found=[s.name for s in parsed.sections],
        sections_missing=[KEPT_SECTIONS[item] for item in parsed.missing],
    )


def _section_names_present(db: Session, filing_id: int) -> list[str]:
    present = set(filing_repo.get_section_items(db, filing_id))
    return [name for item, name in KEPT_SECTIONS.items() if item in present]


def get_searchable_filing(
    db: Session, embedder: EmbeddingProvider, ticker: str
) -> tuple[Company, Filing]:
    """The company and its latest stored 10-K, ready for vector search: raises
    if there is no filing, or if its vectors came from a different embedding
    model than `embedder` (such vectors can't be compared). Shared by the
    search and brief features.
    """
    company = _get_company_or_404(db, ticker)
    filing = filing_repo.get_latest_for_company(db, company.id)
    if filing is None:
        raise FilingNotFoundError(
            f"No 10-K ingested for {company.ticker} yet -- POST /companies/{company.ticker}"
            "/filings/ingest first"
        )
    if filing.embedding_model != embedder.name:
        raise EmbeddingModelMismatchError(
            f"{company.ticker}'s filing was embedded with '{filing.embedding_model}' but the "
            f"configured model is '{embedder.name}'; vectors from different models can't be "
            "compared. Re-ingest the filing with the current model."
        )
    return company, filing


def search_filing(
    db: Session,
    embedder: EmbeddingProvider,
    ticker: str,
    query: str,
    limit: int,
    section_item: str | None,
) -> SearchResult:
    """Semantic search over a company's most recently ingested 10-K.

    Plain sync function: called from a sync `def` route, which FastAPI runs
    in its threadpool automatically -- no async needed because there is no
    outbound HTTP here, only a DB query and a CPU-bound embedding.
    """
    company, filing = get_searchable_filing(db, embedder, ticker)

    query_vector = embedder.embed([query])[0]
    matches = filing_repo.search_chunks(
        db,
        filing_id=filing.id,
        query_embedding=query_vector,
        limit=limit,
        section_item=section_item.upper() if section_item else None,
    )
    return SearchResult(company=company, filing=filing, matches=matches)
