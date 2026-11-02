from datetime import date
from decimal import Decimal

from app.clients.market_data.base import CompanyFundamentals
from app.services.config_models import ScoringComponentConfig, ScoringConfig
from app.services.screening_service import score_company

# A fixed, test-local config -- deliberately not config/scoring.yaml, so
# tuning the real weights later can't silently change what these tests
# assert about the scoring *logic*.
_CONFIG = ScoringConfig(
    version="test",
    cutoff=50.0,
    components={
        "pe_ratio": ScoringComponentConfig(weight=0.20, good=15, poor=40),
        "revenue_growth_yoy": ScoringComponentConfig(weight=0.25, good=0.30, poor=0.0),
        "gross_margin": ScoringComponentConfig(weight=0.15, good=0.50, poor=0.10),
        "debt_to_equity": ScoringComponentConfig(weight=0.20, good=0.5, poor=2.0),
        "cash_runway_quarters": ScoringComponentConfig(weight=0.20, good=12, poor=2),
    },
)


def _fundamentals(**overrides: object) -> CompanyFundamentals:
    base: dict[str, object] = {
        "symbol": "TEST",
        "as_of_date": date(2026, 1, 1),
        "pe_ratio": None,
        "eps": None,
        "revenue_growth_yoy": None,
        "gross_margin": None,
        "debt_to_equity": None,
        "cash": None,
        "cash_burn_quarterly": None,
    }
    base.update(overrides)
    return CompanyFundamentals(**base)  # type: ignore[arg-type]


def test_unprofitable_but_fast_growing_company_can_still_pass() -> None:
    """Mirrors the brief's own example: no meaningful P/E, but strong
    revenue growth (plus no cash burn here) compensates enough to clear
    the cutoff -- the whole point of a weighted score over a pass/fail gate.
    """
    fundamentals = _fundamentals(
        revenue_growth_yoy=Decimal("0.60"),
        gross_margin=Decimal("0.25"),
        debt_to_equity=Decimal("0.10"),
    )

    outcome = score_company(fundamentals, _CONFIG)

    assert outcome.status == "active"
    assert any("not meaningful" in r for r in outcome.reasons)
    assert any("60%" in r for r in outcome.reasons)


def test_missing_everything_is_rejected_despite_assumed_cash_flow_positive() -> None:
    """Every field is None here. Four components score 0 (unknown isn't
    credited), but cash_burn_quarterly=None is specifically read as "no
    reported burn" -> cash-flow-positive -> 100/100 for that one component.
    Net score is that component's weight alone (0.20 -> 20.0): still well
    under the cutoff, but not literally zero -- worth asserting explicitly
    so this modeling choice doesn't regress silently.
    """
    outcome = score_company(_fundamentals(), _CONFIG)

    assert outcome.score == 20.0
    assert outcome.status == "rejected"


def test_profitable_low_debt_fast_growing_company_scores_at_the_top() -> None:
    fundamentals = _fundamentals(
        pe_ratio=Decimal("10"),  # better than "good" (15) -> clipped to 100
        revenue_growth_yoy=Decimal("0.30"),  # exactly "good"
        gross_margin=Decimal("0.50"),  # exactly "good"
        debt_to_equity=Decimal("0.5"),  # exactly "good"
    )

    outcome = score_company(fundamentals, _CONFIG)

    assert outcome.score == 100.0
    assert outcome.status == "active"


def test_cash_runway_computed_from_cash_and_burn() -> None:
    # 24 / 2 = 12 quarters, exactly this config's "good" cutoff.
    fundamentals = _fundamentals(cash=Decimal("24"), cash_burn_quarterly=Decimal("2"))

    outcome = score_company(fundamentals, _CONFIG)

    assert any("12.0 quarters" in r for r in outcome.reasons)


def test_cash_flow_positive_company_gets_full_runway_credit() -> None:
    fundamentals = _fundamentals(cash=Decimal("5"), cash_burn_quarterly=None)

    outcome = score_company(fundamentals, _CONFIG)

    assert any("cash flow positive" in r for r in outcome.reasons)


def test_cash_runway_unknown_when_burning_but_cash_not_reported() -> None:
    fundamentals = _fundamentals(cash=None, cash_burn_quarterly=Decimal("5"))

    outcome = score_company(fundamentals, _CONFIG)

    assert any("unknown" in r for r in outcome.reasons)


def test_negative_equity_scores_zero_on_debt_not_the_best_score() -> None:
    """Debt-to-equity -3.4 means liabilities exceed assets. Lower is better, so a naive scorer
    would give it full marks; it must score 0 and say why."""
    outcome = score_company(_fundamentals(debt_to_equity=Decimal("-3.4")), _CONFIG)

    debt_line = next(r for r in outcome.reasons if r.startswith("debt-to-equity"))
    assert "negative equity" in debt_line and "0/100" in debt_line
    healthy = score_company(_fundamentals(debt_to_equity=Decimal("0.1")), _CONFIG)
    assert healthy.score > outcome.score
