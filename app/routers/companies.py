from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.clients.embeddings import EmbeddingProvider, get_embedding_provider
from app.clients.sec import SecFilingClient, get_sec_client
from app.core.security import require_api_key
from app.db.session import get_db
from app.schemas.filing import ChunkOut, IngestResponse, SearchResponse
from app.services import filing_service

router = APIRouter(prefix="/companies", tags=["companies"], dependencies=[Depends(require_api_key)])


@router.post("/{ticker}/filings/ingest")
async def ingest_filing(
    ticker: str,
    db: Session = Depends(get_db),
    sec_client: SecFilingClient = Depends(get_sec_client),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
) -> IngestResponse:
    """Fetch the company's latest 10-K from SEC, split it into sections,
    embed the chunks, and store them. Only for companies that are 'active'
    after a screen. Safe to call again: an already-stored filing is not
    downloaded or embedded twice.

    `async def` because it awaits the SEC download.
    """
    result = await filing_service.ingest_latest_10k(db, sec_client, embedder, ticker)
    return IngestResponse(
        ticker=result.company.ticker,
        accession_number=result.filing.accession_number,
        form_type=result.filing.form_type,
        filing_date=result.filing.filing_date,
        already_ingested=result.already_ingested,
        chunk_count=result.chunk_count,
        sections_found=result.sections_found,
        sections_missing=result.sections_missing,
        embedding_model=result.filing.embedding_model,
    )


# Plain `def` (not `async def`) on purpose: this route only does a sync DB
# query and a CPU-bound embedding. FastAPI runs `def` routes in a worker
# threadpool, so it doesn't block the event loop -- compare ingest above,
# which must be `async` because it awaits network I/O. In Spring terms: a
# blocking controller method vs. a reactive one.
@router.get("/{ticker}/filings/search")
def search_filing(
    ticker: str,
    q: str = Query(min_length=2, description="Natural-language search query"),
    limit: int = Query(5, ge=1, le=20),
    section: str | None = Query(None, description='Restrict to one Item, e.g. "1A"'),
    db: Session = Depends(get_db),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
) -> SearchResponse:
    """Top matching passages from the company's latest ingested 10-K, each
    labelled with the section it came from.
    """
    result = filing_service.search_filing(db, embedder, ticker, q, limit, section)
    return SearchResponse(
        ticker=result.company.ticker,
        query=q,
        accession_number=result.filing.accession_number,
        filing_date=result.filing.filing_date,
        embedding_model=result.filing.embedding_model,
        results=[
            ChunkOut(
                section_item=m.chunk.section_item,
                section_name=m.chunk.section_name,
                chunk_index=m.chunk.chunk_index,
                text=m.chunk.text,
                similarity=round(m.similarity, 4),
            )
            for m in result.matches
        ],
    )
