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
    """The top of the report: the verdict first, then Step 0 and a few lines on the company.

    `bottom_line` is the text after "Bottom line:"; `disclosure` the text after "Disclosure:";
    `screen` the whole Step 0 line (with its **bold** verdict). `about`, `special` and
    `unusual_event` are the "What the company does", "What's special about this case" and "Unusual
    event" lines (None = the line is left out). `flow` and `disclaimer` are kept in the data but no
    longer printed. `numbers` holds what the bottom line was composed from, so the language-model
    step can recompose it with its own phrases; it is not part of the API's answer."""

    bottom_line: str
    flow: str
    about: str | None
    disclaimer: str
    disclosure: str | None = None
    author: str | None = None
    screen: str | None = None
    special: str | None = None
    unusual_event: str | None = None
    numbers: dict[str, Any] = field(default_factory=dict)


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


def report_from_dict(data: dict[str, Any]) -> Report:
    """A Report from the JSON that was stored (`ReportOut`'s shape), so a stored report can be
    shortened and rendered as Markdown exactly like a freshly built one."""

    def table(t: dict[str, Any]) -> Table:
        return Table(t["header"], t["rows"], t.get("title"), t.get("note"))

    def block(b: dict[str, Any]) -> Block:
        return Block(
            id=b["id"],
            title=b["title"],
            what_we_do=b["what_we_do"],
            why=b["why"],
            formula=b.get("formula"),
            substitution=b.get("substitution", []),
            results=b.get("results", {}),
            transition=b.get("transition", ""),
            headline=b.get("headline"),
            what_it_means=b.get("what_it_means"),
            pitfall=b.get("pitfall"),
            tables=[table(t) for t in b.get("tables", [])],
            bullets=b.get("bullets", []),
        )

    def step(s: dict[str, Any]) -> Step:
        return Step(
            id=s["id"],
            title=s["title"],
            blocks=[block(b) for b in s.get("blocks", [])],
            tables=[table(t) for t in s.get("tables", [])],
            bullets=s.get("bullets", []),
            paragraph=s.get("paragraph"),
            transition=s.get("transition"),
        )

    o = data["opening"]
    return Report(
        ticker=data["ticker"],
        company_name=data["company_name"],
        as_of=date.fromisoformat(str(data["as_of"])),
        opening=Opening(
            o["bottom_line"],
            o["flow"],
            o.get("about"),
            o["disclaimer"],
            o.get("disclosure"),
            o.get("author"),
            o.get("screen"),
            o.get("special"),
            o.get("unusual_event"),
        ),
        steps=[step(s) for s in data.get("steps", [])],
        glossary=[(g[0], g[1]) for g in data.get("glossary", [])],
        sources=data.get("sources", []),
        notes=data.get("notes", []),
        stages_built=data.get("stages_built", []),
    )
