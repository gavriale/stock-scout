"""A valuation report built in the background, with progress a page can poll.

A report with the Claude step takes a minute or more, and costs money as it goes. A plain POST
that returns at the end shows nothing meanwhile, so the page starts a job, then asks every second
which stage it is in and what it has spent. Jobs live in memory (one process, lost on restart):
a report is cheap to ask for again, and nothing here needs to outlive the server.

Java/C# comparison: an in-memory `ConcurrentDictionary<Guid, Job>` plus a `Task`; no queue, no
worker pool. The honest limit: with several API workers a job would be invisible to the others.

What happens to a job is also told to **listeners** (`add_listener`): objects that are called when
a job is created, enters a stage, or finishes. The audit trail (`job_audit.py`, the
`valuation_job` table) is one. This file does not know what a listener does with the news: that is
the extension point, so new behaviour (an audit, a metric, a notification) is a new listener, not
an edit here.
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from app.services.ai_cost import CostTracker
from app.services.report_doc import Report

# The stages in order, with the words the page shows.
STAGES: tuple[tuple[str, str], ...] = (
    ("data", "Read SEC filings and the price"),
    ("research", "Research agent: 10-K passages, web, computed numbers"),
    ("assumptions", "Adjust the assumptions"),
    ("writer", "Write the text and check every number"),
)
MAX_JOBS = 50  # the oldest finished jobs are dropped past this

logger = logging.getLogger(__name__)


@dataclass
class Job:
    id: str
    ticker: str
    mode: Literal["full", "short"]
    ai: bool
    status: Literal["running", "done", "error"] = "running"
    stage: str = "data"
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None
    cost_usd: float = 0.0
    budget_usd: float = 0.0
    searches: int = 0
    calls: dict[str, int] = field(default_factory=dict)  # model calls per stage so far
    error: str | None = None
    report: Report | None = None
    reused: bool = False  # answered from the stored valuation: no work, no cost
    stored_at: datetime | None = None  # when that stored valuation was saved

    @property
    def elapsed(self) -> float:
        return (self.finished or time.monotonic()) - self.started

    def stage_states(self) -> list[tuple[str, str, str]]:
        """(id, label, state) for each stage: done, active, failed or pending."""
        shown = STAGES if self.ai else STAGES[:1]
        current = [s for s, _ in shown].index(self.stage) if self.stage in dict(shown) else 0
        out = []
        for i, (stage_id, label) in enumerate(shown):
            if self.status == "done" or i < current:
                state = "done"
            elif i == current:
                state = "failed" if self.status == "error" else "active"
            else:
                state = "pending"
            out.append((stage_id, label, state))
        return out


class JobProgress:
    """What the report builder reports to: the current stage and the running cost."""

    def __init__(self, job: Job) -> None:
        self._job = job

    def stage(self, name: str) -> None:
        self._job.stage = name
        notify("job_stage", self._job)

    def start_ai(self, budget_usd: float) -> None:
        self._job.budget_usd = budget_usd

    def watch_cost(self, tracker: CostTracker) -> None:
        self._job.cost_usd = tracker.total_usd
        self._job.searches = tracker.total_usage.web_searches
        self._job.calls = {name: s.calls for name, s in tracker.stages.items()}


class JobListener(Protocol):
    """What a listener implements (a Protocol is Python's structural interface: any object with
    these methods qualifies, no `implements` needed; compare Go, or TypeScript interfaces)."""

    def job_created(self, job: Job) -> None: ...

    def job_stage(self, job: Job) -> None: ...

    def job_finished(self, job: Job, error: BaseException | None) -> None: ...


_listeners: list[JobListener] = []


def add_listener(listener: JobListener) -> None:
    """Register a listener once (adding the same object again does nothing)."""
    if listener not in _listeners:
        _listeners.append(listener)


def notify(event: str, *args: object) -> None:
    """Tell every listener, in order. A listener that fails is logged and skipped: watching a job
    must never break it, or the other listeners."""
    for listener in list(_listeners):
        try:
            getattr(listener, event)(*args)
        except Exception:
            logger.exception("Job listener %r failed on %s", listener, event)


_jobs: dict[str, Job] = {}


def create_job(ticker: str, mode: Literal["full", "short"], ai: bool) -> Job:
    if len(_jobs) >= MAX_JOBS:
        for old in [j for j in _jobs.values() if j.status != "running"][
            : len(_jobs) - MAX_JOBS + 1
        ]:
            del _jobs[old.id]
    job = Job(id=uuid.uuid4().hex, ticker=ticker.upper(), mode=mode, ai=ai)
    _jobs[job.id] = job
    notify("job_created", job)
    return job


def get_job(job_id: str) -> Job | None:
    return _jobs.get(job_id)
