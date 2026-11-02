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


class FinancialMetricsConfig(BaseModel):
    version: str
    annual_min_days: int
    annual_max_days: int
    # Quarterly reports: which SEC forms count, and how closely a period must match
    # the same period a year earlier (days), for 52/53-week years and odd month ends.
    quarterly_forms: list[str] = ["10-Q"]
    period_match_tolerance_days: int = 15
    metrics: list[MetricConfig]
