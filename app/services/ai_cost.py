"""What the Claude step costs: tokens and web searches turned into dollars, a running total per
stage, and the abort when the total passes the cap. Prices come from config/valuation_ai.yaml.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from app.clients.llm.agent_model import Usage
from app.core.exceptions import BudgetExceededError
from app.services.config_models import AiPricing

logger = logging.getLogger(__name__)
MTOK = 1_000_000


def usage_cost(usage: Usage, pricing: AiPricing) -> float:
    return (
        usage.input_tokens * pricing.input_per_mtok / MTOK
        + usage.output_tokens * pricing.output_per_mtok / MTOK
        + usage.cache_write_tokens * pricing.cache_write_per_mtok / MTOK
        + usage.cache_read_tokens * pricing.cache_read_per_mtok / MTOK
        + usage.web_searches * pricing.web_search_per_request
    )


@dataclass
class StageCost:
    stage: str
    usage: Usage = field(default_factory=Usage)
    usd: float = 0.0
    calls: int = 0


class CostTracker:
    """Add every model call's usage; `check()` raises BudgetExceededError past the cap.

    `report` is called after each call with a one-line summary (the live run prints it), and the
    same line is logged. The tracker is shared by every stage of one report."""

    def __init__(
        self,
        pricing: AiPricing,
        abort_usd: float,
        report: Callable[[str], None] | None = None,
        watch: Callable[["CostTracker"], None] | None = None,
    ) -> None:
        self._pricing = pricing
        self.abort_usd = abort_usd
        self._report = report
        self._watch = watch  # called after every call with the tracker: the page's running cost
        self.stages: dict[str, StageCost] = {}

    @property
    def total_usd(self) -> float:
        return sum(s.usd for s in self.stages.values())

    @property
    def total_usage(self) -> Usage:
        total = Usage()
        for s in self.stages.values():
            total = total + s.usage
        return total

    def add(self, stage: str, usage: Usage) -> float:
        """Record one call and return what it cost; then stop the run if the cap is passed."""
        cost = usage_cost(usage, self._pricing)
        entry = self.stages.setdefault(stage, StageCost(stage))
        entry.usage = entry.usage + usage
        entry.usd += cost
        entry.calls += 1
        line = (
            f"[cost] {stage}: +${cost:.4f} (stage ${entry.usd:.4f}, "
            f"in {usage.input_tokens} out {usage.output_tokens} "
            f"cache-write {usage.cache_write_tokens} cache-read {usage.cache_read_tokens} "
            f"searches {usage.web_searches}) | running ${self.total_usd:.4f} "
            f"of ${self.abort_usd:.2f}"
        )
        logger.info(line)
        if self._report is not None:
            self._report(line)
        if self._watch is not None:
            self._watch(self)
        self.check()
        return cost

    def check(self) -> None:
        if self.total_usd > self.abort_usd:
            raise BudgetExceededError(
                f"The Claude step spent ${self.total_usd:.4f}, over the ${self.abort_usd:.2f} "
                "cap. The run was stopped."
            )

    def summary_lines(self) -> list[str]:
        lines = [
            f"{s.stage}: {s.calls} call(s), ${s.usd:.4f} "
            f"(in {s.usage.input_tokens}, out {s.usage.output_tokens}, "
            f"cache-write {s.usage.cache_write_tokens}, cache-read {s.usage.cache_read_tokens}, "
            f"searches {s.usage.web_searches})"
            for s in self.stages.values()
        ]
        lines.append(f"Claude step total: ${self.total_usd:.4f} (cap ${self.abort_usd:.2f}).")
        return lines
