"""Step 9: management and capital allocation: what was done with the cash and the shares, and
Buffett's test of whether each retained dollar created at least a dollar of market value."""

from datetime import date

from app.services.config_models import ValuationModelConfig
from app.services.history_calc import TTM, HistoryAnalysis
from app.services.report_doc import Step, num, pct, usd
from app.services.valuation_model import Valuation
from app.services.valuation_steps import make_block


def step9(
    analysis: HistoryAnalysis,
    valuation: Valuation,
    first_close: tuple[int, float, date] | None,
    model: ValuationModelConfig,
) -> Step:
    text = model.blocks["9"]
    years = [c for c in analysis.columns if c.label != TTM]
    ttm = next((c for c in analysis.columns if c.label == TTM), None)
    latest = ttm or (years[-1] if years else None)
    first = years[0] if years else None
    d = analysis.derived
    bullets: list[str] = []
    results: dict[str, object] = {}
    substitution: list[str] = []

    # buybacks, with the price paid where SEC gives both the dollars and the shares
    bought = [(c, c.buybacks) for c in years if c.buybacks]
    if bought:
        total = sum(v for _, v in bought)
        bullets.append(f"Buybacks: {num(total)} billion in total over {len(bought)} years.")
        value = valuation.base.value_per_share if valuation.base else None
        for c, amount in bought:
            if c.buyback_shares:
                paid = amount / c.buyback_shares
                versus = f" vs. the Step 4 base value {usd(value)}" if value is not None else ""
                bullets.append(
                    f"  {c.label}: {num(amount)} billion for {num(c.buyback_shares)} billion "
                    f"shares = {usd(paid)} per share{versus}."
                )
        results["buybacks_total"] = total
    else:
        bullets.append("Buybacks: none reported (SEC has no repurchase payments for these years).")
    dividends = sum(c.dividends_paid or 0.0 for c in years)
    bullets.append(
        f"Dividends: {num(dividends)} billion paid over the period."
        if dividends
        else "Dividends: none reported."
    )

    history = {b.id: b.results for b in analysis.blocks}
    growth = history.get("2.5", {}).get("shares_growth_decade_pct")
    to_cover = history.get("2.5", {}).get("shares_growth_to_cover_pct")
    if growth is not None and first and years:
        line = f"Dilution: {pct(growth)} more shares between {first.label} and {years[-1].label}"
        line += f", {pct(to_cover)} to the cover page." if to_cover is not None else "."
        bullets.append(line)
    if first and latest and first.cash is not None:
        bullets.append(
            f"Debt trend: net cash {num(d[first.label].net_cash)} ({first.label}) → "
            f"{num(d[latest.label].net_cash)} ({latest.label}); debt {num(first.debt)} → "
            f"{num(latest.debt)}."
        )
    sbc_bits = [
        f"{c.label}: {pct(d[c.label].sbc_pct_revenue)}"
        for c in (first, years[-1] if years else None, ttm)
        if c
    ]
    bullets.append("SBC burden, % of revenue: " + ", ".join(sbc_bits) + ".")
    acquisitions = sum(c.acquisitions or 0.0 for c in years if (c.acquisitions or 0) > 0)
    bullets.append(
        f"Acquisitions: {num(acquisitions)} billion paid for businesses."
        if acquisitions
        else "Acquisitions: none reported."
    )

    # Buffett's dollar test
    if first_close and first and latest and valuation.market_cap is not None:
        year, close, _ = first_close
        shares_then = first.shares
        equity_then, equity_now = first.equity, latest.equity
        if (
            shares_then
            and equity_then is not None
            and equity_now is not None
            and equity_now != equity_then
        ):
            cap_then = close * shares_then
            added_value = valuation.market_cap - cap_then
            added_capital = equity_now - equity_then
            ratio = added_value / added_capital
            substitution += [
                f"Market cap end-{year}: {num(close, 2)} × {num(shares_then)} = {num(cap_then, 2)}",
                f"Change: {num(valuation.market_cap, 1)} − {num(cap_then, 2)} = "
                f"{num(added_value, 1)}",
                f"Equity: {num(equity_now)} − {num(equity_then)} = {num(added_capital)}",
                f"Ratio: {num(added_value, 1)} / {num(added_capital)} = {num(ratio, 1)}",
            ]
            results["dollar_test_ratio"] = ratio
            results["dollar_test_passes"] = ratio >= 1
            bullets.append(
                f"Buffett's dollar test: {usd(ratio, 1)} of market value for every $1 of "
                "capital added — " + ("passes." if ratio >= 1 else "fails.")
            )
    else:
        substitution.append(
            "Buffett's dollar test not computed: it needs the price now and at the start "
            "(Yahoo) and the equity."
        )
    block = make_block(model, "9", substitution=substitution, results=results, bullets=bullets)
    if "dollar_test_ratio" in results:
        block.headline = (
            f"{usd(results['dollar_test_ratio'], 1)} of market value for every $1 of capital added"  # type: ignore[arg-type]
        )
    return Step("9", text.title, [block], transition=text.transition)
