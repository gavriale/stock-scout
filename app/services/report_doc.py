"""The shape of the valuation report as a document: steps made of blocks, blocks made of text lines
and tables. Every step builder produces these, and the Markdown and web renderers read only them,
so a new step never needs a new renderer.

Cells and lines are already formatted strings ("−2.16", "12%"); the numbers behind them are kept in
each block's `results`.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

MINUS = "−"  # the report writes negative numbers with a real minus sign


def num(x: float | None, digits: int = 3) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}".replace("-", MINUS)


def pct(x: float | None, digits: int = 2) -> str:
    """x is already in percent (12.0 -> "12.00%")."""
    return "n/a" if x is None else f"{x:.{digits}f}%".replace("-", MINUS)


def frac_pct(x: float | None, digits: int = 0) -> str:
    """x is a fraction (0.12 -> "12%")."""
    return "n/a" if x is None else pct(x * 100, digits)


def usd(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None else f"${x:,.{digits}f}".replace("-", MINUS)


@dataclass
class Table:
    header: list[str]
    rows: list[list[str]]
    title: str | None = None
    note: str | None = None


@dataclass
class Block:
    """One step (or sub-step) in the format SKILL.md prescribes: what we do, why, formula,
    substitution, result, what it means, pitfall, transition."""

    id: str
    title: str
    what_we_do: str
    why: str
    formula: str | None
    substitution: list[str]
    results: dict[str, Any]
    transition: str = ""
    headline: str | None = None  # the result in one line, shown in bold (SKILL.md's "result")
    what_it_means: str | None = None  # written later by the language-model step
    pitfall: str | None = None  # same: how the step can mislead, when relevant
    tables: list[Table] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)


@dataclass
class Step:
    id: str  # "1".."11"
    title: str
    blocks: list[Block]
    tables: list[Table] = field(default_factory=list)  # tables that follow all the blocks
    bullets: list[str] = field(default_factory=list)
    paragraph: str | None = None  # a closing paragraph ("what the history says"), model-written
    transition: str | None = None


@dataclass
class Opening:
    bottom_line: str
    flow: str
    about: str | None
    disclaimer: str
    disclosure: str | None = None


@dataclass
class Report:
    ticker: str
    company_name: str
    as_of: date
    opening: Opening
    steps: list[Step]
    glossary: list[tuple[str, str]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    stages_built: list[str] = field(default_factory=list)  # e.g. ["1-2", "3-6"]
