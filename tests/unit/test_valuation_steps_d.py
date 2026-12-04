"""Golden tests for Steps 7-11, against the TSLA report: inversion, moat, management, Graham and
the summary. The report's judgment calls (the bull case's 40% growth and multiple of 25, the narrow
moat) go in as overrides with reasons; the rules' own defaults are tested separately."""

import pytest
from tests.unit.golden_report import HISTORY, MOAT, MODEL, OVERRIDES, PRICE, golden_report
from tests.unit.test_history_calc import tsla_columns

from app.services.history_calc import analyse
from app.services.history_service import history_report
from app.services.report_builder import ReportInputs, build_report
from app.services.valuation_assumptions import AssumptionRejectedError, Override
from app.services.valuation_graham import evaluate
from app.services.valuation_inversion import build_scenarios, resolve_probabilities
from app.services.valuation_moat import assess_moat
from app.services.valuation_model import compute_valuation
from app.services.valuation_summary import effects, practice


@pytest.fixture(scope="module")
def golden():  # type: ignore[no-untyped-def]
    return golden_report()


def block(golden, step_id: str):  # type: ignore[no-untyped-def]
    return next(s for s in golden.report.steps if s.id == step_id).blocks[0]


# --- Step 7: inversion ------------------------------------------------------------------------


def test_scenarios_reproduce_the_reports_three_values(golden) -> None:  # type: ignore[no-untyped-def]
    r = block(golden, "7").results

    assert r["value_bear"] == pytest.approx(17.70, abs=0.02)
    assert r["value_base"] == pytest.approx(49.81, abs=0.02)
    assert r["value_bull"] == pytest.approx(315.06, abs=0.05)


def test_expected_value_buy_price_downside_upside_ratio(golden) -> None:  # type: ignore[no-untyped-def]
    r = block(golden, "7").results

    assert r["expected_value"] == pytest.approx(108.09, abs=0.05)
    assert r["max_buy_price"] == pytest.approx(75.67, abs=0.05)
    assert r["downside_pct"] == pytest.approx(95.57, abs=0.03)
    assert r["upside_pct"] == pytest.approx(-21.24, abs=0.03)
    assert r["ratio"] == pytest.approx(-0.222, abs=0.002)


def test_all_four_decision_rules_fail_for_tsla(golden) -> None:  # type: ignore[no-untyped-def]
    rules = block(golden, "7").tables[2]

    assert [row[2] for row in rules.rows] == ["Fail", "Fail", "Fail", "Fail"]
    assert "above even the bull value" in rules.rows[3][1]
    assert block(golden, "7").results["rules_passed"] == 0


def test_the_bull_case_needs_44_66_percent_growth_to_reach_the_price(golden) -> None:  # type: ignore[no-untyped-def]
    assert any("g1 of 44.6" in line for line in block(golden, "7").substitution)


def test_probabilities_are_marked_as_placeholders(golden) -> None:  # type: ignore[no-untyped-def]
    bullets = " ".join(block(golden, "7").bullets)

    assert "Probabilities: 25/50/25. These are placeholders" in bullets


def test_the_scenario_table_has_bold_values_and_the_terminal_shares(golden) -> None:  # type: ignore[no-untyped-def]
    table = block(golden, "7").tables[1]
    rows = {row[0]: row for row in table.rows}

    assert rows["**Value per share**"][1] == "**$17.70**"
    assert rows["Terminal value share"][1:] == ["47.1%", "59.0%", "79.8%"]
    assert rows["M"][1:] == ["12", "16", "25"]


def test_the_share_count_mismatch_gets_an_alternative_valuation(golden) -> None:  # type: ignore[no-untyped-def]
    assert any("balance-sheet share count" in b for b in block(golden, "7").bullets)


def test_risks_come_from_the_caller_not_from_the_code(golden) -> None:  # type: ignore[no-untyped-def]
    empty = block(golden, "7").tables[0]
    assert empty.rows == [["(none supplied)", "", "", ""]] and empty.note

    risks = [
        {
            "risk": "Erosion",
            "evidence": "Revenue flat",
            "assumption_hit": "A1, A2",
            "value_if_it_materializes": "A1 = 2.5",
        }
    ]
    context = golden.context
    history = history_report("TSLA", "Tesla", context, HISTORY, golden.price)
    report = build_report(
        "TSLA",
        "Tesla",
        context,
        history,
        golden.price,
        golden.valuation,
        golden.moat,
        HISTORY,
        MODEL,
        ReportInputs(risks=risks),
    )
    table = next(s for s in report.steps if s.id == "7").blocks[0].tables[0]
    assert table.rows == [["Erosion", "Revenue flat", "A1, A2", "A1 = 2.5"]]


def test_scenario_defaults_come_from_the_rules() -> None:
    analysis = analyse(tsla_columns(), HISTORY, [])
    valuation = compute_valuation(analysis, PRICE, None, OVERRIDES, "narrow", MODEL)

    scenarios = build_scenarios(analysis, valuation, {}, dict(MODEL.probabilities), MODEL)

    assert scenarios is not None
    bear, bull = scenarios["bear"].inputs, scenarios["bull"].inputs
    assert (bear.g1, bear.multiple) == (0.05, 12)  # FCF - SBC base, growth 5%, no-moat multiple
    assert bear.g2 == pytest.approx(0.04)  # halfway to 3%
    assert (bull.g1, bull.multiple) == (0.15, 19)  # the growth cap and the wide-moat multiple
    assert bull.a1 == pytest.approx(7.706, abs=5e-4)  # TTM owner earnings


def test_scenario_overrides_pass_the_same_gate_as_the_ledger() -> None:
    analysis = analyse(tsla_columns(), HISTORY, [])
    valuation = compute_valuation(analysis, PRICE, None, OVERRIDES, "narrow", MODEL)
    probabilities = dict(MODEL.probabilities)

    with pytest.raises(AssumptionRejectedError, match="written reason"):
        build_scenarios(analysis, valuation, {"bull": {"A2": Override(0.40)}}, probabilities, MODEL)
    with pytest.raises(AssumptionRejectedError, match="not 'A4'"):
        build_scenarios(
            analysis, valuation, {"bull": {"A4": Override(0.1, "x" * 40)}}, probabilities, MODEL
        )
    with pytest.raises(AssumptionRejectedError, match="bear and bull"):
        build_scenarios(analysis, valuation, {"base": {"A2": Override(0.1)}}, probabilities, MODEL)


def test_probabilities_must_sum_to_one() -> None:
    assert resolve_probabilities(None, MODEL) == ({"bear": 0.25, "base": 0.5, "bull": 0.25}, True)
    assert resolve_probabilities({"bear": 0.2, "base": 0.5, "bull": 0.3}, MODEL)[1] is False
    with pytest.raises(AssumptionRejectedError):
        resolve_probabilities({"bear": 0.5, "base": 0.5, "bull": 0.5}, MODEL)
    with pytest.raises(AssumptionRejectedError):
        resolve_probabilities({"bear": 1.0, "base": 0.0}, MODEL)


# --- Step 8: moat -----------------------------------------------------------------------------


def test_the_rule_proposes_no_moat_for_tsla_and_a_reasoned_override_makes_it_narrow(golden) -> None:  # type: ignore[no-untyped-def]
    r = block(golden, "8").results

    assert r["proposed_rating"] == "none"  # ROIC above 15% in only 3 of 10 years
    assert r["rating"] == "narrow" and r["years_above_bar"] == ["2021", "2022", "2023"]
    assert golden.moat.rating_source == "caller"


def test_a_rating_that_differs_from_the_rule_needs_a_reason() -> None:
    analysis = analyse(tsla_columns(), HISTORY, [])

    with pytest.raises(AssumptionRejectedError, match="written reason"):
        assess_moat(analysis, {"rating": "narrow"}, MODEL, HISTORY)
    with pytest.raises(AssumptionRejectedError, match="one of"):
        assess_moat(analysis, {"rating": "huge"}, MODEL, HISTORY)
    assert assess_moat(analysis, {}, MODEL, HISTORY).rating == "none"  # the rule alone
    assert assess_moat(analysis, {"rating": "none"}, MODEL, HISTORY).rating_source == "caller"


def test_moat_sources_and_second_opinion_come_from_the_caller() -> None:
    analysis = analyse(tsla_columns(), HISTORY, [])
    inputs = {
        **MOAT,
        "sources": [{"source": "Intangibles and brand", "applies": "Yes", "evidence": "FSD"}],
        "threats": ["Low-cost competitors"],
        "second_opinion": {"name": "Morningstar", "rating": "narrow"},
    }
    moat = assess_moat(analysis, inputs, MODEL, HISTORY)
    valuation = compute_valuation(analysis, PRICE, None, OVERRIDES, moat.rating, MODEL)

    from app.services.valuation_moat import step8

    b = step8(moat, valuation, MODEL, HISTORY).blocks[0]
    rows = {r[0]: r for r in b.tables[0].rows}
    assert rows["Intangibles and brand"][1:] == ["Yes", "FSD"]
    assert rows["Network effects"][1] == "Not assessed"
    assert any("Low-cost competitors" in x for x in b.bullets)
    assert any("Second opinion (Morningstar): narrow" in x for x in b.bullets)
    assert any("A5 = 16 is above the 14" in x for x in b.bullets)


# --- Step 9: management -----------------------------------------------------------------------


def test_buffetts_dollar_test_is_17_6(golden) -> None:  # type: ignore[no-untyped-def]
    b = block(golden, "9")

    assert b.results["dollar_test_ratio"] == pytest.approx(17.6, abs=0.05)
    assert b.results["dollar_test_passes"] is True
    assert "Ratio: 1,550.3 / 88.205 = 17.6" in b.substitution[-1] or "17.6" in b.substitution[-1]
    assert any(
        line.startswith("Market cap end-2015: 16.00 × 1.923 = 30.77") for line in b.substitution
    )


def test_management_facts_are_listed(golden) -> None:  # type: ignore[no-untyped-def]
    text = " ".join(block(golden, "9").bullets)

    assert "Buybacks: none reported" in text and "Dividends: none reported" in text
    assert "Dilution: 83.46%" in text and "105.55%" in text
    assert "SBC burden" in text and "Debt trend" in text


# --- Step 10: Graham --------------------------------------------------------------------------


def test_graham_scores_tsla_one_and_a_half_out_of_seven(golden) -> None:  # type: ignore[no-untyped-def]
    criteria, extras = evaluate(golden.context.analysis, golden.valuation, set(), MODEL)

    assert sum(c.score or 0 for c in criteria) == 1.5
    assert [c.result for c in criteria] == ["Pass", "Half", "Fail", "Fail", "Fail", "Fail", "Fail"]
    assert extras["eps_start"] == pytest.approx(-0.521, abs=5e-4)
    assert extras["eps_end"] == pytest.approx(2.471, abs=5e-4)
    assert extras["pe_average"] == pytest.approx(161.9, abs=0.1)
    assert extras["pe_times_pb"] == pytest.approx(2866.5, abs=1.0)
    assert block(golden, "10").results["score"] == 1.5
    assert "Current ratio 70.402 / 40.492 = 1.74" in criteria[1].actual


def test_graham_marks_missing_inputs_as_not_testable_not_as_zero_guesses(golden) -> None:  # type: ignore[no-untyped-def]
    criteria, _ = evaluate(golden.context.analysis, golden.valuation, None, MODEL)

    assert criteria[3].result == "Not testable"  # no dividend history
    no_price = compute_valuation(golden.context.analysis, None, None, OVERRIDES, "narrow", MODEL)
    criteria, _ = evaluate(golden.context.analysis, no_price, set(), MODEL)
    assert criteria[5].result == criteria[6].result == "Not testable"


def test_a_company_that_passes_everything_scores_seven() -> None:
    columns = tsla_columns()
    for c in columns:
        c.net_income, c.ocf, c.capex = 5.0, 20.0, 5.0
        c.assets_current, c.liabilities_current, c.debt_noncurrent = 50.0, 10.0, 5.0
    columns[-1].equity, columns[-1].shares = 100.0, 2.0
    for c, share in zip(columns[:-1], [2.0] * 11, strict=True):
        c.shares = share
    for k, c in enumerate(columns[:-1]):
        c.net_income = 1.0 + k * 0.5  # EPS grows well over 33%
    analysis = analyse(columns, HISTORY, [])
    valuation = compute_valuation(analysis, 4.0, None, {"A5": Override(14)}, "narrow", MODEL)

    criteria, _ = evaluate(analysis, valuation, set(range(2000, 2026)), MODEL)

    assert [c.result for c in criteria] == ["Pass"] * 7


# --- Step 11: summary -------------------------------------------------------------------------


def test_the_assumptions_that_move_the_result_match_the_report(golden) -> None:  # type: ignore[no-untyped-def]
    ranked = {e.assumption: e for e in effects(golden.valuation)}

    assert ranked["A2, g1"].size == pytest.approx(31.91, abs=0.06)
    assert ranked["A1, FCF_0"].size == pytest.approx(31.76, abs=0.06)
    assert ranked["A5, M"].size == pytest.approx(19.65, abs=0.06)
    assert ranked["A4, r"].size == pytest.approx(5.99, abs=0.06)
    assert [e.assumption for e in effects(golden.valuation)][:3] == ["A2, g1", "A1, FCF_0", "A5, M"]


def test_step_11_lists_the_top_three_and_compares_the_rest(golden) -> None:  # type: ignore[no-untyped-def]
    step = next(s for s in golden.report.steps if s.id == "11")
    table = step.blocks[0].tables[0]

    assert [row[0] for row in table.rows] == ["A2, g1", "A1, FCF_0", "A5, M"]
    assert any(b.startswith("For comparison, A4, r") for b in step.blocks[0].bullets)
    assert "$17.70 (bear) to $315.06 (bull)" in step.paragraph
    assert "0 of 4 decision rules pass" in step.paragraph


def test_practice_questions_have_reference_answers_that_are_not_rendered(golden) -> None:  # type: ignore[no-untyped-def]
    pairs = practice(golden.valuation, golden.context.analysis, HISTORY, MODEL)
    b = next(s for s in golden.report.steps if s.id == "11").blocks[0]

    assert len(pairs) == 3 and len(b.results["practice_answers"]) == 3
    assert "invert the PV_TV formula" in pairs[0][0]
    needed = 1384.2 * 1.11**10 / 16
    assert f"{needed:,.1f}".replace(",", "") in pairs[0][1].replace(",", "")
    rendered = " ".join(b.bullets)
    assert "Practice questions:" in rendered and pairs[0][1] not in rendered
    assert "rerun with your numbers" in rendered


# --- the document -----------------------------------------------------------------------------


def test_the_opening_and_glossary(golden) -> None:  # type: ignore[no-untyped-def]
    report = golden.report

    assert "in that scenario the value falls to $17.70" in report.opening.bottom_line
    assert report.opening.flow.startswith("data → history → assumptions → DCF")
    assert report.opening.disclosure is None  # TSLA is not in the disclosure list
    terms = [t for t, _ in report.glossary]
    assert {"FCF", "ROIC", "DCF", "Terminal value (TV)", "Margin of safety"} <= set(terms)


def test_the_anthropic_disclosure_appears_only_for_listed_tickers() -> None:
    from app.services.report_builder import disclosure

    assert disclosure("NVDA", "NVIDIA", MODEL) == (
        "I'm a model made by Anthropic. NVIDIA is a major partner or competitor of Anthropic. "
        "Take the judgment calls here with a grain of salt."
    )
    assert disclosure("nvda", "NVIDIA", MODEL) is not None
    assert disclosure("TSLA", "Tesla", MODEL) is None
