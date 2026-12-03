"""Assemble the valuation report document from the computed parts."""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.clients.llm.agent_model import AgentModel
from app.clients.market_data.prices import PriceData
from app.clients.sec import SecFilingClient
from app.core.exceptions import (
    BudgetExceededError,
    FilingNotFoundError,
    ResearchIncompleteError,
    UpstreamProviderError,
)
from app.services.ai_cost import CostTracker
from app.services.config_models import (
    ValuationAiConfig,
    ValuationHistoryConfig,
    ValuationModelConfig,
)
from app.services.history_doc import history_steps
from app.services.history_service import HistoryContext, HistoryReport, first_year_close
from app.services.report_ai_assumptions import AssumptionPlan, propose_assumptions
from app.services.report_doc import Opening, Report, Step, num, pct, usd
from app.services.report_filing import FilingItems, load_filing_items
from app.services.report_research import (
    Research,
    computed_results_json,
    load_cached,
    run_research,
    save_cached,
)
from app.services.report_writer import write_report
from app.services.valuation_assumptions import AssumptionRejectedError, Override
from app.services.valuation_dcf import DcfInputs, run_dcf
from app.services.valuation_graham import step10
from app.services.valuation_inversion import (
    Inversion,
    Scenario,
    build_scenarios,
    invert,
    resolve_probabilities,
    step7,
)
from app.services.valuation_management import step9
from app.services.valuation_moat import MoatAssessment, assess_moat, step8
from app.services.valuation_model import Valuation, compute_valuation
from app.services.valuation_steps import step3, step4, step5, step6
from app.services.valuation_summary import step11

logger = logging.getLogger(__name__)


@dataclass
class ReportInputs:
    """What the caller can add to the computed parts (Slice D)."""

    scenario_overrides: dict[str, dict[str, Override]] = field(default_factory=dict)
    probabilities: dict[str, float] | None = None
    risks: list[dict[str, str]] = field(default_factory=list)
    about: str | None = None


def bottom_line(name: str, valuation: Valuation, inversion: Inversion | None = None) -> str:
    base, price = valuation.base, valuation.price
    if price is None:
        return f"No price is available for {name}, so the report cannot compare value with price."
    if base is None:
        worth = (
            f"{name} is worth {num(valuation.market_cap, 1)} billion in the market"
            if valuation.market_cap is not None
            else f"the market cap of {name} cannot be computed (no share count)"
        )
        return (
            f"At {usd(price)}, {worth}. The assumption ledger is incomplete, so no DCF value "
            "is computed (see Step 3)."
        )
    value = base.value_per_share
    line = (
        f"At {usd(price)} (close on {valuation.price_as_of}), {name} is worth "
        f"${valuation.market_cap:,.1f} billion in the market. A DCF anchored to the cash flow the "
        f"business has already proven gives {usd(value)} per share in the base case"
    )
    if inversion is not None:
        line += f" and {usd(inversion.scenarios['bull'].result.value_per_share)} in the bull case"
    line += "."
    if valuation.option_value is not None and valuation.market_cap and valuation.option_value > 0:
        line += (
            f" So about {pct(valuation.option_value / valuation.market_cap * 100, 1)} of the "
            "market cap is a bet on something other than the cash flow the business has proven."
        )
    return line + ' This is the value under the assumptions below, not "the fair value".'


def disclosure(ticker: str, name: str, model: ValuationModelConfig) -> str | None:
    if ticker.upper() in {t.upper() for t in model.opening.disclosure_tickers}:
        return model.opening.disclosure_text.format(company=name)
    return None


def _share_count_note(context: HistoryContext, inversion: Inversion | None) -> list[str]:
    """When the cover-page and balance-sheet share counts disagree, show what the other count
    would give (the report never picks one silently)."""
    anomaly = next((a for a in context.anomalies if a.id == "share_count_mismatch"), None)
    if anomaly is None or inversion is None:
        return []
    alt = anomaly.values["balance_sheet"]
    shown = {}
    for name in ("base", "bull"):
        i = inversion.scenarios[name].inputs
        shown[name] = run_dcf(
            DcfInputs(i.a1, i.g1, i.g2, i.r, i.multiple, alt, i.net_cash)
        ).value_per_share
    return [
        f"With the balance-sheet share count ({num(alt)} billion) instead of the cover page's "
        f"({num(anomaly.values['cover'])}), the base value is {usd(shown['base'])} and the bull "
        f"value {usd(shown['bull'])}."
    ]


def build_report(
    ticker: str,
    name: str,
    context: HistoryContext,
    history: HistoryReport,
    price: PriceData | None,
    valuation: Valuation,
    moat: MoatAssessment,
    history_config: ValuationHistoryConfig,
    model: ValuationModelConfig,
    inputs: ReportInputs | None = None,
) -> Report:
    inputs = inputs or ReportInputs()
    probabilities, defaults = resolve_probabilities(inputs.probabilities, model)
    scenarios = build_scenarios(
        context.analysis, valuation, inputs.scenario_overrides, probabilities, model
    )
    inversion = (
        invert(scenarios, valuation.price, defaults, model)
        if scenarios is not None and valuation.price is not None
        else None
    )
    dividend_years = {d.year for d, _ in price.dividends} if price is not None else None
    first_close = first_year_close(context.facts, price)

    steps: list[Step] = [
        *history_steps(history, history_config),
        step3(valuation, model),
        step4(valuation, model),
        step5(valuation, model),
        step6(valuation, context.analysis, model),
        step7(inversion, valuation, inputs.risks, _share_count_note(context, inversion), model),
        step8(moat, valuation, model, history_config),
        step9(context.analysis, valuation, first_close, model),
        step10(context.analysis, valuation, dividend_years, model),
        step11(valuation, inversion, context.analysis, moat, history_config, model),
    ]
    notes = list(context.notes)
    return Report(
        ticker=ticker,
        company_name=name,
        as_of=date.today(),
        opening=Opening(
            bottom_line=bottom_line(name, valuation, inversion),
            flow=model.opening.flow,
            about=inputs.about,
            disclaimer=model.opening.disclaimer,
            disclosure=disclosure(ticker, name, model),
        ),
        steps=steps,
        glossary=[(term, definition) for term, definition in model.glossary],
        sources=_sources(price),
        notes=notes,
        stages_built=["1-2", "3-6", "7-11"],
    )


def _sources(price: PriceData | None) -> list[str]:
    sources: list[Any] = [
        "SEC EDGAR XBRL company facts (data.sec.gov): statements and cover-page share count."
    ]
    if price is not None:
        sources.append(
            f"Price, split list, dividends and monthly closes: {price.source} (Yahoo Finance, "
            "unofficial)."
        )
    return sources


# --- the Claude step ---------------------------------------------------------------------------


@dataclass
class UserInputs:
    """What the caller fixed. In the Claude step these always win over the model."""

    overrides: dict[str, Override] = field(default_factory=dict)
    scenario_overrides: dict[str, dict[str, Override]] = field(default_factory=dict)
    probabilities: dict[str, float] | None = None
    risks: list[dict[str, str]] = field(default_factory=list)
    moat: dict[str, Any] = field(default_factory=dict)


@dataclass
class AiContext:
    """The model, the meter and the sources the Claude step needs."""

    llm: AgentModel
    cost: CostTracker
    config: ValuationAiConfig
    sec_client: SecFilingClient
    cik: str
    today: date = field(default_factory=date.today)


_LABEL = re.compile(r"\b(\d{1,2}[AB]?)\.(\d+)\b")


def format_citation(citation: str) -> str:
    """A paragraph label ("1A.12") as a reader would write it; a URL stays as it is."""
    return _LABEL.sub(r"10-K Item \1, paragraph \2", citation)


def _fmt_assumption(id: str, value: float) -> str:
    if id in ("A2", "A3", "A4"):
        return f"{value * 100:.2f}".rstrip("0").rstrip(".") + "%"
    if id == "A5":
        return f"{value:g}"
    if id == "A6":
        return f"{value:.3f} billion"
    return num(value)


def risk_rows(research: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for r in research.get("risks", []):
        id = str(r["assumption_id"])
        rows.append(
            {
                "risk": str(r["risk"]),
                "evidence": f"{r['evidence']} ({format_citation(str(r['citation']))})",
                "assumption_hit": id,
                "value_if_it_materializes": (
                    f"{id} = {_fmt_assumption(id, float(r['stressed_value']))}. {r['reason']}"
                ),
            }
        )
    return rows


def _moat_inputs(research: dict[str, Any]) -> dict[str, Any]:
    moat = research["moat"]
    return {
        "rating": moat["rating"],
        "rating_reason": moat["rating_reason"],
        "sources": [
            {"source": s["source"], "applies": s["applies"], "evidence": s["evidence"]}
            for s in moat.get("sources", [])
        ],
        "threats": list(moat.get("threats", [])),
        "second_opinion": moat.get("second_opinion"),
    }


def _scenario_summary(scenarios: dict[str, Scenario] | None) -> dict[str, Any]:
    if scenarios is None:
        return {}
    return {
        name: {
            "A1": s.inputs.a1,
            "A2_g1": s.inputs.g1,
            "A3_g2": s.inputs.g2,
            "A4_r": s.inputs.r,
            "A5_multiple": s.inputs.multiple,
            "value_per_share": s.result.value_per_share,
        }
        for name, s in scenarios.items()
    }


def _plan_summary(plan: AssumptionPlan) -> dict[str, Any]:
    def one(o: Override) -> dict[str, Any]:
        return {"value": o.value, "reason": o.reason}

    return {
        "adjustments": {id: one(o) for id, o in plan.adjustments.items()},
        "scenarios": {
            s: {id: one(o) for id, o in mine.items()} for s, mine in plan.scenario_overrides.items()
        },
    }


def _ordered(scenarios: dict[str, Scenario] | None) -> bool:
    if scenarios is None:
        return True
    value = {k: s.result.value_per_share for k, s in scenarios.items()}
    return value["bear"] <= value["base"] <= value["bull"]


async def _research(
    ticker: str,
    name: str,
    context: Any,
    history: Any,
    baseline: Valuation,
    moat_rule: MoatAssessment,
    model: ValuationModelConfig,
    ai: AiContext,
    notes: list[str],
) -> tuple[Research | None, str]:
    """The research (from today's cache, or from the loop) and the computed-results JSON."""
    proposal = {
        "proposed_rating": moat_rule.proposed,
        "years_above_roic_bar": moat_rule.years_above_bar,
        "years_looked_at": moat_rule.years_looked_at,
    }
    computed = computed_results_json(history, baseline, proposal, context.anomalies)
    cached = load_cached(ai.config, ticker, ai.today)
    if cached is not None:
        notes.append(f"Research: read from today's stored copy ({ai.config.research_cache_dir}).")
        return cached, computed
    try:
        filing = await load_filing_items(ai.sec_client, ai.cik, ai.config.filing)
    except (FilingNotFoundError, UpstreamProviderError) as exc:
        notes.append(f"The 10-K could not be read ({exc.message}); the research used the web only.")
        filing = FilingItems(ref=None)
    if filing.missing:
        notes.append("10-K Items with no usable text: " + ", ".join(filing.missing) + ".")
    try:
        research = await run_research(
            ai.llm,
            ai.cost,
            ai.config,
            ticker,
            name,
            filing,
            computed,
            [a.id for a in context.anomalies],
            list(model.moat.sources),
            ai.today,
        )
    except ResearchIncompleteError as exc:
        notes.append(f"Research was not completed: {exc.message}")
        return None, computed
    if filing.ref is not None:
        research.urls.append(filing.ref.source_url)
    save_cached(ai.config, ticker, ai.today, research)
    return research, computed


async def build_report_ai(
    ticker: str,
    name: str,
    context: HistoryContext,
    history: HistoryReport,
    price_data: PriceData | None,
    price: float | None,
    price_as_of: date | None,
    user: UserInputs,
    history_config: ValuationHistoryConfig,
    model: ValuationModelConfig,
    ai: AiContext,
) -> Report:
    """One call, the full report: research -> moat -> assumptions -> the report's numbers -> the
    written text -> the number check. A stage that fails (except the budget cap, which stops the
    run) leaves the rule-based result in place and says so in the report's notes."""
    notes: list[str] = []
    analysis = context.analysis

    moat_rule = assess_moat(analysis, {}, model, history_config)
    baseline = compute_valuation(
        analysis, price, price_as_of, user.overrides, moat_rule.rating, model
    )
    research, computed = await _research(
        ticker, name, context, history, baseline, moat_rule, model, ai, notes
    )
    data: dict[str, Any] = research.data if research else {}

    # explanations of the anomalies (the research is cited; Step 1 shows them)
    for a in context.anomalies:
        found = next((x for x in data.get("anomalies", []) if x.get("anomaly_id") == a.id), None)
        if found:
            a.explanation = f"{found['explanation']} ({format_citation(str(found['citation']))})"

    # the moat: the research's rating, unless the user gave one; it sets A5
    moat_inputs = {**(_moat_inputs(data) if data else {}), **user.moat}
    try:
        moat = assess_moat(analysis, moat_inputs, model, history_config)
    except AssumptionRejectedError as exc:
        notes.append(
            f"The research's moat rating was not accepted ({exc.message}); the rule's stays."
        )
        moat = assess_moat(
            analysis,
            {k: v for k, v in moat_inputs.items() if k not in ("rating", "rating_reason")},
            model,
            history_config,
        )

    rule_valuation = compute_valuation(
        analysis, price, price_as_of, user.overrides, moat.rating, model
    )
    probabilities, _ = resolve_probabilities(user.probabilities, model)
    rule_scenarios = _scenario_summary(
        build_scenarios(analysis, rule_valuation, user.scenario_overrides, probabilities, model)
    )

    plan = AssumptionPlan()
    if research is not None:
        plan = await propose_assumptions(
            ai.llm, ai.cost, ai.config, model, ticker, name, computed, data, rule_scenarios,
            user.overrides, user.scenario_overrides,
        )  # fmt: skip
    notes += plan.notes

    overrides = {**plan.adjustments, **user.overrides}
    valuation = compute_valuation(analysis, price, price_as_of, overrides, moat.rating, model)
    for id in plan.adjustments:
        if id not in user.overrides:
            valuation.ledger.items[id].source = "model adjustment"

    scenario_overrides = _merge_scenarios(plan, user)
    scenario_overrides = _keep_order(
        analysis, valuation, scenario_overrides, plan, user, probabilities, model, notes
    )

    report = build_report(
        ticker,
        name,
        context,
        history,
        price_data,
        valuation,
        moat,
        history_config,
        model,
        ReportInputs(
            scenario_overrides=scenario_overrides,
            probabilities=user.probabilities,
            risks=user.risks or (risk_rows(data) if data else []),
            about=_about(data),
        ),
    )

    outcome = await write_report(
        ai.llm, ai.cost, ai.config, report, data, _plan_summary(plan),
        {"rating": moat.rating, "proposed_by_rule": moat.proposed}, model, history_config,
    )  # fmt: skip
    notes += outcome.notes
    report.notes += _ai_notes(ai, outcome.unverified, plan, notes)
    report.sources += _ai_sources(research)
    report.stages_built.append("claude")
    return report


def _merge_scenarios(plan: AssumptionPlan, user: UserInputs) -> dict[str, dict[str, Override]]:
    merged: dict[str, dict[str, Override]] = {}
    for scenario in ("bear", "bull"):
        mine = {
            **plan.scenario_overrides.get(scenario, {}),
            **user.scenario_overrides.get(scenario, {}),
        }
        if mine:
            merged[scenario] = mine
    return merged


def _keep_order(
    analysis: Any,
    valuation: Valuation,
    scenario_overrides: dict[str, dict[str, Override]],
    plan: AssumptionPlan,
    user: UserInputs,
    probabilities: dict[str, float],
    model: ValuationModelConfig,
    notes: list[str],
) -> dict[str, dict[str, Override]]:
    """bear <= base <= bull must hold. A scenario of the model's that breaks it is dropped (the
    user's own values stay: they are the user's call)."""
    try:
        scenarios = build_scenarios(analysis, valuation, scenario_overrides, probabilities, model)
    except AssumptionRejectedError as exc:
        notes.append(f"The model's scenario values were dropped ({exc.message}).")
        return {s: dict(o) for s, o in user.scenario_overrides.items()}
    if _ordered(scenarios):
        return scenario_overrides
    notes.append(
        "The model's bear/base/bull values were not in order (bear <= base <= bull), so its "
        "scenario values were dropped and the rule defaults used."
    )
    return {s: dict(o) for s, o in user.scenario_overrides.items()}


def _about(data: dict[str, Any]) -> str | None:
    business = data.get("business")
    if not business:
        return None
    cites = ", ".join(format_citation(str(c)) for c in business.get("citations", []))
    return f"{business['what_it_does']} {business['how_it_makes_money']}" + (
        f" ({cites})" if cites else ""
    )


def _ai_notes(
    ai: AiContext,
    unverified: dict[str, list[str]],
    plan: AssumptionPlan,
    notes: list[str],
) -> list[str]:
    out = [
        f"The explanatory text, the research and the assumption adjustments were written by "
        f"Claude ({ai.config.model}). Code built every formula, substitution, table and result, "
        "and checked every number in Claude's text against the computed numbers."
    ]
    out += notes
    if unverified:
        out.append(
            f"{len(unverified)} text field(s) still held numbers not found in the data after one "
            "retry and are marked [unverified]: " + ", ".join(sorted(unverified)) + "."
        )
    out += ai.cost.summary_lines()
    return out


def _ai_sources(research: Research | None) -> list[str]:
    if research is None:
        return []
    body = json.dumps(research.data)
    cited = [u for u in research.urls if u in body]
    return [f"Research: {u}" for u in dict.fromkeys(cited)]


__all__ = [
    "AiContext",
    "BudgetExceededError",
    "ReportInputs",
    "UserInputs",
    "build_report",
    "build_report_ai",
]
