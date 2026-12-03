"""The assumption step: Claude adjusts the rule-based defaults and sets the bear and bull values,
each with a written reason; code validates every value through the same gate as a user's override.

What the model can and cannot do:
- A1-A5 may be adjusted. A6 (shares) and A7 (net cash) are facts, never adjusted.
- A value outside its usual range is accepted only with a reason of the configured length, and a
  hard bound is never crossed (`validate_override`). A rejected value leaves the default in place
  and the rejection is noted in the report.
- What the user fixed wins: a user override is never replaced by the model.
- The model never does arithmetic: it proposes inputs, code runs the DCF.
"""

import json
import logging
import math
from dataclasses import dataclass, field
from typing import Any

from app.clients.llm.agent_model import AgentModel, text_system
from app.core.exceptions import UpstreamProviderError
from app.services.ai_cost import CostTracker
from app.services.ai_json import extract_json
from app.services.config_models import ValuationAiConfig, ValuationModelConfig
from app.services.report_prompts import ASSUMPTIONS_SYSTEM
from app.services.valuation_assumptions import AssumptionRejectedError, Override, validate_override

logger = logging.getLogger(__name__)

STAGE = "assumptions"
ADJUSTABLE = ("A1", "A2", "A3", "A4", "A5")
SCENARIO_IDS = ("A1", "A2", "A3", "A5")
MIN_REASON_CHARS = 10  # any change is explained, in or out of range


@dataclass
class AssumptionPlan:
    adjustments: dict[str, Override] = field(default_factory=dict)
    scenario_overrides: dict[str, dict[str, Override]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)  # what was rejected, and why


def _parse_overrides(
    raw: Any,
    allowed: tuple[str, ...],
    fixed: set[str],
    model: ValuationModelConfig,
    where: str,
    notes: list[str],
) -> dict[str, Override]:
    out: dict[str, Override] = {}
    if not isinstance(raw, dict):
        return out
    for id, item in raw.items():
        if id in fixed:
            notes.append(f"{where} {id}: the value you set is kept; the model's was ignored.")
            continue
        if id not in allowed:
            notes.append(f"{where} {id}: not an assumption the model may set; ignored.")
            continue
        value = item.get("value") if isinstance(item, dict) else None
        reason = str(item.get("reason", "")).strip() if isinstance(item, dict) else ""
        if (
            not isinstance(value, int | float)
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            notes.append(f"{where} {id}: the value is not a number; ignored.")
            continue
        if len(reason) < MIN_REASON_CHARS:
            notes.append(f"{where} {id}: no written reason; the default stays.")
            continue
        override = Override(float(value), reason)
        try:
            validate_override(id, override, model)
        except AssumptionRejectedError as exc:
            notes.append(f"{where} {id}: rejected ({exc.message}); the default stays.")
            continue
        out[id] = override
    return out


def validate_plan(
    raw: dict[str, Any],
    model: ValuationModelConfig,
    user_overrides: dict[str, Override],
    user_scenarios: dict[str, dict[str, Override]],
) -> AssumptionPlan:
    plan = AssumptionPlan()
    plan.adjustments = _parse_overrides(
        raw.get("adjustments"), ADJUSTABLE, set(user_overrides), model, "Assumption", plan.notes
    )
    for scenario in ("bear", "bull"):
        mine = _parse_overrides(
            raw.get(scenario),
            SCENARIO_IDS,
            set(user_scenarios.get(scenario, {})),
            model,
            f"The {scenario} case,",
            plan.notes,
        )
        if mine:
            plan.scenario_overrides[scenario] = mine
    return plan


def _ranges(model: ValuationModelConfig) -> dict[str, Any]:
    return {
        id: {"min": r.min, "max": r.max, "hard": r.hard}
        for id, r in model.ranges.items()
        if id in ADJUSTABLE
    }


async def propose_assumptions(
    llm: AgentModel,
    cost: CostTracker,
    config: ValuationAiConfig,
    model: ValuationModelConfig,
    ticker: str,
    company_name: str,
    computed_json: str,
    research: dict[str, Any],
    rule_scenarios: dict[str, Any],
    user_overrides: dict[str, Override],
    user_scenarios: dict[str, dict[str, Override]],
) -> AssumptionPlan:
    """One model call. A reply that cannot be read leaves the rule defaults in place (and says so):
    the report is still built, only without the model's adjustments."""
    request = {
        "company": f"{company_name} ({ticker})",
        "computed_results": json.loads(computed_json),
        "allowed_ranges_outside_which_a_long_reason_is_needed": _ranges(model),
        "min_reason_chars_outside_range": model.min_justification_chars,
        "fixed_by_the_user_do_not_change": {
            "assumptions": sorted(user_overrides),
            "scenarios": {s: sorted(o) for s, o in user_scenarios.items()},
        },
        "rule_default_scenarios": rule_scenarios,
        "research": {
            "business": research.get("business"),
            "risks": research.get("risks"),
            "moat": {
                "rating": research.get("moat", {}).get("rating"),
                "rating_reason": research.get("moat", {}).get("rating_reason"),
                "threats": research.get("moat", {}).get("threats"),
            },
        },
    }
    messages = [
        {"role": "user", "content": [{"type": "text", "text": json.dumps(request, default=str)}]}
    ]
    reply = await llm.turn(
        text_system(ASSUMPTIONS_SYSTEM), messages, None, config.limits.assumptions_max_tokens
    )
    cost.add(STAGE, reply.usage)
    try:
        raw = extract_json(reply.text)
    except (ValueError, UpstreamProviderError) as exc:
        plan = AssumptionPlan()
        plan.notes.append(
            f"The model's assumption reply could not be read ({exc}); the rule defaults are used."
        )
        return plan
    return validate_plan(raw, model, user_overrides, user_scenarios)
