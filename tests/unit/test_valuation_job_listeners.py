"""The extension point of the in-memory job: listeners are told what happens, and a listener that
fails never breaks the job or the other listeners."""

from collections.abc import Iterator

import pytest

from app.services import valuation_jobs
from app.services.valuation_jobs import Job, JobProgress, add_listener, create_job, notify


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []

    def job_created(self, job: Job) -> None:
        self.events.append(("created", job.ticker))

    def job_stage(self, job: Job) -> None:
        self.events.append(("stage", job.stage))

    def job_finished(self, job: Job, error: BaseException | None) -> None:
        self.events.append(("finished", type(error).__name__ if error else "ok"))


class Broken:
    def job_created(self, job: Job) -> None:
        raise RuntimeError("the listener is broken")

    def job_stage(self, job: Job) -> None:
        raise RuntimeError("the listener is broken")

    def job_finished(self, job: Job, error: BaseException | None) -> None:
        raise RuntimeError("the listener is broken")


@pytest.fixture(autouse=True)
def clean_listeners() -> Iterator[None]:
    saved = list(valuation_jobs._listeners)
    valuation_jobs._listeners.clear()
    yield
    valuation_jobs._listeners[:] = saved


def test_listeners_hear_created_stage_and_finished_in_order() -> None:
    recorder = Recorder()
    add_listener(recorder)

    job = create_job("leu", "full", True)
    JobProgress(job).stage("research")
    notify("job_finished", job, ValueError("x"))

    assert recorder.events == [
        ("created", "LEU"),
        ("stage", "research"),
        ("finished", "ValueError"),
    ]


def test_a_listener_added_twice_is_called_once() -> None:
    recorder = Recorder()
    add_listener(recorder)
    add_listener(recorder)

    create_job("leu", "full", True)

    assert recorder.events == [("created", "LEU")]


def test_a_broken_listener_breaks_neither_the_job_nor_the_next_listener() -> None:
    recorder = Recorder()
    add_listener(Broken())
    add_listener(recorder)

    job = create_job("leu", "full", False)  # does not raise
    JobProgress(job).stage("writer")

    assert recorder.events == [("created", "LEU"), ("stage", "writer")]
    assert valuation_jobs.get_job(job.id) is job
