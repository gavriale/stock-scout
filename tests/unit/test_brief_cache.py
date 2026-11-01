from datetime import date
from decimal import Decimal

from app.models.financial_fact import FinancialFact
from app.services.brief_cache import brief_cache_key
from app.services.config_loader import load_brief_config

CONFIG = load_brief_config()
PROMPT = "You write one section of a research brief."


def fact(metric: str, value: str, end: date = date(2025, 12, 31)) -> FinancialFact:
    return FinancialFact(
        metric=metric,
        xbrl_tag="us-gaap:X",
        period_start=None,
        period_end=end,
        value=Decimal(value),
        unit="USD",
    )


CASH = fact("cash", "120000000")
REVENUE = fact("revenue", "150000000")


def test_the_same_inputs_give_the_same_key() -> None:
    assert brief_cache_key(CONFIG, [CASH, REVENUE], PROMPT) == brief_cache_key(
        CONFIG, [CASH, REVENUE], PROMPT
    )


def test_the_order_the_figures_arrive_in_does_not_matter() -> None:
    assert brief_cache_key(CONFIG, [CASH, REVENUE], PROMPT) == brief_cache_key(
        CONFIG, [REVENUE, CASH], PROMPT
    )


def test_a_new_or_changed_figure_gives_a_new_key() -> None:
    # e.g. financials are ingested after a first brief was written without them
    base = brief_cache_key(CONFIG, [CASH], PROMPT)

    assert brief_cache_key(CONFIG, [CASH, REVENUE], PROMPT) != base
    assert brief_cache_key(CONFIG, [fact("cash", "120000001")], PROMPT) != base
    assert brief_cache_key(CONFIG, [fact("cash", "120000000", date(2024, 12, 31))], PROMPT) != base


def test_changing_the_prompt_gives_a_new_key() -> None:
    assert brief_cache_key(CONFIG, [CASH], PROMPT) != brief_cache_key(
        CONFIG, [CASH], PROMPT + " Be brief."
    )


def test_changing_the_brief_config_gives_a_new_key() -> None:
    edited = CONFIG.model_copy(deep=True)
    edited.sections[0].top_k += 1

    assert brief_cache_key(CONFIG, [CASH], PROMPT) != brief_cache_key(edited, [CASH], PROMPT)

    reworded = CONFIG.model_copy(update={"disclaimer": CONFIG.disclaimer + " (revised)"})
    assert brief_cache_key(CONFIG, [CASH], PROMPT) != brief_cache_key(reworded, [CASH], PROMPT)


def test_the_key_is_a_sha256_hex_digest() -> None:
    key = brief_cache_key(CONFIG, [], PROMPT)

    assert len(key) == 64
    int(key, 16)  # raises if it is not hex
