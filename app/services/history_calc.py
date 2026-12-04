"""The arithmetic of the valuation report's Step 2 (history): free cash flow, FCF minus SBC, owner
earnings, growth rates, return on capital, net cash and the rest of the summary table.

Pure functions over plain floats in BILLIONS (of dollars, or of shares). The numbers come from
app/services/history_facts.py as Decimal dollars; `build_columns` converts them once. A missing
input gives a missing output (None), never a guess. Why float and not Decimal: growth rates need
fractional powers, and a ratio shown to two decimals gains nothing from exact decimal arithmetic.

Each Step 2 block also carries its formula and the substitution with real numbers, as a string
("FCF = 14.747 − 8.527 = 6.220"), so every figure in the report can be checked by hand.
"""

import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.services.config_models import HistoryBlockText, ValuationHistoryConfig
from app.services.history_facts import HistoryFacts
from app.services.report_doc import Block

BILLION = Decimal(1_000_000_000)
TTM = "TTM"


@dataclass
class Column:
    """One column of the summary table: a fiscal year, or the trailing twelve months."""

    label: str  # "2015".."2025" or "TTM"
    revenue: float | None = None
    operating_income: float | None = None
    pretax_income: float | None = None
    net_income: float | None = None
    ocf: float | None = None
    capex: float | None = None
    sbc: float | None = None
    d_and_a: float | None = None
    dividends_paid: float | None = None
    interest_income: float | None = None
    buybacks: float | None = None
    acquisitions: float | None = None
    buyback_shares: float | None = None
    assets_current: float | None = None
    liabilities_current: float | None = None
    shares_diluted: float | None = None  # weighted average: a second, labelled share row
    equity: float | None = None
    cash: float | None = None  # cash and equivalents plus short-term investments
    # The debt used: the company's own total when it reports one, else current plus long-term.
    debt: float | None = None
    debt_noncurrent: float | None = None  # the long-term part alone (Graham's test)
    debt_reported: float | None = None  # the company's own total debt, when it reports one
    debt_from_parts: float | None = None  # current plus long-term debt (cross-check)
    shares: float | None = None  # the count used per share: balance sheet; cover page for TTM
    shares_balance_sheet: float | None = None


@dataclass
class Derived:
    fcf: float | None = None
    fcf_minus_sbc: float | None = None
    owner_earnings: float | None = None  # OCF - D&A - SBC
    fcf_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    roic_pct: float | None = None
    net_cash: float | None = None
    capex_to_da: float | None = None
    sbc_pct_revenue: float | None = None


@dataclass
class Growth:
    label: str
    start_label: str
    end_label: str
    years: int
    value_pct: float | None  # None when it cannot be computed
    reason: str | None = None


@dataclass
class HistoryAnalysis:
    columns: list[Column]
    derived: dict[str, Derived]  # by column label
    growth: list[Growth]
    blocks: list[Block]
    notes: list[str] = field(default_factory=list)


# --- from facts to columns --------------------------------------------------------------


def build_columns(facts: HistoryFacts) -> tuple[list[Column], list[str]]:
    """The summary table's columns (oldest year first, then TTM) and notes on optional parts
    that no year reported (so a sum left them out)."""
    columns: list[Column] = []
    for year in sorted(facts.fiscal_year_ends):

        def in_year(name: str, year: int = year) -> float | None:
            return _bn(facts.annual.get(name, {}).get(year))

        columns.append(_column(str(year), in_year))
    if facts.quarter_end is not None and facts.ttm:
        flows = {k: float(v / BILLION) for k, v in facts.ttm.items()}

        def at_quarter_end(name: str) -> float | None:
            return _bn(facts.quarter_instants.get(name))

        def trailing(name: str) -> float | None:
            # a flow is the trailing twelve months, a balance-sheet figure is the quarter end
            return flows[name] if name in flows else at_quarter_end(name)

        column = _column(TTM, trailing)
        cover = facts.cover_shares
        column.shares_balance_sheet = at_quarter_end("shares_balance_sheet")
        column.shares = float(cover.value / BILLION) if cover else column.shares_balance_sheet
        columns.append(column)
    return columns, _optional_notes(facts)


def _bn(point: Any) -> float | None:
    return None if point is None else float(point.value / BILLION)


def _column(label: str, get: Callable[[str], float | None]) -> Column:
    cash, sti = get("cash"), get("short_term_investments")
    current, noncurrent = get("debt_current"), get("debt_noncurrent")
    debt_parts = [d for d in (current, noncurrent) if d is not None]
    reported = get("debt_total_reported")
    from_parts = sum(debt_parts) if debt_parts else None
    return Column(
        label=label,
        revenue=get("revenue"),
        operating_income=get("operating_income"),
        pretax_income=get("pretax_income"),
        net_income=get("net_income"),
        ocf=get("operating_cash_flow"),
        capex=get("capex"),
        sbc=get("sbc"),
        d_and_a=get("d_and_a"),
        dividends_paid=get("dividends_paid"),
        interest_income=get("interest_income"),
        buybacks=get("buybacks"),
        acquisitions=get("acquisitions"),
        buyback_shares=get("buyback_shares"),
        assets_current=get("assets_current"),
        liabilities_current=get("liabilities_current"),
        shares_diluted=get("shares_diluted"),
        equity=get("equity"),
        cash=None if cash is None else cash + (sti or 0.0),
        # A reported total wins: adding current and long-term debt can count a part twice (one tag
        # may already include the other). Only when there is no total are the parts added.
        debt=reported if reported is not None else from_parts,
        debt_noncurrent=noncurrent,
        debt_reported=reported,
        debt_from_parts=from_parts,
        shares=get("shares_balance_sheet"),
        shares_balance_sheet=get("shares_balance_sheet"),
    )


_OPTIONAL_PARTS = {
    "short_term_investments": "cash counts cash and equivalents only",
    "debt_current": "debt counts the long-term portion only",
    "debt_noncurrent": "debt counts the current portion only",
    "dividends_paid": "no dividend payment is reported",
    "buybacks": "no buyback payment is reported",
}


def _optional_notes(facts: HistoryFacts) -> list[str]:
    notes = []
    for name, effect in _OPTIONAL_PARTS.items():
        reported_anywhere = bool(facts.annual.get(name)) or name in facts.quarter_instants
        if not reported_anywhere:
            notes.append(f"{name}: no value in any period, so {effect}.")
    return notes


# --- the arithmetic ------------------------------------------------------------------


def _sub(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _div(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None or b == 0 else a / b


def _pct(a: float | None, b: float | None) -> float | None:
    ratio = _div(a, b)
    return None if ratio is None else ratio * 100


def cagr(start: float | None, end: float | None, years: int) -> float | None:
    """Compound annual growth rate as a fraction. Needs a positive start and end: growth from or
    to a negative number has no meaning, so it is reported as not computable, not as a number."""
    if start is None or end is None or years <= 0 or start <= 0 or end <= 0:
        return None
    return float((end / start) ** (1 / years) - 1)


def derive(column: Column, tax_rate: float, with_roic: bool = True) -> Derived:
    fcf = _sub(column.ocf, column.capex)
    owner_earnings = _sub(_sub(column.ocf, column.d_and_a), column.sbc)
    invested = (
        None
        if column.equity is None or column.debt is None or column.cash is None
        else column.equity + column.debt - column.cash
    )
    after_tax_operating = (
        None if column.operating_income is None else column.operating_income * (1 - tax_rate)
    )
    return Derived(
        fcf=fcf,
        fcf_minus_sbc=_sub(fcf, column.sbc),
        owner_earnings=owner_earnings,
        fcf_margin_pct=_pct(fcf, column.revenue),
        operating_margin_pct=_pct(column.operating_income, column.revenue),
        # Invested capital of zero or less makes the ratio meaningless, so it is left out.
        roic_pct=(
            _pct(after_tax_operating, invested) if with_roic and (invested or 0) > 0 else None
        ),
        net_cash=_sub(column.cash, column.debt),
        capex_to_da=_div(column.capex, column.d_and_a),
        sbc_pct_revenue=_pct(column.sbc, column.revenue),
    )


def split_suspected_year(columns: list[Column], ratio: float) -> str | None:
    """The first fiscal year whose share count is `ratio` times (or 1/ratio of) the year before.

    XBRL reports each count as it was at the time, not adjusted for later stock splits, so a
    jump this size is almost surely a split, not dilution. Returns that year's label, else None.
    """
    years = [c for c in columns if c.label != TTM and c.shares]
    for previous, current in zip(years, years[1:], strict=False):
        assert previous.shares and current.shares
        change = current.shares / previous.shares
        if change >= ratio or change <= 1 / ratio:
            return current.label
    return None


# --- the blocks of Step 2 ------------------------------------------------------------


def analyse(
    columns: list[Column], config: ValuationHistoryConfig, notes: list[str]
) -> HistoryAnalysis:
    derived = {
        c.label: derive(
            c, config.tax_rate, with_roic=c.label != TTM
        )  # the reference leaves it blank
        for c in columns
    }
    years = [c for c in columns if c.label != TTM]
    ttm = next((c for c in columns if c.label == TTM), None)
    growth = _growth(years, derived, config)
    blocks = [
        _block_fcf(years, ttm, derived, config.blocks["2.1"]),
        _block_fcf_sbc(years, ttm, derived, config.blocks["2.2"]),
        _block_growth(growth, config.blocks["2.3"]),
        _block_roic(years, derived, config),
        _block_dilution(columns, years, ttm, derived, config),
    ]
    _set_headlines(blocks, years, ttm, derived, growth)
    return HistoryAnalysis(columns, derived, growth, blocks, notes)


def _n(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.3f}".replace("-", "−")


def _p(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}%".replace("-", "−")


def _growth(
    years: list[Column], derived: dict[str, Derived], config: ValuationHistoryConfig
) -> list[Growth]:
    if not years:
        return []
    last = years[-1]
    by_label = {c.label: c for c in years}
    out: list[Growth] = []

    def window(series: dict[str, float | None], n: int, label: str) -> None:
        start_label = str(int(last.label) - n)
        start, end = series.get(start_label), series.get(last.label)
        value = cagr(start, end, n)
        reason = None
        if start_label not in series:
            reason = f"no figure for {start_label}"
        elif value is None:
            reason = "a value is missing or not positive"
        out.append(
            Growth(
                label, start_label, last.label, n, None if value is None else value * 100, reason
            )
        )

    revenue = {c.label: c.revenue for c in years}
    fcf = {label: d.fcf for label, d in derived.items() if label in by_label}
    for n in config.cagr_years:
        window(revenue, n, f"Revenue, {n} years")
    for n in config.cagr_years:
        window(fcf, n, f"FCF, {n} years")
    peak = _peak_year(fcf)
    if peak is not None and peak != last.label:
        window(fcf, int(last.label) - int(peak), f"FCF, from the peak ({peak} → {last.label})")
    return out


def _peak_year(series: dict[str, float | None]) -> str | None:
    known = {k: v for k, v in series.items() if v is not None}
    return max(known, key=lambda k: known[k]) if known else None


def _text(
    block: HistoryBlockText, id: str, substitution: list[str], results: dict[str, Any]
) -> Block:
    return Block(
        id,
        block.title,
        block.what_we_do,
        block.why,
        block.formula,
        substitution,
        results,
        transition=block.transition,
    )


def _block_fcf(
    years: list[Column], ttm: Column | None, derived: dict[str, Derived], text: HistoryBlockText
) -> Block:
    substitution: list[str] = []
    results: dict[str, Any] = {}
    if years:
        last = years[-1]
        d = derived[last.label]
        substitution.append(f"FCF {last.label} = {_n(last.ocf)} − {_n(last.capex)} = {_n(d.fcf)}")
        results[f"fcf_{last.label}"] = d.fcf
    if ttm is not None:
        d = derived[TTM]
        substitution.append(f"FCF TTM = {_n(ttm.ocf)} − {_n(ttm.capex)} = {_n(d.fcf)}")
        substitution.append(
            f"TTM FCF margin = {_n(d.fcf)} / {_n(ttm.revenue)} = {_p(d.fcf_margin_pct, 1)}"
        )
        results["fcf_ttm"] = d.fcf
        results["fcf_margin_ttm_pct"] = d.fcf_margin_pct
    margins = {c.label: derived[c.label].fcf_margin_pct for c in years}
    known = {k: v for k, v in margins.items() if v is not None}
    if len(known) >= 2:
        low, high = min(known, key=lambda k: known[k]), max(known, key=lambda k: known[k])
        spread = statistics.pstdev(known.values())
        results["fcf_margin_min_pct"] = known[low]
        results["fcf_margin_min_year"] = low
        results["fcf_margin_max_pct"] = known[high]
        results["fcf_margin_max_year"] = high
        results["fcf_margin_stdev_pct"] = spread
        substitution.append(
            f"FCF margin stability {min(known)}–{max(known)}: lowest {_p(known[low], 1)} ({low}), "
            f"highest {_p(known[high], 1)} ({high}), standard deviation {_p(spread, 1)}"
        )
    return _text(text, "2.1", substitution, results)


def _block_fcf_sbc(
    years: list[Column], ttm: Column | None, derived: dict[str, Derived], text: HistoryBlockText
) -> Block:
    substitution: list[str] = []
    results: dict[str, Any] = {}
    if ttm is not None:
        d = derived[TTM]
        substitution.append(f"FCF − SBC TTM = {_n(d.fcf)} − {_n(ttm.sbc)} = {_n(d.fcf_minus_sbc)}")
        results["fcf_minus_sbc_ttm"] = d.fcf_minus_sbc
    for c in years[-3:]:
        results[f"fcf_minus_sbc_{c.label}"] = derived[c.label].fcf_minus_sbc
    if years[-3:]:
        listed = ", ".join(_n(derived[c.label].fcf_minus_sbc) for c in years[-3:])
        substitution.append(f"Last {len(years[-3:])} fiscal years: {listed}")
    return _text(text, "2.2", substitution, results)


def _block_growth(growth: list[Growth], text: HistoryBlockText) -> Block:
    substitution: list[str] = []
    results: dict[str, Any] = {}
    for g in growth:
        if g.value_pct is None:
            substitution.append(f"{g.label}: not computable ({g.reason})")
        else:
            substitution.append(f"{g.label} ({g.start_label} → {g.end_label}) = {_p(g.value_pct)}")
        results[g.label] = g.value_pct
    return _text(text, "2.3", substitution, results)


def _block_roic(
    years: list[Column], derived: dict[str, Derived], config: ValuationHistoryConfig
) -> Block:
    text = config.blocks["2.4"]
    substitution: list[str] = []
    results: dict[str, Any] = {}
    if years:
        last = years[-1]
        d = derived[last.label]
        if None not in (last.operating_income, last.equity, last.debt, last.cash):
            assert last.operating_income is not None
            assert last.equity is not None and last.debt is not None and last.cash is not None
            after_tax = last.operating_income * (1 - config.tax_rate)
            invested = last.equity + last.debt - last.cash
            substitution.append(
                f"ROIC {last.label} ≈ {_n(last.operating_income)} × {1 - config.tax_rate:.2f} / "
                f"({_n(last.equity)} + {_n(last.debt)} − {_n(last.cash)}) = "
                f"{_n(after_tax)} / {_n(invested)} = {_p(d.roic_pct)}"
            )
        results[f"roic_pct_{last.label}"] = d.roic_pct
    roic = {c.label: derived[c.label].roic_pct for c in years}
    peak = _peak_year(roic)
    if peak is not None:
        results["roic_peak_year"] = peak
        results["roic_peak_pct"] = roic[peak]
    above = [label for label, v in roic.items() if v is not None and v > config.roic_bar_pct]
    results["years_above_bar"] = above
    results["bar_pct"] = config.roic_bar_pct
    substitution.append(
        f"Years above {config.roic_bar_pct:g}%: {len(above)} of "
        f"{sum(1 for v in roic.values() if v is not None)}"
        + (f" ({', '.join(above)})" if above else "")
    )
    return _text(text, "2.4", substitution, results)


def _block_dilution(
    columns: list[Column],
    years: list[Column],
    ttm: Column | None,
    derived: dict[str, Derived],
    config: ValuationHistoryConfig,
) -> Block:
    text = config.blocks["2.5"]
    substitution: list[str] = []
    results: dict[str, Any] = {}

    fcf = [(c.label, derived[c.label].fcf) for c in years]
    fell = [
        cur_label
        for (_, prev), (cur_label, cur) in zip(fcf, fcf[1:], strict=False)
        if prev is not None and cur is not None and cur < prev
    ]
    results["years_fcf_fell"] = fell
    results["year_pairs_compared"] = max(len(fcf) - 1, 0)
    substitution.append(
        f"Years FCF fell: {len(fell)} of {max(len(fcf) - 1, 0)} ({', '.join(fell)})"
    )

    split = split_suspected_year(columns, config.thresholds.split_suspect_ratio)
    first, last = (years[0], years[-1]) if years else (None, None)
    if split is not None:
        results["shares_growth_decade_pct"] = None
        results["shares_growth_to_cover_pct"] = None
        substitution.append(
            f"Share growth not computed: the count jumps in {split}, which looks like a stock "
            "split, and XBRL counts are not adjusted for splits."
        )
    elif first and last and first.shares and last.shares:
        growth = (last.shares / first.shares - 1) * 100
        results["shares_growth_decade_pct"] = growth
        substitution.append(
            f"Shares: {_n(last.shares)} / {_n(first.shares)} − 1 = {_p(growth)} "
            f"({first.label} → {last.label})"
        )
        if ttm is not None and ttm.shares:
            to_cover = (ttm.shares / first.shares - 1) * 100
            results["shares_growth_to_cover_pct"] = to_cover
            substitution.append(
                f"Shares to the cover page: {_n(ttm.shares)} / {_n(first.shares)} − 1 "
                f"= {_p(to_cover)}"
            )

    if years:
        results[f"sbc_pct_revenue_{years[-1].label}"] = derived[years[-1].label].sbc_pct_revenue
    if ttm is not None:
        results["sbc_pct_revenue_ttm"] = derived[TTM].sbc_pct_revenue
    latest = ttm or (years[-1] if years else None)
    if latest is not None:
        net_cash = derived[latest.label].net_cash
        results["net_cash_latest"] = net_cash
        substitution.append(
            f"Net cash ({latest.label}) = {_n(latest.cash)} − {_n(latest.debt)} = {_n(net_cash)}"
        )
    net_cash_by_year = {c.label: derived[c.label].net_cash for c in years}
    known = {k: v for k, v in net_cash_by_year.items() if v is not None}
    if known:
        worst = min(known, key=lambda k: known[k])
        results["net_cash_worst_year"] = worst
        results["net_cash_worst"] = known[worst]
    return _text(text, "2.5", substitution, results)


def _set_headlines(
    blocks: list[Block],
    years: list[Column],
    ttm: Column | None,
    derived: dict[str, Derived],
    growth: list[Growth],
) -> None:
    """The one-line bold result of each Step 2 block."""
    by_id = {b.id: b for b in blocks}
    last = years[-1] if years else None
    if last is not None:
        parts = [f"FCF {last.label} = {_n(derived[last.label].fcf)}"]
        if ttm is not None:
            parts.append(f"TTM = {_n(derived[TTM].fcf)}")
        by_id["2.1"].headline = ", ".join(parts)
    if ttm is not None:
        by_id["2.2"].headline = f"FCF − SBC TTM = {_n(derived[TTM].fcf_minus_sbc)}"
    shown = [f"{g.label}: {_p(g.value_pct)}" for g in growth if g.value_pct is not None]
    by_id["2.3"].headline = "; ".join(shown) or "No growth rate could be computed"
    roic = by_id["2.4"].results
    if last is not None and roic.get(f"roic_pct_{last.label}") is not None:
        by_id["2.4"].headline = f"ROIC {last.label} = {_p(roic[f'roic_pct_{last.label}'])}" + (
            f", down from a peak of {_p(roic['roic_peak_pct'])} in {roic['roic_peak_year']}"
            if roic.get("roic_peak_pct") is not None
            else ""
        )
    r5 = by_id["2.5"].results
    by_id["2.5"].headline = (
        f"FCF fell in {len(r5['years_fcf_fell'])} of {r5['year_pairs_compared']} years"
        + (
            f"; net cash {_n(r5['net_cash_latest'])}"
            if r5.get("net_cash_latest") is not None
            else ""
        )
    )
