"""The shape of what the research agent submits (`submit_research`).

The model's answer is untrusted input: the API does not enforce the tool's JSON schema on it, so a
nested object can arrive as a string. These classes are the one place that says what a valid answer
looks like. `ResearchSubmission.model_validate(data)` checks every type, recursively, and raises
`ValidationError` with a path for each problem ("moat: Input should be a valid dictionary or
object"), which goes back to the model so it can resubmit. What the values *mean* (is a citation a
passage the model was shown?) is checked afterwards, in `report_research.validate_research`.

Java/C# comparison: a DTO with Bean Validation / DataAnnotations. Python's type hints are not
enforced at runtime; Pydantic is what enforces them. `strict=True` stops it from quietly turning a
number into text or the reverse.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Strict: "0.05" is not a number and 5 is not text. Unknown keys are ignored, as before.
_STRICT = ConfigDict(strict=True)


class Business(BaseModel):
    model_config = _STRICT

    what_it_does: str
    how_it_makes_money: str
    citations: list[str]


class Risk(BaseModel):
    model_config = _STRICT

    risk: str
    evidence: str
    assumption_id: str  # which of A1..A7 it hits; the allowed ids are checked by validate_research
    stressed_value: float  # strict float still accepts an int, and rejects text
    reason: str
    citation: str


class MoatSource(BaseModel):
    model_config = _STRICT

    source: str
    applies: Literal["Yes", "Partly", "Weak", "No"]
    evidence: str


class SecondOpinion(BaseModel):
    model_config = _STRICT

    name: str
    rating: str
    note: str
    citation: str


class Moat(BaseModel):
    model_config = _STRICT

    rating: Literal["none", "narrow", "wide"]
    rating_reason: str
    sources: list[MoatSource] = Field(default_factory=list)
    threats: list[str] = Field(default_factory=list)
    second_opinion: SecondOpinion | None = None


class UnusualEvent(BaseModel):
    model_config = _STRICT

    date: str
    what_happened: str
    market_reaction: str
    citation: str


class AnomalyExplanation(BaseModel):
    model_config = _STRICT

    anomaly_id: str
    explanation: str
    citation: str


class ResearchSubmission(BaseModel):
    model_config = _STRICT

    business: Business
    risks: list[Risk]
    moat: Moat
    anomalies: list[AnomalyExplanation] = Field(default_factory=list)
    unusual_event: UnusualEvent | None = None


def problems_from(error: Exception) -> list[str]:
    """A ValidationError as short sentences the model can act on: "moat: Input should be ..."."""
    errors = getattr(error, "errors", None)
    if errors is None:
        return [str(error)]
    out: list[str] = []
    for e in errors():
        where = ".".join(str(part) for part in e["loc"]) or "the submission"
        out.append(f"{where}: {e['msg']} (it must match the submit_research schema).")
    return out
