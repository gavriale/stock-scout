"""Step 11: the summary. Which assumptions move the value most, the paragraph that walks the chain
back, and practice questions with their reference answers (kept out of the rendered report).

The paragraph is templated from the numbers; the later language-model step may rewrite it.
"""

from dataclasses import dataclass, replace

from app.services.config_models import ValuationHistoryConfig, ValuationModelConfig
from app.services.history_calc import TTM, HistoryAnalysis
from app.services.report_doc import Step, Table, frac_pct, num, pct, usd
from app.services.valuation_assumptions import REVENUE_MARGIN
from app.services.valuation_dcf import run_dcf
from app.services.valuation_inversion import Inversion
from app.services.valuation_moat import MoatAssessment
from app.services.valuation_model import Valuation
from app.services.valuation_steps import make_block


@dataclass
class Effect:
    assumption: str
    tested: str
    low_value: float
    high_value: float

    @property
    def size(self) -> float:
        return abs(self.high_value - self.low_value)


def _nearest(values: list[float], target: float) -> int:
    return min(range(len(values)), key=lambda i: abs(values[i] - target))


def effects(valuation: Valuation) -> list[Effect]:
    """How far the base value moves across the tested range of one assumption, the others fixed.
    Read off the two sensitivity grids, so the numbers match them exactly."""
    if valuation.model == REVENUE_MARGIN:
        return _margin_effects(valuation)
    g, i = valuation.grids, valuation.base_inputs
    if g is None or i is None:
        return []
    row = _nearest(g.g1_values, i.g1)
    col = _nearest(g.r_values, i.r)
    m_col = _nearest(g.multiples, i.multiple)
    a1_row = _nearest(g.a1_values, i.a1)
    out = [
        Effect(
            "A2, g1",
            f"{_p(g.g1_values[0])} → {_p(g.g1_values[-1])}",
            g.g1_by_r[0][col],
            g.g1_by_r[-1][col],
        ),
        Effect(
            "A1, FCF_0",
            f"{num(g.a1_values[0])} → {num(g.a1_values[-1])}",
            g.a1_by_multiple[0][m_col],
            g.a1_by_multiple[-1][m_col],
        ),
        Effect(
            "A5, M",
            f"{g.multiples[0]:g} → {g.multiples[-1]:g}",
            g.a1_by_multiple[a1_row][0],
            g.a1_by_multiple[a1_row][-1],
        ),
        Effect(
            "A4, r",
            f"{_p(g.r_values[0])} → {_p(g.r_values[-1])}",
            g.g1_by_r[row][0],
            g.g1_by_r[row][-1],
        ),
    ]
    return sorted(out, key=lambda e: e.size, reverse=True)


def _margin_effects(valuation: Valuation) -> list[Effect]:
    """The same ranking for the revenue-margin model, read off its two grids (A6 x A2 and
    A5 x r), so the numbers match them exactly."""
    g, i = valuation.margin_grids, valuation.base_inputs
    if g is None or i is None or i.margin_end is None:
        return []
    row = _nearest(g.margin_values, i.margin_end)
    col = _nearest(g.g1_values, i.g1)
    m_row = _nearest(g.multiples, i.multiple)
    r_col = _nearest(g.r_values, i.r)
    out = [
        Effect(
            "A2, g1",
            f"{_p(g.g1_values[0])} → {_p(g.g1_values[-1])}",
            g.margin_by_g1[row][0],
            g.margin_by_g1[row][-1],
        ),
        Effect(
            "A6, year-10 margin",
            f"{_p(g.margin_values[0])} → {_p(g.margin_values[-1])}",
            g.margin_by_g1[0][col],
            g.margin_by_g1[-1][col],
        ),
        Effect(
            "A5, M",
            f"{g.multiples[0]:g} → {g.multiples[-1]:g}",
            g.multiple_by_r[0][r_col],
            g.multiple_by_r[-1][r_col],
        ),
        Effect(
            "A4, r",
            f"{_p(g.r_values[0])} → {_p(g.r_values[-1])}",
            g.multiple_by_r[m_row][0],
            g.multiple_by_r[m_row][-1],
        ),
    ]
    return sorted(out, key=lambda e: e.size, reverse=True)


def _p(x: float) -> str:
    return f"{x * 100:.2f}".rstrip("0").rstrip(".") + "%"


def practice(
    valuation: Valuation,
    analysis: HistoryAnalysis,
    history: ValuationHistoryConfig,
    model: ValuationModelConfig,
) -> list[tuple[str, str]]:
    """(question, reference answer) pairs, computed from this company's numbers."""
    i, base = valuation.base_inputs, valuation.base
    if i is None or base is None:
        return []
    s = model.summary
    pairs: list[tuple[str, str]] = []
    if valuation.option_value is not None and valuation.option_value > 0:
        needed = valuation.option_value * (1 + i.r) ** model.projection_years / i.multiple
        pairs.append(
            (
                "How much year-10 FCF would a business that does not yet show up in the "
                "numbers need "
                f"to produce to justify the {num(valuation.option_value, 0)} billion the market "
                "assigns "
                f"beyond the base case, at r = {_p(i.r)} and M = {i.multiple:g}? (Hint: invert "
                "the PV_TV formula.)",
                f"{num(valuation.option_value, 1)} × {1 + i.r:g}^{model.projection_years} / "
                f"{i.multiple:g} = {num(needed, 1)} billion.",
            )
        )
    latest = next((c for c in analysis.columns if c.label == TTM), None) or analysis.columns[-1]
    shares_id = "A8" if valuation.model == REVENUE_MARGIN else "A6"
    if valuation.model == REVENUE_MARGIN and i.margin_end is not None:
        points = s.practice_margin_drop_points
        lower = run_dcf(replace(i, margin_end=i.margin_end - points / 100))
        pairs.append(
            (
                f"If the year-10 margin A6 ended {points:g} points lower, which of the "
                "assumptions changes, and by roughly how much does the base value fall?",
                f"A6 falls from {_p(i.margin_end)} to {_p(i.margin_end - points / 100)}, and the "
                f"margin line from today's {_p(i.margin_start or 0.0)} bends with it. The base "
                f"value falls from {usd(base.value_per_share)} to {usd(lower.value_per_share)} "
                f"({pct((lower.value_per_share / base.value_per_share - 1) * 100, 1)}).",
            )
        )
    elif latest.revenue:
        drop = latest.revenue * s.practice_margin_drop_points / 100 * (1 - history.tax_rate)
        lower = run_dcf(replace(i, a1=i.a1 - drop))
        pairs.append(
            (
                f"If operating margin fell {s.practice_margin_drop_points:g} points, which "
                "assumption "
                "changes, and by roughly how much does the base value fall?",
                f"A1 (the cash-flow base): revenue {num(latest.revenue)} × "
                f"{s.practice_margin_drop_points:g}% × "
                f"(1 − {history.tax_rate:g}) = {num(drop)} less, so A1 = {num(i.a1 - drop)}. "
                "The base value falls "
                f"from {usd(base.value_per_share)} to {usd(lower.value_per_share)} "
                f"({pct((lower.value_per_share / base.value_per_share - 1) * 100, 1)}).",
            )
        )
    x = s.practice_share_increase
    scale = 1 - 1 / (1 + x)
    pairs.append(
        (
            f"The share count ({shares_id}) rises {frac_pct(x)} through new issuance. By how many "
            "dollars per share "
            "does the value fall, and why is the dollar loss larger in the bull case than in "
            "the bear case?",
            f"Every value falls by {pct(scale * 100, 1)}: the base by "
            f"{usd(base.value_per_share * scale)}. "
            "The percentage is the same in every scenario, so the dollar loss is largest where "
            "the value is largest.",
        )
    )
    return pairs


def summary_paragraph(
    valuation: Valuation,
    inversion: Inversion | None,
    analysis: HistoryAnalysis,
    moat: MoatAssessment,
) -> str:
    price, base = valuation.price, valuation.base
    if price is None or base is None or inversion is None:
        return (
            "The chain could not be walked back: the price or a complete ledger is missing "
            "(see Steps 3 and 7)."
        )
    sc = inversion.scenarios
    bear, bull = sc["bear"].result.value_per_share, sc["bull"].result.value_per_share
    parts = [
        f"At {usd(price)}, the value range under these assumptions is {usd(bear)} (bear) to "
        f"{usd(bull)} (bull), with {usd(base.value_per_share)} in the base case and an expected "
        "value of "
        f"{usd(inversion.expected_value)}."
    ]
    rd = valuation.reverse
    if rd is not None and rd.implied_growth is not None:
        history = {g.label: g.value_pct for g in analysis.growth}
        if valuation.model == REVENUE_MARGIN:
            five = history.get("Revenue, 5 years")
            margin_end = valuation.base_inputs.margin_end if valuation.base_inputs else None
            parts.append(
                f"The market assumes revenue growth of {pct(rd.implied_growth * 100, 1)} a year "
                f"for a decade at a {_p(margin_end or 0.0)} year-10 margin; history shows "
                + (
                    f"{pct(five, 1)} a year over five years"
                    if five is not None
                    else "no " "computable growth"
                )
                + "."
            )
        else:
            five = history.get("FCF, 5 years")
            peak = next((v for k, v in history.items() if k.startswith("FCF, from the peak")), None)
            bits = []
            if five is not None:
                bits.append(f"{pct(five, 1)} a year over five years")
            if peak is not None:
                bits.append(f"{pct(peak, 1)} a year since the peak")
            parts.append(
                f"The market assumes FCF growth of {pct(rd.implied_growth * 100, 1)} a year for a "
                "decade; history shows "
                + (" and ".join(bits) if bits else "no computable growth")
                + "."
            )
    ledger = valuation.ledger
    if valuation.model == REVENUE_MARGIN:
        parts.append(
            f"The moat is rated '{moat.rating}'; the terminal multiple is {ledger.value('A5'):g} "
            "times year-10 FCF."
            if ledger.value("A5") is not None
            else f"The moat is rated '{moat.rating}'."
        )
    else:
        parts.append(
            f"The moat is rated '{moat.rating}', which supports a terminal multiple of "
            f"{ledger.value('A5'):g}."
            if ledger.value("A5") is not None
            else f"The moat is rated '{moat.rating}'."
        )
    passed = sum(1 for _, _, ok in inversion.rules if ok)
    parts.append(f"{passed} of {len(inversion.rules)} decision rules pass.")
    return " ".join(parts)


def step11(
    valuation: Valuation,
    inversion: Inversion | None,
    analysis: HistoryAnalysis,
    moat: MoatAssessment,
    history: ValuationHistoryConfig,
    model: ValuationModelConfig,
) -> Step:
    text = model.blocks["11"]
    ranked = effects(valuation)
    top = ranked[: model.summary.top_assumptions]
    tables = []
    if top:
        tables.append(
            Table(
                ["Assumption", "Range tested", "Value per share", "Size of effect"],
                [
                    [
                        e.assumption,
                        e.tested,
                        f"{usd(e.low_value)} → {usd(e.high_value)}",
                        usd(e.size),
                    ]
                    for e in top
                ],
                title="The assumptions that move the result",
            )
        )
    rest = ranked[model.summary.top_assumptions :]
    bullets = [
        f"For comparison, {e.assumption} ({e.tested}) moves the value by only {usd(e.size)}."
        for e in rest
    ]
    pairs = practice(valuation, analysis, history, model)
    questions = [f"{n}. {q}" for n, (q, _) in enumerate(pairs, 1)]
    bullets += (["Practice questions:", *questions] if questions else []) + [model.summary.invite]
    block = make_block(
        model,
        "11",
        substitution=[],
        results={
            "assumptions_by_effect": [(e.assumption, e.size) for e in ranked],
            "practice_answers": [a for _, a in pairs],  # reference answers; not rendered
        },
        tables=tables,
        bullets=bullets,
    )
    return Step(
        "11", text.title, [block], paragraph=summary_paragraph(valuation, inversion, analysis, moat)
    )
