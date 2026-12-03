from typing import Literal

from pydantic import BaseModel


class ScoringComponentConfig(BaseModel):
    weight: float
    good: float
    poor: float


class ScoringConfig(BaseModel):
    version: str
    cutoff: float
    components: dict[str, ScoringComponentConfig]


class ThemeConfig(BaseModel):
    slug: str
    name: str
    seed_csv: str
    keywords: list[str]


class MetricConfig(BaseModel):
    name: str  # our own key, e.g. "cash"
    label: str
    kind: Literal["instant", "duration"]  # balance-sheet point vs. total over a period
    unit: str
    tags: list[str]  # "taxonomy:Tag", tried in order


class BriefSectionConfig(BaseModel):
    id: str
    title: str
    instruction: str  # what an LLM is asked to write; unused in extractive mode
    query: str | None = None  # embedded and searched in the stored 10-K (vector search)
    # Keyword search instead of vector search: words or phrases ranked with BM25 over the Item's
    # chunks. Use it where the 10-K words the answer predictably ("revenue increased"). When
    # set, `query` is not used.
    keywords: list[str] = []
    section_item: str | None = None  # restrict the search to one Item, e.g. "1A"
    top_k: int = 3
    facts: list[str] = []  # metric names (config/financial_metrics.yaml) to include
    yoy: bool = False  # add a current-vs-prior line for every metric that has both years


class BriefConfig(BaseModel):
    version: str
    disclaimer: str
    sections: list[BriefSectionConfig]


class HistoryMetricConfig(MetricConfig):
    # A company may legitimately not report it (no short-term investments, no current debt):
    # sums skip it and say so; it is not listed as a data gap.
    optional: bool = False
    # An average over the period (weighted-average shares), not a total: no TTM arithmetic.
    average: bool = False


class HistoryThresholds(BaseModel):
    tax_benefit_excess_ratio: float
    capex_to_da_surge: float
    share_count_mismatch_ratio: float
    debt_mismatch_ratio: float
    split_suspect_ratio: float


class HistoryBlockText(BaseModel):
    title: str
    what_we_do: str
    why: str
    transition: str  # one line on how this result feeds the next step
    formula: str | None = None


class ValuationHistoryConfig(BaseModel):
    """Config of the valuation report's Step 1 (data) and Step 2 (history)."""

    version: str
    anchor_metric: str  # its annual periods define the fiscal years shown
    years: int
    annual_min_days: int
    annual_max_days: int
    period_match_tolerance_days: int
    quarterly_forms: list[str]
    tax_rate: float
    roic_bar_pct: float
    cagr_years: list[int]
    thresholds: HistoryThresholds
    blocks: dict[str, HistoryBlockText]
    metrics: list[HistoryMetricConfig]


class FinancialMetricsConfig(BaseModel):
    version: str
    annual_min_days: int
    annual_max_days: int
    # Quarterly reports: which SEC forms count, and how closely a period must match
    # the same period a year earlier (days), for 52/53-week years and odd month ends.
    quarterly_forms: list[str] = ["10-Q"]
    period_match_tolerance_days: int = 15
    metrics: list[MetricConfig]


# --- the valuation model (Steps 3-11): config/valuation_model.yaml ---------------------------


class DiscountRateRule(BaseModel):
    stable: float
    risky: float
    default: float
    large_market_cap_billion: float
    stable_positive_years: int
    risky_lookback_years: int
    risky_negative_years: int


class AssumptionDefaults(BaseModel):
    a1_years: int
    growth_basis_years: int
    haircut: float
    growth_cap: float
    terminal_growth: float
    discount_rate: DiscountRateRule
    terminal_multiple: dict[str, float]  # moat rating -> multiple
    default_moat: str


class AllowedRange(BaseModel):
    min: float | None = None
    max: float | None = None
    hard: bool = False  # never accepted outside, even with a reason


class SensitivityConfig(BaseModel):
    g1_offsets_pp: list[float]
    r_offsets_pp: list[float]
    multiple_extremes: list[float]


class ReverseDcfConfig(BaseModel):
    lower: float
    upper: float
    iterations: int
    reference_fcf_margin: float


class OpeningConfig(BaseModel):
    flow: str
    disclaimer: str
    disclosure_text: str  # {company} is filled in
    disclosure_tickers: list[str]


class ValuationModelConfig(BaseModel):
    version: str
    projection_years: int
    defaults: AssumptionDefaults
    min_justification_chars: int
    ranges: dict[str, AllowedRange]
    sensitivity: SensitivityConfig
    reverse_dcf: ReverseDcfConfig
    margin_of_safety_min: float
    opening: OpeningConfig
    blocks: dict[str, HistoryBlockText]
