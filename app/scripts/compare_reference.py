"""Put a live valuation report next to the reference TSLA report (2026-11-29) and say why each
number differs.

    python -m app.scripts.compare_reference reports/TSLA-2026-12-03.json

The JSON is written by `build_valuation_report --ai`. Every difference gets one label:

- DATA: the inputs that come from a source differ (the share count, the cash-flow base, net cash and
  the price: SEC and Yahoo Finance here, Alpha Vantage in the reference).
- JUDGMENT: an assumption choice differs (growth, discount rate, multiple, the moat rating, the
  risks): the model chose differently from the reference.
- BUG: the same inputs give a different output. Two checks: (1) the app's own DCF on the
  reference's inputs must reproduce the reference's values; (2) a separate re-implementation of the
  reference script's model, on the live report's own inputs, must reproduce the live outputs.

When data and judgment both differ, the output is labelled DATA+JUDGMENT and the note splits the
effect: the value the live data gives under the reference's judgment, and what the judgment adds.
"""

import json
import sys
from pathlib import Path
from typing import Any

from app.services.valuation_dcf import DcfInputs, run_dcf

# The reference report (TSLA — Valuation Report.md), written out by hand.
REF: dict[str, Any] = {
    "price": 400.0,
    "A1": 6.702,
    "A2": 0.12,
    "A3": 0.075,
    "A4": 0.11,
    "A5": 16.0,
    "A6": 3.952757946,
    "A7": 35.029,
    "bear": {"a1": 2.507, "g1": 0.05, "g2": 0.04, "multiple": 12.0, "value": 17.70},
    "base": {"value": 49.81},
    "bull": {"a1": 7.706, "g1": 0.40, "g2": 0.215, "multiple": 25.0, "value": 315.06},
    "expected_value": 108.09,
    "margin_of_safety_pct": -703.08,
    "implied_growth_pct": 41.59,
    "moat": "narrow",
    "risks": [
        "Erosion of the car business",
        "Delay in autonomy",
        "CapEx without returns",
        "Dilution and governance",
        "Dependence on Musk",
    ],
}
TOLERANCE = 0.0051


def reference_dcf(
    a1: float, g1: float, g2: float, r: float, m: float, shares: float, nc: float
) -> float:
    """The reference script's `run`, written again here and independent of the app's code."""
    f, pv = a1, 0.0
    for t in range(1, 11):
        f *= 1 + (g1 if t <= 5 else g2)
        pv += f / (1 + r) ** t
    return (pv + f * m / (1 + r) ** 10 + nc) / shares


def _solve(fn: Any, lo: float, hi: float, target: float) -> float:
    mid = (lo + hi) / 2
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fn(mid) < target else (lo, mid)
    return mid


def _step(report: dict[str, Any], id: str) -> dict[str, Any]:
    return next(s for s in report["steps"] if s["id"] == id)


def compare(report: dict[str, Any]) -> list[tuple[str, str, str, str, str]]:
    """Rows of (item, reference, live, label, note)."""
    ledger = _step(report, "3")["blocks"][0]["results"]
    price = _price(report)
    seven = _step(report, "7")["blocks"][0]["results"]
    sc = seven["scenario_inputs"]
    out = _step(report, "6")["blocks"][0]["results"]
    mos = _step(report, "5")["blocks"][0]["results"]["margin_of_safety_pct"]
    moat = _step(report, "8")["blocks"][0]["results"]["rating"]
    rows: list[tuple[str, str, str, str, str]] = []

    data_differs = False
    judgment_differs = False

    def row(item: str, ref: float, live: float | None, kind: str, digits: int = 3) -> None:
        nonlocal data_differs, judgment_differs
        same = live is not None and abs(ref - live) <= max(abs(ref) * 0.0005, 10**-digits / 2)
        label = "same" if same else kind
        if not same:
            data_differs |= kind == "DATA"
            judgment_differs |= kind == "JUDGMENT"
        rows.append((item, f"{ref:g}", "n/a" if live is None else f"{live:.{digits}f}", label, ""))

    row("Price", REF["price"], price, "DATA", 2)
    row("A1 cash-flow base", REF["A1"], ledger["A1"], "DATA")
    row("A2 g1", REF["A2"], ledger["A2"], "JUDGMENT", 4)
    row("A3 g2", REF["A3"], ledger["A3"], "JUDGMENT", 4)
    row("A4 r", REF["A4"], ledger["A4"], "JUDGMENT", 4)
    row("A5 multiple", REF["A5"], ledger["A5"], "JUDGMENT", 1)
    row("A6 shares (billions)", REF["A6"], ledger["A6"], "DATA")
    row("A7 net cash", REF["A7"], ledger["A7"], "DATA")
    for name in ("bear", "bull"):
        row(f"{name} A1", REF[name]["a1"], sc[name]["a1"], "DATA")
        row(f"{name} g1", REF[name]["g1"], sc[name]["g1"], "JUDGMENT", 4)
        row(f"{name} g2", REF[name]["g2"], sc[name]["g2"], "JUDGMENT", 4)
        row(f"{name} multiple", REF[name]["multiple"], sc[name]["multiple"], "JUDGMENT", 1)
    rows.append(
        ("Moat rating", REF["moat"], moat, "same" if moat == REF["moat"] else "JUDGMENT", "")
    )

    live_values = {k: seven[f"value_{k}"] for k in ("bear", "base", "bull")}
    ref_values = {k: REF[k]["value"] for k in ("bear", "base", "bull")}
    # check 1: the app's DCF on the reference's own inputs gives the reference's values
    ref_inputs = {
        "base": (REF["A1"], REF["A2"], REF["A3"], REF["A5"]),
        "bear": (REF["bear"]["a1"], REF["bear"]["g1"], REF["bear"]["g2"], REF["bear"]["multiple"]),
        "bull": (REF["bull"]["a1"], REF["bull"]["g1"], REF["bull"]["g2"], REF["bull"]["multiple"]),
    }
    for name, (a1, g1, g2, m) in ref_inputs.items():
        mine = run_dcf(DcfInputs(a1, g1, g2, REF["A4"], m, REF["A6"], REF["A7"])).value_per_share
        if abs(mine - ref_values[name]) > TOLERANCE:
            rows.append(
                (f"BUG check 1 ({name})", f"{ref_values[name]:.2f}", f"{mine:.2f}", "BUG",
                 "the app's DCF on the reference's inputs does not give the reference's value")
            )  # fmt: skip
    # check 2 and the attribution of each value
    for name in ("bear", "base", "bull"):
        i = sc[name]
        indep = reference_dcf(
            i["a1"], i["g1"], i["g2"], i["r"], i["multiple"], i["shares"], i["net_cash"]
        )
        live = live_values[name]
        ref = ref_values[name]
        if abs(indep - live) > TOLERANCE:
            label, note = (
                "BUG",
                f"the live inputs give {indep:.2f} in the reference model, not {live:.2f}",
            )
        elif abs(live - ref) <= TOLERANCE:
            label, note = "same", ""
        else:
            label, note = _attribute(name, i, ref, live, sc, data_differs, judgment_differs)
        rows.append((f"{name} value per share", f"{ref:.2f}", f"{live:.2f}", label, note))

    live_ev, live_mos, live_g = seven["expected_value"], mos, out.get("implied_growth_pct")
    probs_same = True  # the placeholders are 25/50/25 in both
    ev_from_live = (
        0.25 * live_values["bear"] + 0.5 * live_values["base"] + 0.25 * live_values["bull"]
    )
    rows.append(
        _derived("expected value", REF["expected_value"], live_ev, ev_from_live, probs_same)
    )
    mos_from_live = (live_values["base"] - price) / live_values["base"] * 100 if price else None
    rows.append(
        _derived("margin of safety %", REF["margin_of_safety_pct"], live_mos, mos_from_live, True)
    )
    b = sc["base"]
    g_indep = _solve(
        lambda g: reference_dcf(b["a1"], g, g, b["r"], b["multiple"], b["shares"], b["net_cash"]),
        -0.5, 2.0, price,
    ) * 100  # fmt: skip
    rows.append(_derived("reverse-DCF g %", REF["implied_growth_pct"], live_g, g_indep, True))

    live_risks = [r[0] for r in _step(report, "7")["blocks"][0]["tables"][0]["rows"]]
    risk_label = "same" if live_risks == REF["risks"] else "JUDGMENT"
    rows.append(
        ("Risks", "; ".join(REF["risks"]), "; ".join(live_risks), risk_label, "a different reading")
    )
    return rows


def _price(report: dict[str, Any]) -> float:
    block = _step(report, "5")["blocks"][0]["results"]
    value = _step(report, "7")["blocks"][0]["results"]["value_base"]
    return float(block["price_to_value"]) * float(value)


def _attribute(
    name: str,
    i: dict[str, float],
    ref: float,
    live: float,
    sc: dict[str, Any],
    data: bool,
    judgment: bool,
) -> tuple[str, str]:
    if not data and not judgment:
        return "BUG", "all inputs equal the reference's, yet the value differs"
    if data and not judgment:
        return "DATA", "only source-data inputs differ"
    if judgment and not data:
        return "JUDGMENT", "only assumption choices differ"
    ref_judgment = {
        "base": (REF["A2"], REF["A3"], REF["A4"], REF["A5"]),
        "bear": (REF["bear"]["g1"], REF["bear"]["g2"], REF["A4"], REF["bear"]["multiple"]),
        "bull": (REF["bull"]["g1"], REF["bull"]["g2"], REF["A4"], REF["bull"]["multiple"]),
    }[name]
    data_only = reference_dcf(
        i["a1"],
        ref_judgment[0],
        ref_judgment[1],
        ref_judgment[2],
        ref_judgment[3],
        i["shares"],
        i["net_cash"],
    )
    note = (
        f"live data under the reference's judgment: {data_only:.2f} (data effect "
        f"{data_only - ref:+.2f}); the model's judgment adds {live - data_only:+.2f}"
    )
    if abs(live - data_only) <= TOLERANCE:
        return "DATA", note
    if abs(data_only - ref) <= TOLERANCE:
        return "JUDGMENT", note
    return "DATA+JUDGMENT", note


def _derived(
    item: str, ref: float, live: float | None, recomputed: float | None, _: bool
) -> tuple[str, str, str, str, str]:
    if live is None or recomputed is None:
        return item, f"{ref:g}", "n/a", "n/a", "not computable"
    if abs(live - recomputed) > 0.02:
        return (
            item,
            f"{ref:g}",
            f"{live:.2f}",
            "BUG",
            f"recomputed from the live values: {recomputed:.2f}",
        )
    same = abs(live - ref) <= max(abs(ref) * 0.0005, 0.01)
    return item, f"{ref:g}", f"{live:.2f}", "same" if same else "follows the inputs above", ""


def render(rows: list[tuple[str, str, str, str, str]]) -> str:
    lines = ["| Item | Reference | Live | Label | Note |", "| --- | --- | --- | --- | --- |"]
    lines += ["| " + " | ".join(c.replace("|", "/") for c in r) + " |" for r in rows]
    bugs = [r for r in rows if r[3] == "BUG"]
    lines.append("")
    lines.append(f"BUG rows: {len(bugs)}.")
    return "\n".join(lines)


def main() -> None:
    path = Path(sys.argv[1])
    report = json.loads(path.read_text(encoding="utf-8"))
    text = render(compare(report))
    print(text)
    path.with_name(path.stem + "-vs-reference.md").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
