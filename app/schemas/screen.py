from datetime import datetime

from pydantic import BaseModel


class ScreenResultOut(BaseModel):
    ticker: str
    name: str
    score: float
    status: str
    reasons: list[str]


class ScreenResponse(BaseModel):
    theme: str
    cutoff: float
    scoring_config_version: str
    results: list[ScreenResultOut]


class LatestScreenResultOut(ScreenResultOut):
    computed_at: datetime


class LatestScreenResponse(BaseModel):
    theme: str
    results: list[LatestScreenResultOut]
