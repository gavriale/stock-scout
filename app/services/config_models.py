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


class FinancialMetricsConfig(BaseModel):
    version: str
    annual_min_days: int
    annual_max_days: int
    metrics: list[MetricConfig]
