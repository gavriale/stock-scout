from typing import Literal

from pydantic import BaseModel

from app.schemas.brief import BriefResponse


class ProfileStep(BaseModel):
    code: Literal["screen", "filing", "financials", "brief"]
    text: str  # one sentence a person can read: what this step does


class ProfileStatus(BaseModel):
    """What it would take to show this company's brief right now. Costs nothing to ask."""

    ticker: str
    name: str
    # "stored": a brief written earlier is still valid, so `brief` is set and showing it is free.
    # "missing": nothing valid is stored; `steps_needed` is what building one involves.
    state: Literal["stored", "missing"]
    brief: BriefResponse | None
    steps_needed: list[ProfileStep]
    generator: str  # who would write it: a model name, or "extractive" (free, nothing stored)
    # Rough cost of the "brief" step if it has to run: what earlier briefs cost on average.
    # 0 for a stored brief and for the extractive mode.
    estimated_input_tokens: int
    estimated_output_tokens: int


class ProfileBuilt(BaseModel):
    steps_run: list[ProfileStep]  # the steps that actually ran; empty means nothing was needed
    brief: BriefResponse


class CompanyListItem(BaseModel):
    ticker: str
    name: str
    themes: list[str]
    brief_stored: bool  # a valid brief is stored: showing it is free
