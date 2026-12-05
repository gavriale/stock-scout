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
    interest_income_overlap_ratio: float = 0.05
    dividend_noise_years: int = 2


class HistoryBlockText(BaseModel):
    title: str
    what_we_do: str
    why: str
    transition: str  # one line on how this result feeds the next step
    formula: str | None = None
    pitfall: str | None = None  # how the step can mislead, when it is a property of the method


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


class ScenarioConfig(BaseModel):
    a1: str  # fcf_minus_sbc or ttm_owner_earnings
    g1: float
    moat: str  # the moat rating whose terminal multiple the scenario uses


class InversionConfig(BaseModel):
    max_buy_fraction: float
    tolerable_bear_loss: float
    required_ratio: float


class MoatConfig(BaseModel):
    evidence_years: int
    wide_share: float
    narrow_share: float
    sources: list[str]


class GrahamConfig(BaseModel):
    size_min_revenue_billion: float
    current_ratio_min: float
    earnings_years: int
    dividend_years: int
    eps_growth_min: float
    eps_average_years: int
    pe_max: float
    pe_pb_max: float


class SummaryConfig(BaseModel):
    top_assumptions: int
    practice_margin_drop_points: float
    practice_share_increase: float
    invite: str


class OpeningConfig(BaseModel):
    flow: str
    disclaimer: str
    author: str = ""  # the byline: "<date> · <author>"; empty means the date alone
    disclosure_text: str  # {relationship} is filled in
    disclosure_relation_default: str  # {company} is filled in; used when no model wrote it
    disclosure_tickers: list[str]


class QuickScreenConfig(BaseModel):
    """Step 0: the ceiling value under generous assumptions."""

    discount_rate: float
    terminal_multiple: float
    growth_cap: float
    revenue_cagr_years: int
    operating_income_cagr_years: int


class MarginSwitchRule(BaseModel):
    ttm_fcf_at_or_below: float
    negative_fcf_years: int
    lookback_years: int


class MarginScenarioRule(BaseModel):
    growth_shift_pp: float  # moves A2 and A3 by this many percentage points
    end_margin: float  # the scenario's A6


class MarginSensitivityConfig(BaseModel):
    margin_offsets_pp: list[float]
    growth_offsets_pp: list[float]
    multiple_extremes: list[float]
    r_offsets_pp: list[float]


class MarginSearchRange(BaseModel):
    lower: float
    upper: float


class MarginModelConfig(BaseModel):
    """config/valuation_model.yaml `margin_model`: the revenue-margin model's rules."""

    switch: MarginSwitchRule
    growth_basis_years: int
    haircut: float
    discount_rate: float
    terminal_multiple: float
    end_margin: float
    scenarios: dict[str, MarginScenarioRule]
    sensitivity: MarginSensitivityConfig
    reverse_margin: MarginSearchRange
    ranges: dict[str, AllowedRange]


class ValuationModelConfig(BaseModel):
    version: str
    projection_years: int
    defaults: AssumptionDefaults
    min_justification_chars: int
    ranges: dict[str, AllowedRange]
    margin_model: MarginModelConfig
    sensitivity: SensitivityConfig
    reverse_dcf: ReverseDcfConfig
    margin_of_safety_min: float
    margin_of_safety_high: float
    quick_screen: QuickScreenConfig
    scenarios: dict[str, ScenarioConfig]
    probabilities: dict[str, float]
    inversion: InversionConfig
    moat: MoatConfig
    graham: GrahamConfig
    summary: SummaryConfig
    glossary: list[tuple[str, str]]
    opening: OpeningConfig
    blocks: dict[str, HistoryBlockText]


class AiPricing(BaseModel):
    input_per_mtok: float
    output_per_mtok: float
    cache_write_per_mtok: float
    cache_read_per_mtok: float
    web_search_per_request: float


class AiLimits(BaseModel):
    max_turns: int
    max_web_searches: int
    web_searches_per_request: int
    effort: str
    research_max_tokens: int
    assumptions_max_tokens: int
    writer_max_tokens: int
    timeout_seconds: float
    http_retries: int


class AiFilingConfig(BaseModel):
    items: list[str]
    default_k: int  # passages one search_filing call returns when the model gives no k
    max_k: int  # the most it may ask for


class AiValidatorConfig(BaseModel):
    free_integer_max: int
    year_min: int
    year_max: int


class ValuationAiConfig(BaseModel):
    """config/valuation_ai.yaml: prices, caps and the 10-K search limits of the Claude step."""

    version: str
    model: str
    pricing: AiPricing
    budget_abort_usd: float
    limits: AiLimits
    web_search_tool_type: str
    filing: AiFilingConfig
    research_cache_dir: str
    reuse_max_age_days: int
    validator: AiValidatorConfig
