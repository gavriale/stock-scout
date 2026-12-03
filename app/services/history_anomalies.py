"""Rule-based data anomalies for the valuation report's Step 1.

Each rule looks for something in the numbers that a reader would otherwise trip over, and reports
it with the values behind it and how the report handles it. The rules only DETECT and describe. An
explanation that needs judgment ("this one-off was a tax benefit, not operating profit", "this
dividend is noise") is attached later by the language-model step, never decided here.

Thresholds come from config/valuation_history.yaml. A rule whose inputs are missing does not fire.
"""

from dataclasses import dataclass, field
from typing import Any

from app.services.config_models import HistoryThresholds
from app.services.history_calc import TTM, Column, Derived, split_suspected_year


@dataclass
class Anomaly:
    id: str
    title: str
    detail: str
    handling: str
    values: dict[str, Any] = field(default_factory=dict)
    explanation: str | None = None  # the language-model step fills this in, with a citation


def _n(x: float) -> str:
    return f"{x:.3f}".replace("-", "−")


def detect_anomalies(
    columns: list[Column], derived: dict[str, Derived], thresholds: HistoryThresholds
) -> list[Anomaly]:
    found: list[Anomaly] = []
    found += _tax_benefit(columns, thresholds)
    found += _capex_surge(columns, derived, thresholds)
    found += _share_count_mismatch(columns, thresholds)
    found += _debt_mismatch(columns, thresholds)
    found += _shares_not_split_adjusted(columns, thresholds)
    return found


def _tax_benefit(columns: list[Column], t: HistoryThresholds) -> list[Anomaly]:
    """Net income above pre-tax income: profit that did not come from operations."""
    found = []
    for c in columns:
        if c.label == TTM or c.net_income is None or c.pretax_income is None:
            continue
        excess = c.net_income - c.pretax_income
        if excess > t.tax_benefit_excess_ratio * abs(c.pretax_income):
            found.append(
                Anomaly(
                    id="tax_benefit",
                    title=f"Tax benefit in {c.label}",
                    detail=(
                        f"Net income ({_n(c.net_income)}) exceeds pre-tax income "
                        f"({_n(c.pretax_income)}) by {_n(excess)}."
                    ),
                    handling=(
                        "The DCF rests on cash flow, not net income. Earnings-based tests "
                        f"(such as Graham's) are inflated for {c.label}."
                    ),
                    values={
                        "year": c.label,
                        "net_income": c.net_income,
                        "pretax_income": c.pretax_income,
                        "excess": excess,
                    },
                )
            )
    return found


def _capex_surge(
    columns: list[Column], derived: dict[str, Derived], t: HistoryThresholds
) -> list[Anomaly]:
    """CapEx well above depreciation in the latest period: the cash flow base is depressed by
    investment in growth, which the valuation has to decide how to treat."""
    latest = columns[-1] if columns else None
    if latest is None:
        return []
    ratio = derived[latest.label].capex_to_da
    if ratio is None or latest.capex is None or latest.d_and_a is None:
        return []
    if ratio < t.capex_to_da_surge:
        return []
    return [
        Anomaly(
            id="capex_surge",
            title="CapEx surge",
            detail=(
                f"{latest.label} CapEx is {_n(latest.capex)}, {ratio:.1f}x depreciation "
                f"({_n(latest.d_and_a)})."
            ),
            handling=(
                "Owner earnings (OCF − D&A − SBC) are shown next to plain FCF, since part of "
                "this CapEx is growth investment, not maintenance."
            ),
            values={
                "period": latest.label,
                "capex": latest.capex,
                "d_and_a": latest.d_and_a,
                "ratio": ratio,
            },
        )
    ]


def _share_count_mismatch(columns: list[Column], t: HistoryThresholds) -> list[Anomaly]:
    """The cover-page count and the balance-sheet count disagree. The cover page is newer and is
    the count used per share; the balance-sheet count is shown, never silently dropped."""
    ttm = next((c for c in columns if c.label == TTM), None)
    if ttm is None or not ttm.shares or not ttm.shares_balance_sheet:
        return []
    cover, balance = ttm.shares, ttm.shares_balance_sheet
    if cover == balance:
        return []
    gap = abs(cover - balance) / balance
    if gap <= t.share_count_mismatch_ratio:
        return []
    return [
        Anomaly(
            id="share_count_mismatch",
            title="Share count",
            detail=(
                f"The balance sheet shows {_n(balance)} billion shares and the cover page shows "
                f"{_n(cover)} billion. The gap is {_n(abs(cover - balance))} billion ({gap:.1%})."
            ),
            handling=(
                f"The cover-page count ({_n(cover)}) is used for value per share. It is the "
                "newer count and gives the lower value per share. The balance-sheet count is "
                "the alternative."
            ),
            values={"cover": cover, "balance_sheet": balance, "used": cover, "gap_ratio": gap},
        )
    ]


def _debt_mismatch(columns: list[Column], t: HistoryThresholds) -> list[Anomaly]:
    """The company's own total-debt figure disagrees with current + long-term debt."""
    latest = columns[-1] if columns else None
    if latest is None or latest.debt is None or latest.debt_reported is None or latest.debt == 0:
        return []
    gap = abs(latest.debt_reported - latest.debt) / latest.debt
    if gap <= t.debt_mismatch_ratio:
        return []
    return [
        Anomaly(
            id="debt_mismatch",
            title="Debt",
            detail=(
                f"The reported total debt is {_n(latest.debt_reported)}, but current plus "
                f"long-term debt is {_n(latest.debt)}."
            ),
            handling=(
                f"Current plus long-term debt ({_n(latest.debt)}) is used. The reported total "
                "may include leases or other obligations."
            ),
            values={
                "period": latest.label,
                "reported_total": latest.debt_reported,
                "used": latest.debt,
            },
        )
    ]


def _shares_not_split_adjusted(columns: list[Column], t: HistoryThresholds) -> list[Anomaly]:
    year = split_suspected_year(columns, t.split_suspect_ratio)
    if year is None:
        return []
    return [
        Anomaly(
            id="shares_not_split_adjusted",
            title="Share counts are not split-adjusted",
            detail=(
                f"The share count changes by a factor of {t.split_suspect_ratio:g} or more "
                f"into {year}, which looks like a stock split. SEC reports each count as it "
                "was at the time."
            ),
            handling="Share growth over the period is not computed.",
            values={"year": year},
        )
    ]
