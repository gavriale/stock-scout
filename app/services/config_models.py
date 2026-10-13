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
