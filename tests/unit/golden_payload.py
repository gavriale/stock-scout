"""An XBRL company-facts payload built from the TSLA golden inputs (tests/fixtures), so the whole
pipeline (extraction, history, ledger, DCF, document) can be run end to end offline and compared
with the TSLA report."""

import json
from pathlib import Path
from typing import Any

DATA: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "tsla_2026_11_29.json").read_text(encoding="utf-8")
)
B = 1_000_000_000

# metric key in the fixture -> (XBRL tag, kind)
FLOWS = {
    "revenue": "Revenues",
    "operating_income": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
    "ocf": "NetCashProvidedByUsedInOperatingActivities",
    "capex": "PaymentsToAcquirePropertyPlantAndEquipment",
    "sbc": "ShareBasedCompensation",
    "d_and_a": "DepreciationDepletionAndAmortization",
}


def _row(
    end: str, value: float, start: str | None, form: str, filed: str, accn: str, scale: int = B
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "end": end,
        "val": round(value * scale),
        "accn": accn,
        "form": form,
        "filed": filed,
    }
    if start:
        row["start"] = start
    return row


def golden_payload() -> dict[str, Any]:
    facts: dict[str, dict[str, Any]] = {"us-gaap": {}, "dei": {}}

    def add(taxonomy: str, tag: str, rows: list[dict[str, Any]], unit: str = "USD") -> None:
        facts[taxonomy].setdefault(tag, {"units": {}})["units"].setdefault(unit, []).extend(rows)

    quarter = {"form": "10-Q", "filed": "2026-10-25", "accn": "TSLA-26-Q3"}
    q = DATA["quarters"]
    for i, year in enumerate(DATA["years"]):
        annual = {"form": "10-K", "filed": f"{year + 1}-02-01", "accn": f"TSLA-{year}-FY"}
        span = {"start": f"{year}-01-01", "end": f"{year}-12-31"}
        for key, tag in FLOWS.items():
            add("us-gaap", tag, [_row(span["end"], DATA[key][i], span["start"], **annual)])
        for key, tag in (
            ("equity", "StockholdersEquity"),
            ("cash", "CashAndCashEquivalentsAtCarryingValue"),
            ("debt", "LongTermDebtNoncurrent"),
        ):
            add("us-gaap", tag, [_row(span["end"], DATA[key][i], None, **annual)])
        add(
            "us-gaap",
            "CommonStockSharesOutstanding",
            [_row(span["end"], DATA["shares"][i], None, scale=B, **annual)],
            "shares",
        )
        pretax = DATA["pretax_income"].get(str(year))
        if pretax is not None:
            tag = (
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
                "ExtraordinaryItemsNoncontrollingInterest"
            )
            add("us-gaap", tag, [_row(span["end"], pretax, span["start"], **annual)])

    # the 10-Q: nine months of 2026, the same nine months of 2025 (full year 2025 minus Q4-25), so
    # that last year + year to date - prior year to date = the four quarters of the golden fixture
    last = len(DATA["years"]) - 1
    for key, tag in FLOWS.items():
        ytd = sum(q[key][1:])
        prior_ytd = DATA[key][last] - q[key][0]
        add(
            "us-gaap",
            tag,
            [
                _row("2026-09-30", ytd, "2026-01-01", **quarter),
                _row("2025-09-30", prior_ytd, "2025-01-01", **quarter),
            ],
        )
    latest = DATA["latest_balance"]
    for key, tag in (
        ("equity", "StockholdersEquity"),
        ("cash", "CashAndCashEquivalentsAtCarryingValue"),
        ("assets_current", "AssetsCurrent"),
        ("liabilities_current", "LiabilitiesCurrent"),
        ("long_term_debt", "LongTermDebtNoncurrent"),
    ):
        add("us-gaap", tag, [_row("2026-09-30", latest[key], None, **quarter)])
    # current debt is what is left of the report's short + long-term total (10.418)
    current_debt = latest["debt"] - latest["long_term_debt"]
    add("us-gaap", "DebtCurrent", [_row("2026-09-30", current_debt, None, **quarter)])
    add(
        "us-gaap",
        "CommonStockSharesOutstanding",
        [_row("2026-09-30", DATA["balance_sheet_shares_latest"], None, **quarter)],
        "shares",
    )
    add(
        "dei",
        "EntityCommonStockSharesOutstanding",
        [_row("2026-10-15", DATA["cover_shares"], None, **quarter)],
        "shares",
    )
    return {"facts": facts}
