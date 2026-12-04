"""Steps 3-6 of the valuation report as document blocks: the assumption ledger, the DCF, the
margin of safety and the reverse DCF. Each carries its formula, its substitution with the real
numbers and its results; the interpretation ("what it means") is left for the language-model step.
"""

from app.services.config_models import ValuationModelConfig
from app.services.history_calc import TTM, HistoryAnalysis
from app.services.report_doc import Block, Step, Table, frac_pct, num, pct, usd
from app.services.valuation_assumptions import REVENUE_MARGIN, Assumption, ids_for
from app.services.valuation_model import Valuation


def tv_share_text(share: float) -> str:
    """The terminal value's share of the operating value. Over 100% means the explicit years burn
    cash (their PV is negative), so the terminal value is more than the whole."""
    if share > 1:
        return f"{pct(share * 100, 1)} (over 100%: the explicit years burn cash)"
    return pct(share * 100, 1)


def _plain_pct(x: float) -> str:
    return f"{x * 100:.2f}".rstrip("0").rstrip(".") + "%".replace("-", "−")


def _value_text(a: Assumption, model: str = "cash_flow") -> str:
    if a.value is None:
        return "not set"
    margin_model = model == REVENUE_MARGIN
    if a.id in ("A2", "A3", "A4") or (margin_model and a.id == "A6"):
        return _plain_pct(a.value)
    if a.id == "A5":
        return f"{a.value:g}"
    if a.id == ("A8" if margin_model else "A6"):
        return f"{a.value:.3f} billion"
    return num(a.value)


def make_block(config: ValuationModelConfig, id: str, **fields: object) -> Block:
    text = config.blocks[id]
    return Block(
        id=id,
        title=text.title,
        what_we_do=text.what_we_do,
        why=text.why,
        formula=text.formula,
        transition=text.transition,
        pitfall=text.pitfall,
        **fields,  # type: ignore[arg-type]
    )


def step3(valuation: Valuation, config: ValuationModelConfig) -> Step:
    model = valuation.ledger.model
    ids = ids_for(model)
    rows = []
    for id in ids:
        a = valuation.ledger.items[id]
        source = a.source + (" (outside the usual range, with a reason)" if a.outside_range else "")
        rows.append([id, a.label, _value_text(a, model), a.reason, source])
    missing = [id for id in ids if valuation.ledger.items[id].value is None]
    bullets = [
        'These assumptions give the value under these assumptions, not "the fair value": two '
        "analysts with the same data would set them differently."
    ]
    if model == REVENUE_MARGIN:
        bullets.append(
            "This report uses the revenue-margin model, not the cash-flow model. "
            + (valuation.model_reason or "")
            + " Free cash flow is projected as revenue × margin, with the margin moving in a "
            "straight line from today's (FCF − SBC) margin to A6 in year 10."
        )
        start = valuation.ledger.margin_start
        if start is None:
            bullets.append(
                "Today's (FCF − SBC) margin cannot be computed: SEC has no figure for it."
            )
        else:
            bullets.append(
                f"Today's (FCF − SBC) margin, the start of that line: {_plain_pct(start)}."
            )
    if missing:
        bullets.append(
            f"Not set: {', '.join(missing)}. The data cannot support a default for these; "
            "supply a value (with a reason) to continue."
        )
    block = make_block(
        config,
        "3",
        substitution=[],
        results={id: a.value for id, a in valuation.ledger.items.items()},
        tables=[Table(["#", "Assumption", "Value", "Reason", "Source"], rows)],
        bullets=bullets,
    )
    set_by = [a.source for a in valuation.ledger.items.values()]
    adjusted = sum(1 for src in set_by if src == "model adjustment")
    block.headline = (
        f"{len(ids)} assumptions: {set_by.count('rule default')} from rules, "
        f"{set_by.count('override')} overridden"
        + (f", {adjusted} adjusted by the model" if adjusted else "")
    )
    return Step("3", config.blocks["3"].title, [block], transition=config.blocks["3"].transition)


def step4(valuation: Valuation, config: ValuationModelConfig) -> Step:
    text = config.blocks["4"]
    if valuation.model == REVENUE_MARGIN and valuation.margin_grids is not None:
        return _step4_margin(valuation, config)
    if valuation.base is None or valuation.grids is None or valuation.base_inputs is None:
        block = make_block(
            config,
            "4",
            substitution=["Not computed: the ledger is incomplete (see Step 3)."],
            results={"value_per_share": None},
        )
        return Step("4", text.title, [block], transition=text.transition)
    base, i, g = valuation.base, valuation.base_inputs, valuation.grids
    first = base.years[0]
    years = config.projection_years
    time_value = 100 / (1 + i.r) ** years
    substitution = [
        f"At {_plain_pct(i.r)}: 100 / {1 + i.r:g}^{years} = {usd(time_value)}. That is, $100 in "
        f"year {years} is worth {usd(time_value)} today.",
        f"Year 1: FCF_1 = {num(i.a1)} × {1 + i.g1:g} = {num(first.fcf)}, then PV_1 = "
        f"{num(first.fcf)} / {1 + i.r:g} = {num(first.pv)}",
        f"ΣPV = {num(base.sum_pv)}",
        f"TV = {num(base.years[-1].fcf)} × {i.multiple:g} = {num(base.terminal_value)}, "
        "and PV_TV = "
        f"{num(base.terminal_value)} / {1 + i.r:g}^{years} = {num(base.pv_terminal)}",
        f"equity value = {num(base.sum_pv)} + {num(base.pv_terminal)} + {num(i.net_cash)} = "
        f"{num(base.equity_value)}",
        f"value per share = {num(base.equity_value)} / {num(i.shares)} = "
        f"{usd(base.value_per_share)}",
    ]
    projection = Table(
        ["Year", *[str(y.t) for y in base.years]],
        [
            ["FCF", *[num(y.fcf) for y in base.years]],
            ["Discount factor", *[f"{y.discount_factor:.4f}" for y in base.years]],
            ["PV", *[num(y.pv) for y in base.years]],
        ],
    )
    sens = config.sensitivity
    mid_r = sens.r_offsets_pp.index(0) if 0 in sens.r_offsets_pp else None
    mid_g = sens.g1_offsets_pp.index(0) if 0 in sens.g1_offsets_pp else None
    grid1 = Table(
        ["g1 \\ r", *[_plain_pct(r) for r in g.r_values]],
        [
            [
                _plain_pct(g1),
                *[
                    (f"**{v:.2f}**" if (ri == mid_r and gi == mid_g) else f"{v:.2f}")
                    for ri, v in enumerate(row)
                ],
            ]
            for gi, (g1, row) in enumerate(zip(g.g1_values, g.g1_by_r, strict=True))
        ],
        title=f"Sensitivity 1: g1 × r (M = {i.multiple:g}, g2 halfway between g1 and "
        f"{_plain_pct(config.defaults.terminal_growth)})",
    )
    base_m = g.multiples.index(i.multiple)
    grid2 = Table(
        ["A1 \\ M", *[f"{m:g}" for m in g.multiples]],
        [
            [
                f"{num(a1)} ({label})",
                *[
                    (
                        f"**{v:.2f}**"
                        if (label == "the ledger's A1" and mi == base_m)
                        else f"{v:.2f}"
                    )
                    for mi, v in enumerate(row)
                ],
            ]
            for a1, label, row in zip(g.a1_values, g.a1_labels, g.a1_by_multiple, strict=True)
        ],
        title=f"Sensitivity 2: A1 × M (g1 = {_plain_pct(i.g1)}, r = {_plain_pct(i.r)})",
    )
    highest = max(max(r) for r in g.g1_by_r + g.a1_by_multiple)
    block = make_block(
        config,
        "4",
        substitution=substitution,
        results={
            "value_per_share": base.value_per_share,
            "equity_value": base.equity_value,
            "sum_pv": base.sum_pv,
            "terminal_value_share_pct": base.terminal_share * 100,
            "highest_value_in_grids": highest,
        },
        tables=[projection, grid1, grid2],
        bullets=[
            f"The terminal value is {pct(base.terminal_share * 100, 1)} of the operating value. "
            "The higher that share, the more the value depends on a guess about the distant future."
        ],
    )
    block.headline = f"{usd(base.value_per_share)} per share"
    return Step("4", text.title, [block], transition=text.transition)


def step5(valuation: Valuation, config: ValuationModelConfig) -> Step:
    text = config.blocks["5"]
    base, price, mos = valuation.base, valuation.price, valuation.margin_of_safety
    if base is None or price is None or mos is None:
        why_not = "the price is unavailable" if price is None else "the DCF was not computed"
        if base is not None and base.value_per_share <= 0:
            why_not = (
                f"the base-case value ({usd(base.value_per_share)}) is not positive, so "
                "(value − price) / value means nothing"
            )
        block = make_block(
            config,
            "5",
            substitution=[f"Not computed: {why_not}."],
            results={"margin_of_safety_pct": None},
        )
        return Step("5", text.title, [block], transition=text.transition)
    value = base.value_per_share
    needed = config.margin_of_safety_min
    substitution = [
        f"({num(value, 2)} − {num(price, 2)}) / {num(value, 2)} = {pct(mos * 100)}",
        f"The price is {price / value:.1f}x the base-case value." if value > 0 else "",
    ]
    ok = mos >= needed
    block = make_block(
        config,
        "5",
        substitution=[s for s in substitution if s],
        results={
            "margin_of_safety_pct": mos * 100,
            "price_to_value": price / value if value else None,
            "meets_threshold": ok,
            "threshold_pct": needed * 100,
        },
        bullets=[
            f"Margin of safety {pct(mos * 100, 1)} vs. the {frac_pct(needed)} Graham asks for: "
            + ("meets it." if ok else "does not meet it.")
        ],
    )
    block.headline = (
        f"{pct(mos * 100, 0)}. "
        + ("A margin of safety." if ok else "No margin of safety.")
        + (f" The price is {price / value:.1f}x the base-case value." if value > 0 else "")
    )
    return Step("5", text.title, [block], transition=text.transition)


def step6(valuation: Valuation, analysis: HistoryAnalysis, config: ValuationModelConfig) -> Step:
    text = config.blocks["6"]
    if valuation.model == REVENUE_MARGIN:
        return _step6_margin(valuation, analysis, config)
    rd, i, base, price = valuation.reverse, valuation.base_inputs, valuation.base, valuation.price
    if rd is None or i is None or base is None or price is None:
        block = make_block(
            config,
            "6",
            substitution=["Not computed: needs a price and a complete ledger."],
            results={},
        )
        return Step("6", text.title, [block], transition=text.transition)
    if rd.implied_growth is None:
        block = make_block(
            config,
            "6",
            substitution=[f"No solution: {rd.reason}."],
            results={"implied_growth_pct": None},
        )
        return Step("6", text.title, [block], transition=text.transition)
    g = rd.implied_growth
    cfg = config.reverse_dcf
    substitution = [
        f"V rises with g. Bisection: start with the range [{pct(cfg.lower * 100, 0)}, "
        f"{pct(cfg.upper * 100, 0)}], test the midpoint, and keep the half that contains the "
        "price. "
        f"After {cfg.iterations} halvings: g = {pct(g * 100)}.",
        f"Check: V({pct(g * 100)}) = {usd(rd.check_value)}",
    ]
    last = [c for c in analysis.columns if c.label != TTM][-1] if analysis.columns else None
    implied_fcf = rd.implied_fcf_year10
    results = {
        "implied_growth_pct": g * 100,
        "implied_fcf_year10": implied_fcf,
        "required_a1": rd.required_a1,
        "market_cap": valuation.market_cap,
        "option_value": valuation.option_value,
        "option_per_share": valuation.option_per_share,
    }
    bullets: list[str] = []
    if implied_fcf is not None and last is not None and last.revenue:
        substitution.append(
            f"FCF in year 10: {num(i.a1)} × {1 + g:.4f}^10 = {num(implied_fcf, 2)}. That is "
            f"{implied_fcf / last.revenue:.1f}x the {last.label} revenue ({num(last.revenue)})."
        )
        margin = cfg.reference_fcf_margin
        revenue_needed = implied_fcf / margin
        substitution.append(
            f"At a {frac_pct(margin)} FCF margin, year-10 revenue would need to be "
            f"{num(implied_fcf, 2)} / {margin:g} = {num(revenue_needed, 0)} billion, "
            f"{revenue_needed / last.revenue:.0f}x the {last.label} revenue."
        )
        results["implied_revenue_year10"] = revenue_needed
    if rd.required_a1 is not None:
        substitution.append(
            f"Another way to read it: at the base growth rates, A1 would need to be "
            f"{num(rd.required_a1)} instead of {num(i.a1)}, i.e. {rd.required_a1 / i.a1:.1f}x."
        )
    if valuation.option_value is not None and valuation.market_cap:
        substitution.append(
            f"Value the market assigns beyond the base case: {num(valuation.market_cap, 1)} − "
            f"{num(base.equity_value, 1)} = {num(valuation.option_value, 1)} billion, "
            f"{pct(valuation.option_value / valuation.market_cap * 100, 1)} of the market cap "
            f"({usd(valuation.option_per_share)} per share)."
        )
        results["option_share_of_market_cap_pct"] = (
            valuation.option_value / valuation.market_cap * 100
        )
    history_rows = [["What the price assumes (10 years)", f"**{pct(g * 100)}**"]]
    for growth in analysis.growth:
        if growth.label.startswith("FCF"):
            history_rows.append(
                [
                    f"History: {growth.label}"
                    + (
                        "" if "(" in growth.label else f" ({growth.start_label}–{growth.end_label})"
                    ),
                    pct(growth.value_pct)
                    if growth.value_pct is not None
                    else f"not computable ({growth.reason})",
                ]
            )
    block = make_block(
        config,
        "6",
        substitution=substitution,
        results=results,
        tables=[Table(["", "FCF growth per year"], history_rows)],
        bullets=bullets,
    )
    block.headline = f"The market assumes FCF growth of {pct(g * 100)} a year for 10 years"
    return Step("6", text.title, [block], transition=text.transition)


MARGIN_FORMULA = (
    "FCF_t = Revenue_t × margin_t; Revenue_t = Revenue_(t−1) × (1 + g); "
    "margin_t = m_0 + (A6 − m_0) × t / 10; PV_t = FCF_t / (1 + r)^t; TV = FCF_10 × M"
)


def _step4_margin(valuation: Valuation, config: ValuationModelConfig) -> Step:
    """Step 4 for the revenue-margin model: the same discounting, over revenue × margin."""
    text = config.blocks["4"]
    assert valuation.base is not None and valuation.base_inputs is not None
    assert valuation.margin_grids is not None
    base, i, g = valuation.base, valuation.base_inputs, valuation.margin_grids
    assert i.margin_start is not None and i.margin_end is not None
    first = base.years[0]
    years = config.projection_years
    time_value = 100 / (1 + i.r) ** years
    substitution = [
        f"At {_plain_pct(i.r)}: 100 / {1 + i.r:g}^{years} = {usd(time_value)}. That is, $100 in "
        f"year {years} is worth {usd(time_value)} today.",
        f"Year 1: Revenue_1 = {num(i.a1)} × {1 + i.g1:g} = {num(first.revenue)}; margin_1 = "
        f"{_plain_pct(i.margin_start)} + ({_plain_pct(i.margin_end)} − "
        f"{_plain_pct(i.margin_start)})"
        f" × 1/{years} = {_plain_pct(first.margin or 0.0)}; FCF_1 = {num(first.revenue)} × "
        f"{first.margin:.4f} = {num(first.fcf)}, then PV_1 = {num(first.fcf)} / {1 + i.r:g} = "
        f"{num(first.pv)}",
        f"ΣPV = {num(base.sum_pv)}",
        f"TV = {num(base.years[-1].fcf)} × {i.multiple:g} = {num(base.terminal_value)}, and PV_TV "
        f"= {num(base.terminal_value)} / {1 + i.r:g}^{years} = {num(base.pv_terminal)}",
        f"equity value = {num(base.sum_pv)} + {num(base.pv_terminal)} + {num(i.net_cash)} = "
        f"{num(base.equity_value)}",
        f"value per share = {num(base.equity_value)} / {num(i.shares)} = "
        f"{usd(base.value_per_share)}",
    ]
    projection = Table(
        ["Year", *[str(y.t) for y in base.years]],
        [
            ["Revenue", *[num(y.revenue) for y in base.years]],
            ["Margin (FCF − SBC)", *[_plain_pct(y.margin or 0.0) for y in base.years]],
            ["FCF", *[num(y.fcf) for y in base.years]],
            ["Discount factor", *[f"{y.discount_factor:.4f}" for y in base.years]],
            ["PV", *[num(y.pv) for y in base.years]],
        ],
    )
    sens = config.margin_model.sensitivity
    mid_margin = sens.margin_offsets_pp.index(0) if 0 in sens.margin_offsets_pp else None
    mid_g = sens.growth_offsets_pp.index(0) if 0 in sens.growth_offsets_pp else None
    grid1 = Table(
        ["A6 \\ A2", *[_plain_pct(g1) for g1 in g.g1_values]],
        [
            [
                _plain_pct(m),
                *[
                    (f"**{v:.2f}**" if (mi == mid_margin and gi == mid_g) else f"{v:.2f}")
                    for gi, v in enumerate(row)
                ],
            ]
            for mi, (m, row) in enumerate(zip(g.margin_values, g.margin_by_g1, strict=True))
        ],
        title=f"Sensitivity 1: A6 × A2 (A3 halfway between A2 and "
        f"{_plain_pct(config.defaults.terminal_growth)}, M = {i.multiple:g}, "
        f"r = {_plain_pct(i.r)})",
    )
    mid_r = sens.r_offsets_pp.index(0) if 0 in sens.r_offsets_pp else None
    base_m = g.multiples.index(i.multiple)
    grid2 = Table(
        ["M \\ r", *[_plain_pct(r) for r in g.r_values]],
        [
            [
                f"{m:g}",
                *[
                    (f"**{v:.2f}**" if (mi == base_m and ri == mid_r) else f"{v:.2f}")
                    for ri, v in enumerate(row)
                ],
            ]
            for mi, (m, row) in enumerate(zip(g.multiples, g.multiple_by_r, strict=True))
        ],
        title=f"Sensitivity 2: A5 × r (A2 = {_plain_pct(i.g1)}, A6 = {_plain_pct(i.margin_end)})",
    )
    highest = max(max(r) for r in g.margin_by_g1 + g.multiple_by_r)
    block = make_block(
        config,
        "4",
        substitution=substitution,
        results={
            "value_per_share": base.value_per_share,
            "equity_value": base.equity_value,
            "sum_pv": base.sum_pv,
            "terminal_value_share_pct": base.terminal_share * 100,
            "highest_value_in_grids": highest,
            "model": REVENUE_MARGIN,
        },
        tables=[projection, grid1, grid2],
        bullets=[
            f"The terminal value is {tv_share_text(base.terminal_share)} of the operating value. "
            "The higher that share, the more the value depends on a guess about the distant "
            "future.",
            "The cash flow here is revenue × a margin that does not exist yet: the value rests "
            "on the margin A6 being reached, so read Sensitivity 1 first.",
        ],
    )
    block.formula = MARGIN_FORMULA
    block.headline = f"{usd(base.value_per_share)} per share"
    return Step("4", text.title, [block], transition=text.transition)


def _step6_margin(
    valuation: Valuation, analysis: HistoryAnalysis, config: ValuationModelConfig
) -> Step:
    """Step 6 for the revenue-margin model: the revenue growth the price needs at the A6 margin,
    and the A6 margin it needs at the base growth rates."""
    text = config.blocks["6"]
    rd, i, base, price = valuation.reverse, valuation.base_inputs, valuation.base, valuation.price
    if rd is None or i is None or base is None or price is None:
        block = make_block(
            config,
            "6",
            substitution=["Not computed: needs a price and a complete ledger."],
            results={},
        )
        return Step("6", text.title, [block], transition=text.transition)
    if rd.implied_growth is None or i.margin_end is None:
        block = make_block(
            config,
            "6",
            substitution=[f"No solution: {rd.reason}."],
            results={"implied_growth_pct": None},
        )
        return Step("6", text.title, [block], transition=text.transition)
    g = rd.implied_growth
    cfg = config.reverse_dcf
    last = [c for c in analysis.columns if c.label != TTM][-1] if analysis.columns else None
    substitution = [
        f"V rises with g. Bisection at the A6 margin ({_plain_pct(i.margin_end)}): start with the "
        f"range [{pct(cfg.lower * 100, 0)}, {pct(cfg.upper * 100, 0)}], test the midpoint, and "
        f"keep the half that contains the price. After {cfg.iterations} halvings: g = "
        f"{pct(g * 100)}.",
        f"Check: V({pct(g * 100)}) = {usd(rd.check_value)}",
    ]
    results: dict[str, object] = {
        "implied_growth_pct": g * 100,
        "implied_fcf_year10": rd.implied_fcf_year10,
        "implied_revenue_year10": rd.implied_revenue_year10,
        "required_margin_pct": None if rd.required_margin is None else rd.required_margin * 100,
        "market_cap": valuation.market_cap,
        "option_value": valuation.option_value,
        "option_per_share": valuation.option_per_share,
        "model": REVENUE_MARGIN,
    }
    if rd.implied_revenue_year10 is not None:
        substitution.append(
            f"Revenue in year 10: {num(i.a1)} × {1 + g:.4f}^10 = "
            f"{num(rd.implied_revenue_year10, 2)}"
            f", {rd.implied_revenue_year10 / i.a1:.1f}x today's revenue; at the "
            f"{_plain_pct(i.margin_end)} margin, FCF in year 10 = {num(rd.implied_fcf_year10, 2)}."
        )
    if rd.required_margin is not None:
        substitution.append(
            f"The other way round: at the base growth rates ({_plain_pct(i.g1)} then "
            f"{_plain_pct(i.g2)}), the year-10 margin would have to be "
            f"{pct(rd.required_margin * 100, 1)} instead of {_plain_pct(i.margin_end)}."
        )
    else:
        substitution.append(
            "At the base growth rates no year-10 margin in the search range reaches the price."
        )
    if valuation.option_value is not None and valuation.market_cap:
        substitution.append(
            f"Value the market assigns beyond the base case: {num(valuation.market_cap, 1)} − "
            f"{num(base.equity_value, 1)} = {num(valuation.option_value, 1)} billion, "
            f"{pct(valuation.option_value / valuation.market_cap * 100, 1)} of the market cap "
            f"({usd(valuation.option_per_share)} per share)."
        )
        results["option_share_of_market_cap_pct"] = (
            valuation.option_value / valuation.market_cap * 100
        )
    rows = [["What the price assumes (10 years, at the A6 margin)", f"**{pct(g * 100)}**"]]
    if rd.required_margin is not None:
        rows.append(
            ["Year-10 margin the price needs (base growth)", pct(rd.required_margin * 100, 1)]
        )
    for growth in analysis.growth:
        if growth.label.startswith("Revenue"):
            rows.append(
                [
                    f"History: {growth.label}",
                    pct(growth.value_pct)
                    if growth.value_pct is not None
                    else f"not computable ({growth.reason})",
                ]
            )
    if last is not None and last.revenue:
        rows.append([f"Revenue {last.label}", num(last.revenue)])
    block = make_block(
        config,
        "6",
        substitution=substitution,
        results=results,
        tables=[Table(["", "Revenue growth per year"], rows)],
        bullets=[],
    )
    block.headline = (
        f"The market assumes revenue growth of {pct(g * 100)} a year for 10 years at a "
        f"{_plain_pct(i.margin_end)} margin"
        + (
            f", or a {pct(rd.required_margin * 100, 1)} margin at the base growth"
            if rd.required_margin is not None
            else ""
        )
    )
    return Step("6", text.title, [block], transition=text.transition)
