"""Step 8: the moat. The quantitative evidence (ROIC against the bar, margins) comes from Step 2 and
proposes a rating by rule; the sources of an advantage, the threats and a second opinion are
research and come from the caller. A rating that differs from the proposal needs a written reason.
"""

from dataclasses import dataclass, field
from typing import Any

from app.services.config_models import ValuationHistoryConfig, ValuationModelConfig
from app.services.history_calc import TTM, HistoryAnalysis
from app.services.report_doc import Step, Table, frac_pct, pct
from app.services.valuation_assumptions import AssumptionRejectedError
from app.services.valuation_model import Valuation
from app.services.valuation_steps import make_block

RATINGS = ("none", "narrow", "wide")


@dataclass
class MoatAssessment:
    proposed: str
    rating: str
    rating_source: str  # "rule" or "caller"
    rating_reason: str | None
    years_above_bar: list[str]
    years_looked_at: int
    sources: list[dict[str, str]]
    threats: list[str]
    second_opinion: dict[str, str] | None
    roic_last: float | None = None
    roic_peak: float | None = None
    margin_first: tuple[str, float] | None = None
    margin_last: tuple[str, float] | None = None
    margin_range: tuple[float, float] | None = None
    notes: list[str] = field(default_factory=list)


def assess_moat(
    analysis: HistoryAnalysis,
    inputs: dict[str, Any],
    model: ValuationModelConfig,
    history: ValuationHistoryConfig,
) -> MoatAssessment:
    cfg = model.moat
    years = [c for c in analysis.columns if c.label != TTM][-cfg.evidence_years :]
    roic = {c.label: analysis.derived[c.label].roic_pct for c in years}
    known = {k: v for k, v in roic.items() if v is not None}
    above = [k for k, v in known.items() if v > history.roic_bar_pct]
    share = len(above) / len(known) if known else 0.0
    proposed = (
        "wide" if share >= cfg.wide_share else "narrow" if share >= cfg.narrow_share else "none"
    )

    given = inputs.get("rating")
    reason = (inputs.get("rating_reason") or "").strip() or None
    rating, source = proposed, "rule"
    if given is not None:
        if given not in RATINGS:
            raise AssumptionRejectedError(f"The moat rating must be one of {', '.join(RATINGS)}.")
        unreasoned = reason is None or len(reason) < model.min_justification_chars
        if given != proposed and unreasoned:
            raise AssumptionRejectedError(
                f"A moat rating of '{given}' differs from the rule's '{proposed}': give a "
                f"written reason of at least {model.min_justification_chars} characters."
            )
        rating, source = given, "caller"

    raw_margins = {c.label: analysis.derived[c.label].operating_margin_pct for c in years}
    margins: dict[str, float] = {k: v for k, v in raw_margins.items() if v is not None}
    first = next(iter(margins.items()), None)
    last = next(reversed(margins.items()), None) if margins else None
    return MoatAssessment(
        proposed=proposed,
        rating=rating,
        rating_source=source,
        rating_reason=reason,
        years_above_bar=above,
        years_looked_at=len(known),
        sources=list(inputs.get("sources") or []),
        threats=list(inputs.get("threats") or []),
        second_opinion=inputs.get("second_opinion"),
        roic_last=known.get(years[-1].label) if years else None,
        roic_peak=max(known.values()) if known else None,
        margin_first=first,
        margin_last=last,
        margin_range=(min(margins.values()), max(margins.values())) if margins else None,
    )


def step8(
    moat: MoatAssessment,
    valuation: Valuation,
    model: ValuationModelConfig,
    history: ValuationHistoryConfig,
) -> Step:
    text = model.blocks["8"]
    bar = history.roic_bar_pct
    substitution = [
        f"ROIC above {bar:g}% in {len(moat.years_above_bar)} of {moat.years_looked_at} years"
        + (f" ({', '.join(moat.years_above_bar)})" if moat.years_above_bar else ""),
    ]
    if moat.roic_last is not None:
        substitution.append(
            f"ROIC in the latest fiscal year: {pct(moat.roic_last)}; peak: {pct(moat.roic_peak)}"
        )
    if moat.margin_first and moat.margin_last and moat.margin_range:
        substitution.append(
            f"Operating margin {moat.margin_first[0]}: {pct(moat.margin_first[1], 1)}, "
            f"{moat.margin_last[0]}: {pct(moat.margin_last[1], 1)}; range "
            f"{pct(moat.margin_range[0], 1)} "
            f"to {pct(moat.margin_range[1], 1)}"
        )
    share = len(moat.years_above_bar) / moat.years_looked_at if moat.years_looked_at else 0.0
    substitution.append(
        f"Rule: {frac_pct(share)} of years above the bar → '{moat.proposed}' "
        f"(wide from {frac_pct(model.moat.wide_share)}, narrow from "
        f"{frac_pct(model.moat.narrow_share)})"
    )
    given = {str(s.get("source", "")).lower(): s for s in moat.sources}
    rows = []
    for name in model.moat.sources:
        found = given.get(name.lower())
        rows.append(
            [
                name.capitalize(),
                found.get("applies", "") if found else "Not assessed",
                found.get("evidence", "") if found else "Needs research (not done by this code).",
            ]
        )
    tables = [Table(["Source", "Applies?", "Evidence"], rows, title="Moat sources")]
    bullets = [f"Threats: {t}" for t in moat.threats] or [
        "Threats: none supplied (needs research)."
    ]
    if moat.second_opinion:
        so = moat.second_opinion
        bullets.append(
            f"Second opinion ({so.get('name', 'analyst')}): {so.get('rating', 'n/a')}"
            + (f". {so['note']}" if so.get("note") else "")
        )
    bullets.append(
        f"Rating: **{moat.rating} moat** ("
        + (
            "proposed by the rule"
            if moat.rating_source == "rule"
            else f"set by the caller: {moat.rating_reason}"
        )
        + ")."
    )
    ledger = valuation.ledger
    typical = model.defaults.terminal_multiple.get(moat.rating)
    a2, a3, a5 = (ledger.value(i) for i in ("A2", "A3", "A5"))
    if a5 is not None and typical is not None:
        relation = "equal to" if a5 == typical else "above" if a5 > typical else "below"
        bullets.append(
            f"A5 = {a5:g} is {relation} the {typical:g} that a '{moat.rating}' moat maps to."
        )
    if a2 is not None and a3 is not None:
        bullets.append(
            f"A2 = {frac_pct(a2, 1)} and A3 = {frac_pct(a3, 1)} rest on the growth history of "
            "Step 2.3 and on "
            "the risks of Step 7, not on the moat rating alone."
        )
    block = make_block(
        model,
        "8",
        substitution=substitution,
        results={
            "rating": moat.rating,
            "proposed_rating": moat.proposed,
            "years_above_bar": moat.years_above_bar,
            "years_looked_at": moat.years_looked_at,
            "terminal_multiple_for_rating": typical,
        },
        tables=tables,
        bullets=bullets,
    )
    block.headline = f"{moat.rating.capitalize()} moat"
    return Step("8", text.title, [block], transition=text.transition)
