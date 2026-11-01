import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("stock_scout.agent")


@dataclass
class TraceEvent:
    seq: int
    elapsed: float  # seconds since the run started
    kind: str  # "run" | "model" | "tool"
    name: str  # e.g. "start", "reply", "screen_theme", "finish"
    data: dict[str, Any] = field(default_factory=dict)


class Trace:
    """The record of one agent run: every model reply and tool call, in order,
    with timings. Kept in memory (so a caller and the tests can inspect it),
    logged one readable line per event, and optionally appended to a
    JSON-lines file, one file per run, so you can study a run afterwards.

    This is the "log the reasoning/tool trace so I can study it" requirement.
    What it records is what the model asked for and what came back. The model
    does not expose hidden reasoning; the visible plan is in the tool calls it
    chooses and the text it writes between them.
    """

    def __init__(self, run_id: str, file_path: Path | None = None) -> None:
        self.run_id = run_id
        self.events: list[TraceEvent] = []
        self._started = time.monotonic()
        self._file_path = file_path
        if file_path is not None:
            file_path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, kind: str, name: str, **data: Any) -> TraceEvent:
        event = TraceEvent(
            seq=len(self.events) + 1,
            elapsed=round(time.monotonic() - self._started, 3),
            kind=kind,
            name=name,
            data=data,
        )
        self.events.append(event)
        logger.info(
            "[%s #%d %6.2fs] %s %s %s",
            self.run_id,
            event.seq,
            event.elapsed,
            kind,
            name,
            _short(data),
        )
        if self._file_path is not None:
            line = json.dumps(
                {
                    "run": self.run_id,
                    "seq": event.seq,
                    "t": event.elapsed,
                    "kind": kind,
                    "name": name,
                    **data,
                },
                default=str,
            )
            with self._file_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return event


def _short(data: dict[str, Any], limit: int = 220) -> str:
    text = json.dumps(data, default=str)
    return text if len(text) <= limit else text[: limit - 3] + "..."
