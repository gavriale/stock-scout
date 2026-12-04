from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class OverrideIn(BaseModel):
    value: float
    reason: str | None = Field(
        None, description="Why; required when the value is outside its usual range"
    )


class ValuationRequest(BaseModel):
    """What a caller can set. Everything is optional: with an empty body the report uses the rule
    defaults and the live price."""

    overrides: dict[str, OverrideIn] = Field(
        default_factory=dict,
        description="Assumption ledger overrides by ID: A1..A7 (A1..A8 in the revenue-margin "
        "model)",
    )
    price: float | None = Field(None, description="Use this price instead of the quote")
    # Step 7 and 8 inputs (Slice D)
    scenario_overrides: dict[str, dict[str, OverrideIn]] = Field(
        default_factory=dict,
        description='Per scenario ("bear", "bull"): overrides by ID A1, A2, A3, A5 '
        "(A2, A3, A6 in the revenue-margin model)",
    )
    probabilities: dict[str, float] | None = Field(
        None, description="bear/base/bull probabilities; default 25/50/25 (placeholders)"
    )
    risks: list[dict[str, str]] = Field(
        default_factory=list,
        description="Step 7 risk rows: risk, evidence, assumption_hit, value_if_it_materializes",
    )
    moat: dict[str, Any] = Field(
        default_factory=dict,
        description="Step 8 inputs: rating (none/narrow/wide), sources, threats, second_opinion",
    )
    model: Literal["auto", "cash_flow", "revenue_margin"] = Field(
        "auto",
        description="Which valuation model: auto (the cash-flow model, or the revenue-margin "
        "model when there is no positive cash flow to project), or force one",
    )


class TableOut(BaseModel):
    header: list[str]
    rows: list[list[str]]
    title: str | None
    note: str | None


class BlockDocOut(BaseModel):
    id: str
    title: str
    what_we_do: str
    why: str
    formula: str | None
    substitution: list[str]
    results: dict[str, Any]
    transition: str
    headline: str | None
    what_it_means: str | None
    pitfall: str | None
    tables: list[TableOut]
    bullets: list[str]


class StepOut(BaseModel):
    id: str
    title: str
    blocks: list[BlockDocOut]
    tables: list[TableOut]
    bullets: list[str]
    paragraph: str | None
    transition: str | None


class OpeningOut(BaseModel):
    bottom_line: str
    flow: str
    about: str | None
    disclaimer: str
    disclosure: str | None
    author: str | None = None
    screen: str | None = None
    special: str | None = None
    unusual_event: str | None = None


class ReportOut(BaseModel):
    """The valuation report as a document: opening, steps, glossary. Same structure the Markdown
    and the web page render."""

    ticker: str
    company_name: str
    as_of: date
    opening: OpeningOut
    steps: list[StepOut]
    glossary: list[list[str]]
    sources: list[str]
    notes: list[str]
    stages_built: list[str]


class StoredValuationSummary(BaseModel):
    """One row of the list of stored valuations: the newest one of a ticker, without the report."""

    ticker: str
    company_name: str
    stored_at: datetime
    as_of: date
    ai: bool
    customized: bool


class StoredValuationOut(BaseModel):
    """The newest valuation built for a ticker, with how old it is. A snapshot: its price and
    figures are those of `as_of`, not of today."""

    ticker: str
    stored_at: datetime
    as_of: date
    ai: bool  # the Claude step wrote it
    customized: bool  # the caller fixed a price or assumptions
    report: ReportOut
