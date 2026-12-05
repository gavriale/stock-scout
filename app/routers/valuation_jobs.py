"""Start a valuation report in the background and poll it: stage, running cost, then the report.

The same report as POST /companies/{ticker}/valuation, but it answers at once with a job id, so the
page can show which stage the Claude step is in and what it has spent so far.
"""

import asyncio
import logging
import time
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.llm.agent_factory import get_agent_model
from app.clients.market_data.prices import PriceProvider, get_price_provider
from app.clients.sec import SecFilingClient, get_sec_client
from app.core.exceptions import AppError, JobNotFoundError, LlmNotConfiguredError
from app.core.security import require_api_key
from app.db.base import SessionLocal
from app.db.session import get_db
from app.models.valuation_record import ValuationRecord
from app.repositories import valuation_repo
from app.schemas.valuation import ReportOut, ValuationRequest
from app.services import valuation_service
from app.services.config_loader import load_valuation_ai_config
from app.services.report_doc import report_from_dict
from app.services.report_markdown import render_markdown, shorten
from app.services.valuation_jobs import Job, JobProgress, create_job, get_job, notify
from app.services.valuation_service import is_customized

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/valuation-jobs", tags=["valuation"], dependencies=[Depends(require_api_key)]
)
_running: set[asyncio.Task[None]] = set()  # a task nobody references can be garbage-collected


class JobRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=12)
    mode: Literal["full", "short"] = "full"
    ai: bool = True
    # Build again even if a stored valuation could be shown. The page's "Rebuild" button.
    rebuild: bool = False
    request: ValuationRequest = Field(default_factory=ValuationRequest)


class StageOut(BaseModel):
    id: str
    label: str
    state: Literal["done", "active", "failed", "pending"]


class JobOut(BaseModel):
    id: str
    ticker: str
    ai: bool
    status: Literal["running", "done", "error"]
    stage: str
    stages: list[StageOut]
    cost_usd: float
    budget_usd: float
    searches: int
    calls: dict[str, int]
    elapsed_seconds: float
    error: str | None
    reused: bool  # this is a stored valuation: nothing was built, nothing was spent
    stored_at: datetime | None
    report: ReportOut | None


def _out(job: Job) -> JobOut:
    report = None
    if job.report is not None:
        shown = shorten(job.report) if job.mode == "short" else job.report
        report = ReportOut.model_validate(asdict(shown))
    return JobOut(
        id=job.id,
        ticker=job.ticker,
        ai=job.ai,
        status=job.status,
        stage=job.stage,
        stages=[StageOut(id=i, label=label, state=state) for i, label, state in job.stage_states()],
        cost_usd=round(job.cost_usd, 4),
        budget_usd=job.budget_usd,
        searches=job.searches,
        calls=job.calls,
        elapsed_seconds=round(job.elapsed, 1),
        error=job.error,
        reused=job.reused,
        stored_at=job.stored_at,
        report=report,
    )


async def _run(
    job: Job,
    body: JobRequest,
    sec_client: SecFilingClient,
    prices: PriceProvider,
) -> None:
    db = SessionLocal()
    failure: BaseException | None = (
        None  # what the listeners are told (the audit keeps the traceback)
    )
    try:
        job.report = await valuation_service.build_valuation_report(
            db, sec_client, prices, body.ticker, body.request,
            use_ai=body.ai, progress=JobProgress(job),
        )  # fmt: skip
        job.status = "done"
    except AppError as exc:
        failure = exc
        job.status, job.error = "error", exc.message
    except Exception as exc:
        failure = exc
        logger.exception("Valuation job %s failed", job.id)
        job.status, job.error = (
            "error",
            f"Something went wrong building the report (job {job.id[:8]}). See the server log.",
        )
    finally:
        job.finished = time.monotonic()
        db.close()
        notify("job_finished", job, failure)


def _reusable(db: Session, body: JobRequest) -> ValuationRecord | None:
    """The newest stored valuation of this ticker, if it can stand in for the one being asked for.

    It can when the caller fixed nothing (a report with a chosen price or assumptions is a
    different report), the stored one is not customized either, it is at most
    `reuse_max_age_days` old (config/valuation_ai.yaml; its price is from the day it was built, and
    the page shows that day), and, if the AI analysis is asked for, the stored one has it. A stored
    report with the AI analysis also serves a request without it."""
    if is_customized(body.request):
        return None
    record = valuation_repo.latest(db, body.ticker)
    if record is None or record.customized:
        return None
    max_age = timedelta(days=load_valuation_ai_config().reuse_max_age_days)
    if date.today() - record.as_of > max_age:
        return None
    if body.ai and not record.ai:
        return None
    return record


@router.post("")
async def start_job(
    body: JobRequest,
    sec_client: SecFilingClient = Depends(get_sec_client),
    prices: PriceProvider = Depends(get_price_provider),
    db: Session = Depends(get_db),
) -> JobOut:
    """Start a report, or answer at once with a stored one (`reused`: true; at most
    `reuse_max_age_days` old; no SEC call, no model call, no cost) unless `rebuild` is set.
    With `ai` (the default) a new build needs VALUATION_AI_PROVIDER=claude or fake, and the
    Claude step spends money within the caps in config/valuation_ai.yaml."""
    if not body.rebuild:
        stored = await run_in_threadpool(_reusable, db, body)
        if stored is not None:
            job = create_job(body.ticker, body.mode, body.ai)
            job.report = report_from_dict(stored.report)
            job.status, job.reused, job.stored_at = "done", True, stored.created_at
            job.stage = "writer" if body.ai else "data"
            job.finished = time.monotonic()
            notify("job_finished", job, None)
            return _out(job)
    if body.ai and get_agent_model(load_valuation_ai_config()) is None:
        raise LlmNotConfiguredError(
            "The Claude step is off: set VALUATION_AI_PROVIDER to claude (needs ANTHROPIC_API_KEY) "
            "or fake, or build the report without the AI analysis."
        )
    job = create_job(body.ticker, body.mode, body.ai)
    job.budget_usd = load_valuation_ai_config().budget_abort_usd if body.ai else 0.0
    task = asyncio.create_task(_run(job, body, sec_client, prices))
    _running.add(task)
    task.add_done_callback(_running.discard)
    return _out(job)


@router.get("/{job_id}")
def read_job(job_id: str) -> JobOut:
    job = get_job(job_id)
    if job is None:
        raise JobNotFoundError(
            "No such job (jobs are kept in memory and lost when the server restarts)."
        )
    return _out(job)


@router.get("/{job_id}/markdown", response_class=PlainTextResponse)
def read_job_markdown(job_id: str) -> str:
    job = get_job(job_id)
    if job is None or job.report is None:
        raise JobNotFoundError("That report is not ready, or the job is gone.")
    return render_markdown(job.report, job.mode)
