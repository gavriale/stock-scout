"""Step 10: Graham's defensive-investor test (The Intelligent Investor, chapter 14).

Seven criteria, each scored pass = 1, partial = 0.5, fail = 0. A criterion whose inputs are missing
is "not testable" (it scores 0 and is counted in the note), never guessed. Thresholds are in
config/valuation_model.yaml.
"""

from dataclasses import dataclass

from app.services.config_models import ValuationModelConfig
from app.services.history_calc import TTM, Column, HistoryAnalysis
from app.services.report_doc import Step, Table, num
from app.services.valuation_model import Valuation
from app.services.valuation_steps import make_block


@dataclass
class Criterion:
    name: str
    threshold: str
    actual: str
    score: float | None  # 1, 0.5, 0, or None when not testable

    @property
    def result(self) -> str:
        return (
            {1.0: "Pass", 0.5: "Half", 0.0: "Fail"}.get(self.score, "Not testable")
            if self.score is not None
            else "Not testable"
        )


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def evaluate(
    analysis: HistoryAnalysis,
    valuation: Valuation,
    dividend_years: set[int] | None,
    model: ValuationModelConfig,
) -> tuple[list[Criterion], dict[str, float | None]]:
    g = model.graham
    years = [c for c in analysis.columns if c.label != TTM]
    ttm = next((c for c in analysis.columns if c.label == TTM), None)
    latest: Column | None = ttm or (years[-1] if years else None)
    extras: dict[str, float | None] = {}
    out: list[Criterion] = []

    # 1. size
    revenue = latest.revenue if latest else None
    out.append(
        Criterion(
            "Size",
            f"Revenue ≥ ${g.size_min_revenue_billion:g}B",
            f"Revenue {num(revenue)} ({latest.label if latest else 'n/a'})",
            None if revenue is None else float(revenue >= g.size_min_revenue_billion),
        )
    )

    # 2. financial condition: current ratio and long-term debt against working capital
    ca = latest.assets_current if latest else None
    cl = latest.liabilities_current if latest else None
    ltd = latest.debt_noncurrent if latest else None
    if ca and cl and ltd is not None:
        ratio, working_capital = ca / cl, ca - cl
        ok_ratio, ok_debt = ratio >= g.current_ratio_min, ltd < working_capital
        out.append(
            Criterion(
                "Financial condition",
                f"Current ratio ≥ {g.current_ratio_min:g}, long-term debt < working capital",
                f"Current ratio {num(ca)} / {num(cl)} = {ratio:.2f}. Long-term debt {num(ltd)} "
                f"{'<' if ok_debt else '≥'} working capital {num(working_capital)}",
                (ok_ratio + ok_debt) / 2,
            )
        )
    else:
        out.append(
            Criterion(
                "Financial condition",
                f"Current ratio ≥ {g.current_ratio_min:g}, long-term debt < working capital",
                "Current assets, current liabilities or long-term debt missing",
                None,
            )
        )

    # 3. earnings positive in each of the last N years
    recent = years[-g.earnings_years :]
    incomes = [c.net_income for c in recent]
    if len(recent) == g.earnings_years and None not in incomes:
        losses = [c.label for c in recent if (c.net_income or 0) <= 0]
        out.append(
            Criterion(
                "Positive earnings 10 years",
                f"Every year in {recent[0].label}–{recent[-1].label}",
                "No losses" if not losses else f"Losses in {', '.join(losses)}",
                float(not losses),
            )
        )
    else:
        out.append(
            Criterion(
                "Positive earnings 10 years",
                f"Every one of the last {g.earnings_years} years",
                "Fewer years of data than that",
                None,
            )
        )

    # 4. dividends for 20 years (the list of dividend years comes from the price source)
    if dividend_years is None or not years:
        out.append(
            Criterion("Dividend 20 years", "Uninterrupted", "No dividend history available", None)
        )
    else:
        last_year = int(years[-1].label)
        wanted = set(range(last_year - g.dividend_years + 1, last_year + 1))
        missing = sorted(wanted - dividend_years)
        out.append(
            Criterion(
                f"Dividend {g.dividend_years} years",
                "Uninterrupted",
                "Never paid"
                if not dividend_years
                else f"No dividend in {len(missing)} of {g.dividend_years} years",
                float(not missing),
            )
        )

    # 5-7. EPS growth, P/E on average earnings, P/E x P/B
    n = g.eps_average_years
    eps = [
        (c.label, c.net_income / c.shares) for c in years if c.net_income is not None and c.shares
    ]
    if len(eps) >= 2 * n:
        start = _mean([e for _, e in eps[:n]])
        end = _mean([e for _, e in eps[-n:]])
        extras["eps_start"], extras["eps_end"] = start, end
        growth = (end / start - 1) if start > 0 else None
        out.append(
            Criterion(
                f"EPS growth ≥ {g.eps_growth_min * 100:g}% over 10 years",
                f"{n}-year averages at both ends",
                f"`{num(start)}` ({eps[0][0]}–{eps[n - 1][0]}) → `{num(end)}` "
                f"({eps[-n][0]}–{eps[-1][0]})"
                + (f", growth {growth * 100:.1f}%" if growth is not None else ". Negative base"),
                float(growth is not None and growth >= g.eps_growth_min),
            )
        )
        price = valuation.price
        if price is not None and end > 0:
            pe = price / end
            extras["pe_average"] = pe
            out.append(
                Criterion(
                    f"P/E on {n}-year earnings ≤ {g.pe_max:g}",
                    "",
                    f"{num(price, 2)} / {num(end)} = {pe:.1f}",
                    float(pe <= g.pe_max),
                )
            )
            shares, equity = (latest.shares, latest.equity) if latest else (None, None)
            if shares and equity:
                pb = price / (equity / shares)
                extras["pe_times_pb"] = pe * pb
                out.append(
                    Criterion(
                        f"P/E × P/B ≤ {g.pe_pb_max:g}",
                        "",
                        f"{pe:.1f} × {pb:.2f} = {pe * pb:,.1f} (P/B = {num(price, 2)} / "
                        f"{num(equity / shares, 2)})",
                        float(pe * pb <= g.pe_pb_max),
                    )
                )
            else:
                out.append(
                    Criterion(
                        f"P/E × P/B ≤ {g.pe_pb_max:g}", "", "Equity or share count missing", None
                    )
                )
        else:
            reason = "No price" if price is None else "Average earnings are not positive"
            out.append(
                Criterion(
                    f"P/E on {n}-year earnings ≤ {g.pe_max:g}",
                    "",
                    reason,
                    None if price is None else 0.0,
                )
            )
            out.append(
                Criterion(
                    f"P/E × P/B ≤ {g.pe_pb_max:g}", "", reason, None if price is None else 0.0
                )
            )
    else:
        for name in (
            f"EPS growth ≥ {g.eps_growth_min * 100:g}% over 10 years",
            f"P/E on {n}-year earnings ≤ {g.pe_max:g}",
            f"P/E × P/B ≤ {g.pe_pb_max:g}",
        ):
            out.append(Criterion(name, "", "Not enough years of earnings per share", None))
    return out, extras


def step10(
    analysis: HistoryAnalysis,
    valuation: Valuation,
    dividend_years: set[int] | None,
    model: ValuationModelConfig,
) -> Step:
    text = model.blocks["10"]
    criteria, extras = evaluate(analysis, valuation, dividend_years, model)
    total = sum(c.score or 0.0 for c in criteria)
    untestable = [c.name for c in criteria if c.score is None]
    table = Table(
        ["Criterion", "Threshold", "Actual", "Result"],
        [[c.name, c.threshold, c.actual, c.result] for c in criteria],
    )
    bullets = []
    if untestable:
        bullets.append(f"Not testable (scored 0): {', '.join(untestable)}.")
    ttm = next((c for c in analysis.columns if c.label == TTM), None)
    if valuation.price is not None and ttm and ttm.net_income and ttm.shares and ttm.net_income > 0:
        ttm_pe = valuation.price / (ttm.net_income / ttm.shares)
        extras["pe_ttm"] = ttm_pe
        bullets.append(f"P/E on TTM GAAP earnings: {ttm_pe:.1f}.")
    block = make_block(
        model,
        "10",
        substitution=[f"Score: {total:g} out of {len(criteria)}"],
        results={"score": total, "out_of": len(criteria), **extras},
        tables=[table],
        bullets=bullets,
    )
    block.headline = f"{total:g} out of {len(criteria)}"
    return Step("10", text.title, [block], transition=text.transition)
