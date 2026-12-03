"""The whole pipeline on the TSLA golden payload: SEC facts to the report document."""

from datetime import date

import pytest
from tests.unit.golden_payload import golden_payload

from app.clients.market_data.prices import PriceData, Quote
from app.services.config_loader import load_valuation_history_config, load_valuation_model_config
from app.services.history_service import history_report, prepare_history
from app.services.report_builder import build_report
from app.services.valuation_assumptions import Override
from app.services.valuation_model import compute_valuation

HISTORY = load_valuation_history_config()
MODEL = load_valuation_model_config()
OVERRIDES = {
    "A2": Override(0.12, "The report cuts the 18.2% FCF CAGR to 12% (margins have eroded)."),
    "A4": Override(0.11, "Cyclical company, dependence on one person."),
    "A5": Override(16, "Narrow moat, with a premium for the energy and software businesses."),
}


@pytest.fixture(scope="module")
def report():  # type: ignore[no-untyped-def]
    price = PriceData(Quote(400.0, date(2026, 11, 27)), [], [], [], "fixture")
    context = prepare_history(golden_payload(), HISTORY)
    history = history_report("TSLA", "Tesla", context, HISTORY, price)
    valuation = compute_valuation(
        context.analysis, 400.0, price.quote.as_of, OVERRIDES, None, MODEL
    )
    return build_report("TSLA", "Tesla", context, history, price, valuation, HISTORY, MODEL)


def step(report, id: str):  # type: ignore[no-untyped-def]
    return next(s for s in report.steps if s.id == id)


def test_extraction_rebuilds_the_golden_inputs_from_xbrl_rows() -> None:
    context = prepare_history(golden_payload(), HISTORY)

    by_label = {c.label: c for c in context.columns}
    assert by_label["2025"].ocf == pytest.approx(14.747)
    assert by_label["TTM"].ocf == pytest.approx(18.710, abs=5e-4)  # last year + YTD - prior YTD
    assert by_label["TTM"].capex == pytest.approx(15.407, abs=5e-4)
    assert by_label["TTM"].shares == pytest.approx(3.952757946)  # the cover-page count


def test_the_report_has_every_built_step_in_order(report) -> None:  # type: ignore[no-untyped-def]
    assert [s.id for s in report.steps] == ["1", "2", "3", "4", "5", "6"]
    assert report.stages_built == ["1-2", "3-6"]
    assert "1,581.1 billion" in report.opening.bottom_line
    assert "$49.8" in report.opening.bottom_line


def test_step_4_shows_the_report_derivation(report) -> None:  # type: ignore[no-untyped-def]
    block = step(report, "4").blocks[0]

    assert block.substitution[0].startswith("At 11%: 100 / 1.11^10 = $35.22")
    assert "FCF_1 = 6.702 × 1.12 = 7.507, then PV_1 = 7.507 / 1.11 = 6.763" in block.substitution[1]
    assert any(
        "value per share = 196.88" in line and "$49.8" in line for line in block.substitution
    )
    projection = block.tables[0]
    assert projection.header[:3] == ["Year", "1", "2"]
    assert projection.rows[0][0] == "FCF" and projection.rows[0][1] == "7.507"
    grid = block.tables[1]
    assert "**49.81**" in {cell for row in grid.rows for cell in row}  # the base cell is marked
    assert block.results["terminal_value_share_pct"] == pytest.approx(59.0, abs=0.05)


def test_steps_3_5_6_numbers(report) -> None:  # type: ignore[no-untyped-def]
    ledger = step(report, "3").blocks[0].tables[0]
    assert [row[0] for row in ledger.rows] == ["A1", "A2", "A3", "A4", "A5", "A6", "A7"]
    assert (
        ledger.rows[0][2] == "6.702" and ledger.rows[1][2] == "12%" and ledger.rows[2][2] == "7.5%"
    )
    assert "override" in ledger.rows[1][4]

    mos = step(report, "5").blocks[0]
    assert mos.results["margin_of_safety_pct"] == pytest.approx(-703.1, abs=0.2)
    assert mos.results["meets_threshold"] is False

    reverse = step(report, "6").blocks[0]
    assert reverse.results["implied_growth_pct"] == pytest.approx(41.59, abs=0.01)
    assert any("A1 would need to be 64.0" in line for line in reverse.substitution)


def test_every_block_has_a_transition_and_leaves_interpretation_empty(report) -> None:  # type: ignore[no-untyped-def]
    for s in report.steps:
        for block in s.blocks:
            assert block.transition, block.id
            assert block.what_it_means is None and block.pitfall is None


def test_the_data_table_marks_the_price_and_the_cover_page_share_count(report) -> None:  # type: ignore[no-untyped-def]
    rows = {r[0].split(":")[0]: r for r in step(report, "1").blocks[0].tables[0].rows}

    assert any(k.startswith("Price $400.00") for k in rows)
    assert any(k.startswith("Shares outstanding (cover page)") for k in rows)
    assert any("2026-10-15" in r[2] for r in rows.values())
