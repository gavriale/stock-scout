"""Steps 1 and 2 of the valuation report as document blocks, built from the history report."""

from app.services.config_models import ValuationHistoryConfig
from app.services.history_service import HistoryReport
from app.services.report_doc import Block, Step, Table, num, pct


def history_steps(report: HistoryReport, config: ValuationHistoryConfig) -> list[Step]:
    return [_step1(report, config), _step2(report, config)]


def _step1(report: HistoryReport, config: ValuationHistoryConfig) -> Step:
    text = config.blocks["1"]
    rows = []
    for row in report.data_table:
        item = row.item if row.value is None else f"{row.item}: {row.value}"
        rows.append(
            [
                item,
                row.source or f"missing — {row.note}" if row.missing else row.source or "",
                row.as_of.isoformat() if row.as_of else "",
            ]
        )
    bullets = [
        f"{a.title}: {a.detail} Handling: {a.handling}"
        + (f" {a.explanation}" if a.explanation else "")
        for a in report.anomalies
    ]
    if report.metrics_missing:
        bullets.append(
            "Not found at SEC for this company: " + ", ".join(report.metrics_missing) + "."
        )
    bullets += report.notes
    block = Block(
        id="1",
        title=text.title,
        what_we_do=text.what_we_do,
        why=text.why,
        formula=None,
        substitution=[],
        results={"fiscal_years": report.fiscal_years, "units": report.units},
        transition=text.transition,
        tables=[
            Table(
                ["Item", "Source", "As of"],
                rows,
                note=f"All amounts in {report.units}. TTM = the last four quarters.",
            )
        ],
        bullets=bullets,
    )
    return Step("1", text.title, [block], transition=text.transition)


def _step2(report: HistoryReport, config: ValuationHistoryConfig) -> Step:
    text = config.blocks["2"]
    labels = [c.label for c in report.columns]

    def row(name: str, key: str, source: str, digits: int = 2, percent: bool = False) -> list[str]:
        cells = []
        for c in report.columns:
            v = (c.inputs if source == "inputs" else c.derived).get(key)
            cells.append("" if v is None else (pct(v, 1)[:-1] if percent else num(v, digits)))
        return [name, *cells]

    summary = Table(
        ["", *labels],
        [
            row("Revenue", "revenue", "inputs"),
            row("Operating margin %", "operating_margin_pct", "derived", percent=True),
            row("OCF", "ocf", "inputs"),
            row("CapEx", "capex", "inputs"),
            row("FCF", "fcf", "derived"),
            row("FCF − SBC", "fcf_minus_sbc", "derived"),
            row("Owner Earnings", "owner_earnings", "derived"),
            row("FCF margin %", "fcf_margin_pct", "derived", percent=True),
            row("ROIC %", "roic_pct", "derived", percent=True),
            row("Net cash", "net_cash", "derived"),
            row("Shares (billions)", "shares", "inputs", 3),
            row("Diluted shares, weighted average (billions)", "shares_diluted", "inputs", 3),
        ],
        title="Summary table",
        note="Owner Earnings = OCF − D&A − SBC (see A1). "
        "The diluted weighted-average row has no TTM value.",
    )
    return Step("2", text.title, report.blocks, tables=[summary], transition=text.transition)
