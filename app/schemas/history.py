from datetime import date
from typing import Any

from pydantic import BaseModel


class DataRowOut(BaseModel):
    item: str
    value: str | None
    source: str | None
    as_of: date | None
    missing: bool
    note: str | None


class AnomalyOut(BaseModel):
    id: str
    title: str
    detail: str
    handling: str
    values: dict[str, Any]
    explanation: str | None  # filled in later by the language-model step


class ColumnOut(BaseModel):
    label: str  # a fiscal year, or "TTM" for the last four quarters
    inputs: dict[str, float | None]
    derived: dict[str, float | None]


class GrowthOut(BaseModel):
    label: str
    start_label: str
    end_label: str
    years: int
    value_pct: float | None
    reason: str | None


class BlockOut(BaseModel):
    id: str
    title: str
    what_we_do: str
    why: str
    formula: str | None
    substitution: list[str]
    results: dict[str, Any]
    transition: str
    what_it_means: str | None  # filled in later by the language-model step
    pitfall: str | None  # same: how the step can mislead, when relevant


class HistoryResponse(BaseModel):
    """Steps 1 and 2 of the valuation report: the data used, the anomalies in it, and what the
    business has proven (free cash flow, growth, return on capital, dilution, net cash)."""

    ticker: str
    company_name: str
    units: str
    fiscal_years: list[str]
    data_title: str
    data_what_we_do: str
    data_why: str
    data_transition: str
    data_table: list[DataRowOut]
    anomalies: list[AnomalyOut]
    columns: list[ColumnOut]
    growth: list[GrowthOut]
    blocks: list[BlockOut]
    metrics_missing: list[str]
    notes: list[str]
