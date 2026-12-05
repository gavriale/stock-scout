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
from app.repositories import company_repo, filing_repo
from app.repositories.filing_repo import ChunkToStore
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


def _get_company_or_404(db: Session, ticker: str) -> Company:
    company = company_repo.get_by_ticker(db, ticker)
    if company is None:
        raise CompanyNotFoundError(
            f"Unknown ticker '{ticker.upper()}': build its valuation first (that adds the company)."
        )
    return company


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

    SEC calls are
    awaited directly, while DB work and embedding (CPU-bound) go through
    run_in_threadpool so they don't block the event loop.
    """
    company = await run_in_threadpool(_get_company_or_404, db, ticker)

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
    model than `embedder` (such vectors can't be compared).
    """
    company = _get_company_or_404(db, ticker)
    filing = filing_repo.get_latest_for_company(db, company.id)
    if filing is None:
        raise FilingNotFoundError(
            f"No 10-K is stored for {company.ticker}: it is stored when the valuation is built "
            "with the Claude step, so build (or rebuild) the valuation with it."
        )
    if filing.embedding_model != embedder.name:
        raise EmbeddingModelMismatchError(
            f"{company.ticker}'s filing was embedded with '{filing.embedding_model}' but the "
            f"configured model is '{embedder.name}'; vectors from different models can't be "
            "compared. Re-ingest the filing with the current model."
        )
    return company, filing
