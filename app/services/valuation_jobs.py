"""A valuation report built in the background, with progress a page can poll.

A report with the Claude step takes a minute or more, and costs money as it goes. A plain POST
that returns at the end shows nothing meanwhile, so the page starts a job, then asks every second
which stage it is in and what it has spent. Jobs live in memory (one process, lost on restart):
a report is cheap to ask for again, and nothing here needs to outlive the server.

Java/C# comparison: an in-memory `ConcurrentDictionary<Guid, Job>` plus a `Task`; no queue, no
worker pool. The honest limit: with several API workers a job would be invisible to the others.
"""

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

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

    def start_ai(self, budget_usd: float) -> None:
        self._job.budget_usd = budget_usd

    def watch_cost(self, tracker: CostTracker) -> None:
        self._job.cost_usd = tracker.total_usd
        self._job.searches = tracker.total_usage.web_searches
        self._job.calls = {name: s.calls for name, s in tracker.stages.items()}


_jobs: dict[str, Job] = {}


def create_job(ticker: str, mode: Literal["full", "short"], ai: bool) -> Job:
    if len(_jobs) >= MAX_JOBS:
        for old in [j for j in _jobs.values() if j.status != "running"][
            : len(_jobs) - MAX_JOBS + 1
        ]:
            del _jobs[old.id]
    job = Job(id=uuid.uuid4().hex, ticker=ticker.upper(), mode=mode, ai=ai)
    _jobs[job.id] = job
    return job


def get_job(job_id: str) -> Job | None:
    return _jobs.get(job_id)
