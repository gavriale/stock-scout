"""The report opening: the bottom line (verdict first), Step 0 (the quick screen), the disclosure,
and the phrases the language-model step may replace."""

import pytest
from tests.unit.golden_report import golden_report
from tests.unit.test_valuation_margin import loss_maker

from app.services.config_loader import load_valuation_history_config, load_valuation_model_config
from app.services.history_service import prepare_history
from app.services.report_doc import Opening
from app.services.report_opening import (
    QuickScreen,
    ceiling_value,
    compose_bottom_line,
    disclosure_text,
    graham_phrase,
    munger_sentence,
    quick_screen,
    screen_line,
)
from app.services.report_writer import apply_fields
from app.services.valuation_model import compute_valuation

MODEL = load_valuation_model_config()
HISTORY = load_valuation_history_config()


# --- Step 0 -------------------------------------------------------------------------------------

# The NVDA golden check: A1_ceiling 147.00, ceiling 450.13, ratio 3.1. The NVDA fixture itself is
# not in the repository, so what is checked is the formula on its inputs: growth at the 25% cap,
# g2 = (25% + 3%) / 2 = 14%, r = 9%, M = 22 give an equity value of 10,827.48 billion, and 450.13
# per share is that value over 24.054 billion shares (no net cash); 3.1x is 450.13 over a price
# near 145. The fixture's own A1_ceiling, shares and net cash could not be checked.
NVDA_SHARES = 24.054


def test_the_ceiling_formula_reproduces_the_nvda_golden_value() -> None:
    value = ceiling_value(147.0, 0.25, 0.03, 0.09, 22, NVDA_SHARES, 0.0)

    assert value == pytest.approx(450.13, abs=0.01)
    assert value / 145.2 == pytest.approx(3.1, abs=0.05)


def test_the_screen_line_says_continue_with_its_assumptions_and_the_ratio() -> None:
    screen = QuickScreen(147.0, 0.25, 0.14, 0.09, 22, 450.13, 450.13 / 145.2, "Continue")

    line = screen_line(screen, None)

    assert line == (
        "**Step 0, quick screen: Continue.** Ceiling value under generous assumptions "
        "(A1 = 147.00, growth 25%, M = 22): $450.13, 3.1× the price."
    )


def test_a_ceiling_below_the_price_is_stop_and_the_line_says_the_screen_failed() -> None:
    screen = QuickScreen(2.0, 0.05, 0.04, 0.09, 22, 8.0, 0.5, "Stop")

    line = screen_line(screen, None)

    assert line.startswith("**Step 0, quick screen: Stop.**") and "The screen failed" in line


def test_the_screen_on_the_tesla_golden_report_uses_the_best_cash_flow_base_and_capped_growth() -> (
    None
):
    golden = golden_report()

    screen, why = quick_screen(golden.context.analysis, golden.valuation, MODEL)

    assert why is None and screen is not None
    alternatives = dict(
        __import__("app.services.valuation_model", fromlist=["x"]).a1_alternatives(
            golden.context.analysis, MODEL.defaults.a1_years
        )
    )
    expected_a1 = max(alternatives["average FCF − SBC"], alternatives["TTM owner earnings"])
    assert screen.a1 == pytest.approx(expected_a1)
    assert screen.g1 <= 0.25 and screen.g2 == pytest.approx((screen.g1 + 0.03) / 2)
    assert (screen.discount_rate, screen.multiple) == (0.09, 22)
    assert screen.verdict == ("Continue" if screen.ceiling > golden.valuation.price else "Stop")  # type: ignore[operator]
    assert golden.report.opening.screen and golden.report.opening.screen.startswith("**Step 0")


def _loss_maker_with_operating_income() -> dict:  # type: ignore[type-arg]
    from tests.unit.test_history_facts import row

    data = loss_maker()
    data["facts"]["us-gaap"]["OperatingIncomeLoss"] = {
        "units": {
            "USD": [row("2020-12-31", 0.01, "2020-01-01"), row("2025-12-31", 0.03, "2025-01-01")]
        }
    }
    return data


def test_a_company_with_no_cash_flow_fails_the_screen_but_the_report_still_runs() -> None:
    analysis = prepare_history(_loss_maker_with_operating_income(), HISTORY).analysis
    valuation = compute_valuation(analysis, 10.0, None, {}, None, MODEL)

    screen, why = quick_screen(analysis, valuation, MODEL)

    assert screen is not None and why is None
    assert screen.a1 < 0  # both cash-flow bases are negative
    assert screen.verdict == "Stop" and screen.ceiling < 10.0
    assert valuation.base is not None  # the valuation itself is still computed


def test_with_no_computable_growth_the_screen_is_not_computed_and_says_why() -> None:
    analysis = prepare_history(
        loss_maker(), HISTORY
    ).analysis  # a short history, no operating income
    valuation = compute_valuation(analysis, 10.0, None, {}, None, MODEL)

    screen, why = quick_screen(analysis, valuation, MODEL)

    assert screen is None and why is not None and "growth" in why


def test_without_the_data_the_screen_says_why_it_was_not_computed() -> None:
    assert screen_line(None, "The share count or the net cash is missing.") == (
        "**Step 0, quick screen: not computed.** The share count or the net cash is missing."
    )


# --- the bottom line ----------------------------------------------------------------------------

NUMBERS = {
    "price": 150.57,
    "price_date": "2026-12-03",
    "base": 106.41,
    "bear": 40.87,
    "mos": -0.415,
    "reverse_g": 15.38,
    "history_g": 20.0,
    "growth_word": "growth",
    "ledger_complete": True,
    "has_share_count": True,
}


def test_the_bottom_line_is_verdict_first_in_short_sentences() -> None:
    text = compose_bottom_line("NVIDIA", NUMBERS, MODEL, default_risk="a cut cash flow")

    assert text == (
        "Under my assumptions the value is about $106.41 per share, against a price of $150.57 "
        "(close, 2026-12-03): a margin of safety of −42%, below Graham's 25%–30% threshold: the "
        "price is above the value. Munger's test, buying at or below the value: not met, the "
        "price is 41% above the value. The price implies growth of only 15.4% a year. "
        "The main risk is a cut cash flow: in that scenario the value falls to $40.87. "
        "This is not investment advice."
    )
    assert "market cap" not in text and "fair value" not in text


def test_munger_test_passes_at_or_below_the_value_and_fails_above_it() -> None:
    below = munger_sentence(100.0, 127.23, MODEL)
    at = munger_sentence(100.0, 100.0, MODEL)
    above = munger_sentence(138.81, 127.23, MODEL)

    assert below.endswith("met, the price is 21% below the value.")
    assert at.endswith("met, the price is at the value.")
    assert above.endswith("not met, the price is 9% above the value.")
    assert "not met" not in below and "not met" not in at


def test_munger_tolerance_lets_a_price_slightly_above_the_value_count_as_fair() -> None:
    wide = MODEL.model_copy(
        update={"fair_value": MODEL.fair_value.model_copy(update={"tolerance": 0.10})}
    )

    assert "met, the price is 9% above the value, inside the 10% tolerance." in munger_sentence(
        138.81, 127.23, wide
    )
    assert "not met" in munger_sentence(150.0, 127.23, wide)


def test_only_is_used_when_the_implied_growth_is_below_the_history_and_not_otherwise() -> None:
    below = compose_bottom_line("X", {**NUMBERS, "history_g": 20.0}, MODEL)
    above = compose_bottom_line("X", {**NUMBERS, "history_g": 10.0}, MODEL)
    unknown = compose_bottom_line("X", {**NUMBERS, "history_g": None}, MODEL)

    assert "growth of only 15.4%" in below
    assert "growth of 15.4%" in above and "only" not in above.split("implies")[1].split(".")[0]
    assert "growth of 15.4%" in unknown


def test_the_graham_phrase_compares_the_margin_of_safety_with_the_threshold() -> None:
    assert graham_phrase(0.40, MODEL).startswith("above Graham's")
    assert graham_phrase(0.27, MODEL) == "right at Graham's threshold"
    assert graham_phrase(0.10, MODEL).startswith("below Graham's")
    assert graham_phrase(-0.4, MODEL).endswith("the price is above the value")
    assert "not positive" in graham_phrase(None, MODEL)


def test_the_models_phrases_replace_the_defaults() -> None:
    text = compose_bottom_line(
        "X", NUMBERS, MODEL, graham="far from Graham's threshold", main_risk="a margin squeeze"
    )

    assert "a margin of safety of −42%, far from Graham's threshold." in text
    assert "The main risk is a margin squeeze: in that scenario" in text


def test_an_incomplete_ledger_or_a_missing_price_is_said_plainly() -> None:
    no_ledger = compose_bottom_line("X", {**NUMBERS, "ledger_complete": False}, MODEL)
    no_shares = compose_bottom_line(
        "X", {**NUMBERS, "ledger_complete": False, "has_share_count": False}, MODEL
    )
    no_price = compose_bottom_line("X", {**NUMBERS, "price": None}, MODEL)

    assert (
        "no DCF value is computed (see Step 3)" in no_ledger and "No share count" not in no_ledger
    )
    assert no_shares.startswith("No share count is available, so there is no value per share.")
    assert no_price.startswith("No price is available for X")
    assert all(
        t.endswith("This is not investment advice.") for t in (no_ledger, no_shares, no_price)
    )


def test_a_price_the_caller_supplied_is_not_called_a_close() -> None:
    text = compose_bottom_line("X", {**NUMBERS, "price_date": None}, MODEL)

    assert "(the price was supplied by the caller)" in text and "close," not in text


def test_the_disclosure_appears_only_for_listed_tickers_and_takes_the_models_sentence() -> None:
    assert disclosure_text("TSLA", "Tesla", MODEL) is None
    assert disclosure_text("NVDA", "NVIDIA", MODEL) == (
        "I'm a model made by Anthropic. NVIDIA is a major partner or competitor of Anthropic. "
        "Take the judgment calls here with a grain of salt."
    )
    assert disclosure_text(
        "nvda", "NVIDIA", MODEL, "NVIDIA is a chip supplier to the industry."
    ) == (
        "I'm a model made by Anthropic. NVIDIA is a chip supplier to the industry. "
        "Take the judgment calls here with a grain of salt."
    )


# --- the model's phrases ------------------------------------------------------------------------


def _golden_opening() -> tuple[object, Opening]:
    report = golden_report().report
    return report, report.opening


def test_the_writers_phrases_are_put_into_the_opening_and_the_bottom_line_is_recomposed() -> None:
    report, op = _golden_opening()
    fields = {
        "opening.graham_phrase": "far below Graham's threshold",
        "opening.main_risk": "a price war",
        "opening.what_company_does": "It sells cars and batteries.",
        "opening.whats_special": "The market pays for autonomy that is not in the numbers.",
        "opening.unusual_event": "A recall was announced.",
    }

    apply_fields(report, fields, {}, MODEL)  # type: ignore[arg-type]

    assert "far below Graham's threshold." in op.bottom_line
    assert "The main risk is a price war: in that scenario" in op.bottom_line
    assert (
        op.about == "It sells cars and batteries." and op.unusual_event == "A recall was announced."
    )
    assert op.special == "The market pays for autonomy that is not in the numbers."


def test_a_phrase_with_a_number_the_data_lacks_is_not_used() -> None:
    report, op = _golden_opening()
    before = op.bottom_line
    fields = {"opening.graham_phrase": "about 17% off Graham's threshold"}

    apply_fields(report, fields, {"opening.graham_phrase": ["17"]}, MODEL)  # type: ignore[arg-type]

    assert op.bottom_line == before  # the plain default stays, nothing marked inside a sentence
