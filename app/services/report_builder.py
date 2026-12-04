"""Assemble the valuation report document from the computed parts."""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.clients.embeddings.base import EmbeddingProvider
from app.clients.llm.agent_model import AgentModel
from app.clients.market_data.prices import PriceData
from app.clients.sec import SecFilingClient
from app.core.exceptions import (
    BudgetExceededError,
    FilingNotFoundError,
    ResearchIncompleteError,
    UpstreamProviderError,
)
from app.models.filing import Filing
from app.services.ai_cost import CostTracker
from app.services.config_loader import load_valuation_model_config
from app.services.config_models import (
    ValuationAiConfig,
    ValuationHistoryConfig,
    ValuationModelConfig,
)
from app.services.history_doc import history_steps
from app.services.history_service import HistoryContext, HistoryReport, first_year_close
from app.services.report_ai_assumptions import AssumptionPlan, propose_assumptions
from app.services.report_doc import Report, Step, num, usd
from app.services.report_filing import (
    FilingPassages,
    MemoryStore,
    load_filing_passages,
    stored_filing_passages,
)
from app.services.report_opening import (
    build_opening,
    compose_bottom_line,
    disclosure_text,
    main_risk_default,
    opening_numbers,
)
from app.services.report_research import (
    Research,
    computed_results_json,
    load_cached,
    run_research,
    save_cached,
)
from app.services.report_writer import write_report
from app.services.valuation_assumptions import (
    AUTO,
    CASH_FLOW,
    REVENUE_MARGIN,
    AssumptionRejectedError,
    Override,
)
from app.services.valuation_dcf import run_dcf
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


def bottom_line(
    name: str,
    valuation: Valuation,
    inversion: Inversion | None = None,
    config: ValuationModelConfig | None = None,
) -> str:
    """The text after "Bottom line:" with every phrase at its plain default."""
    config = config or load_valuation_model_config()
    numbers = opening_numbers(valuation, inversion, None)
    return compose_bottom_line(name, numbers, config, default_risk=main_risk_default(numbers))


def disclosure(ticker: str, name: str, model: ValuationModelConfig) -> str | None:
    return disclosure_text(ticker, name, model)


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
        shown[name] = run_dcf(replace(i, shares=alt)).value_per_share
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
    if valuation.model == REVENUE_MARGIN and valuation.model_reason:
        notes.append(
            f"Revenue-margin model used instead of the cash-flow model. {valuation.model_reason}"
        )
    return Report(
        ticker=ticker,
        company_name=name,
        as_of=date.today(),
        opening=build_opening(
            ticker, name, valuation, inversion, context.analysis, model, inputs.about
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
    model: str = AUTO  # "auto", "cash_flow" or "revenue_margin"


@dataclass
class AiContext:
    """The model, the meter and the sources the Claude step needs."""

    llm: AgentModel
    cost: CostTracker
    config: ValuationAiConfig
    sec_client: SecFilingClient
    cik: str
    embedder: EmbeddingProvider
    today: date = field(default_factory=date.today)
    # A 10-K already in the database (its Filing, and the Session to read it with): searched with
    # pgvector instead of downloaded again.
    stored: tuple[Session, Filing] | None = None
    # Called with "research", "assumptions" or "writer" as each stage starts (the page's progress).
    on_stage: Callable[[str], None] | None = None


def _stage(ai: AiContext, name: str) -> None:
    if ai.on_stage is not None:
        ai.on_stage(name)


_LABEL = re.compile(r"\b(\d{1,2}[AB]?)\.(\d+)\b")


def format_citation(citation: str) -> str:
    """A paragraph label ("1A.12") as a reader would write it; a URL stays as it is."""
    return _LABEL.sub(r"10-K Item \1, paragraph \2", citation)


def _fmt_assumption(id: str, value: float, model: str = CASH_FLOW) -> str:
    margin_model = model == REVENUE_MARGIN
    if id in ("A2", "A3", "A4") or (margin_model and id == "A6"):
        return f"{value * 100:.2f}".rstrip("0").rstrip(".") + "%"
    if id == "A5":
        return f"{value:g}"
    if id == ("A8" if margin_model else "A6"):
        return f"{value:.3f} billion"
    return num(value)


def risk_rows(research: dict[str, Any], model: str = CASH_FLOW) -> list[dict[str, str]]:
    rows = []
    for r in research.get("risks", []):
        id = str(r["assumption_id"])
        rows.append(
            {
                "risk": str(r["risk"]),
                "evidence": f"{r['evidence']} ({format_citation(str(r['citation']))})",
                "assumption_hit": id,
                "value_if_it_materializes": (
                    f"{id} = {_fmt_assumption(id, float(r['stressed_value']), model)}. "
                    f"{r['reason']}"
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
            **({"A6_margin_year10": s.inputs.margin_end} if s.inputs.is_margin_model else {}),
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


def _search_note(research: Research) -> str:
    """One line on how the web searches went, so the report never hides a failed search."""
    if research.search_errors:
        counts = {
            code: research.search_errors.count(code)
            for code in dict.fromkeys(research.search_errors)
        }
        detail = ", ".join(f"{code} x{n}" for code, n in counts.items())
        return (
            f"Web search: {research.searches} call(s) made, but they returned problems ({detail}); "
            "the research relied on the 10-K and the computed numbers."
        )
    if research.searches == 0:
        return "Web search: the research agent made no web searches."
    return f"Web search: {research.searches} search(es) answered."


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
        notes.append(_search_note(cached))
        return cached, computed
    filing: FilingPassages | None = None
    if ai.stored is not None:
        db, stored_filing = ai.stored
        filing = await run_in_threadpool(
            stored_filing_passages, db, stored_filing, ai.config.filing, ai.embedder
        )
    else:
        try:
            filing = await load_filing_passages(
                ai.sec_client, ai.cik, ai.config.filing, ai.embedder
            )
        except (FilingNotFoundError, UpstreamProviderError) as exc:
            notes.append(
                f"The 10-K could not be read ({exc.message}); the research used the web only."
            )
    if filing is None:
        filing = FilingPassages(store=MemoryStore({}, ai.embedder), embedder=ai.embedder)
        filing.missing = list(ai.config.filing.items)
    else:
        notes.append(f"10-K passages searched: {filing.origin}.")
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
    notes.append(_search_note(research))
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
        analysis, price, price_as_of, user.overrides, moat_rule.rating, model, user.model
    )
    _stage(ai, "research")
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
        analysis, price, price_as_of, user.overrides, moat.rating, model, user.model
    )
    probabilities, _ = resolve_probabilities(user.probabilities, model)
    rule_scenarios = _scenario_summary(
        build_scenarios(analysis, rule_valuation, user.scenario_overrides, probabilities, model)
    )

    plan = AssumptionPlan()
    if research is not None:
        _stage(ai, "assumptions")
        plan = await propose_assumptions(
            ai.llm, ai.cost, ai.config, model, ticker, name, computed, data, rule_scenarios,
            user.overrides, user.scenario_overrides, rule_valuation.model,
        )  # fmt: skip
    notes += plan.notes

    overrides = {**plan.adjustments, **user.overrides}
    valuation = compute_valuation(
        analysis, price, price_as_of, overrides, moat.rating, model, user.model
    )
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
            risks=user.risks or (risk_rows(data, valuation.model) if data else []),
            about=_about(data),
        ),
    )

    _stage(ai, "writer")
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
