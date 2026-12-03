from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from tests.unit.golden_payload import golden_payload

from app.clients.market_data.prices import FixturePriceProvider, price_data_from_frames
from app.core.exceptions import UpstreamProviderError
from app.services.config_loader import load_valuation_history_config
from app.services.history_facts import adjust_shares_for_splits, extract_history


def frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    recent = pd.DataFrame(
        {"Close": [10.0, 11.5]}, index=pd.to_datetime(["2026-12-02", "2026-12-03"])
    )
    monthly = pd.DataFrame(
        {"Close": [1.0, 2.0, None]},
        index=pd.to_datetime(["2015-12-01", "2016-01-01", "2016-02-01"]),
    )
    splits = pd.Series([5.0, 3.0], index=pd.to_datetime(["2020-08-31", "2022-08-25"]))
    dividends = pd.Series([0.25], index=pd.to_datetime(["2024-03-01"]))
    return recent, monthly, splits, dividends


def test_yahoo_tables_map_to_price_data() -> None:
    data = price_data_from_frames(*frames(), symbol="XYZ")

    assert data.quote.price == 11.5 and data.quote.as_of == date(2026, 12, 3)
    assert [(m.on, m.close) for m in data.monthly] == [
        (date(2015, 12, 1), 1.0),
        (date(2016, 1, 1), 2.0),
    ]
    assert [(s.on, s.ratio) for s in data.splits] == [
        (date(2020, 8, 31), 5.0),
        (date(2022, 8, 25), 3.0),
    ]
    assert data.dividends == [(date(2024, 3, 1), 0.25)]


def test_an_empty_price_table_is_an_upstream_error_not_a_zero_price() -> None:
    _, monthly, splits, dividends = frames()

    with pytest.raises(UpstreamProviderError):
        price_data_from_frames(pd.DataFrame({"Close": []}), monthly, splits, dividends, "XYZ")


@pytest.mark.anyio
async def test_the_fixture_provider_needs_no_network() -> None:
    data = await FixturePriceProvider().get_price_data("ANY")

    assert data.source == "fixture" and data.quote.price > 0


def test_share_counts_are_expressed_in_todays_shares_using_the_split_list() -> None:
    facts = extract_history(golden_payload(), load_valuation_history_config())
    before = {y: p.value for y, p in facts.annual["shares_balance_sheet"].items()}

    # a 5-for-1 split on 2020-08-31 and a 3-for-1 on 2022-08-25, like Tesla's
    changed = adjust_shares_for_splits(facts, [(date(2020, 8, 31), 5.0), (date(2022, 8, 25), 3.0)])

    after = {y: p.value for y, p in facts.annual["shares_balance_sheet"].items()}
    assert changed > 0
    assert after[2015] == before[2015] * Decimal(15)  # filed 2016: both splits came later
    assert after[2020] == before[2020] * Decimal(3)  # filed 2021: only the 2022 split came later
    assert after[2023] == before[2023]  # filed 2024: no split afterwards
    assert facts.cover_shares is not None and facts.cover_shares.value == Decimal(3952757946)
