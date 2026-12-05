"""Render the valuation report document as Markdown, in the format docs/SKILL.md prescribes.

Each step reads: what we do, why, formula, substitution, result (bold), what it means, pitfall,
next. "Short" mode drops the why and the pitfall and keeps the derivations (SKILL.md: the
"short version").
Only the document types in report_doc.py are read, so every step renders the same way.
"""

from dataclasses import replace

from app.services.report_doc import Block, Report, Step, Table

SHORT = "short"
FULL = "full"


def shorten(report: Report) -> Report:
    """A copy without the "why" and "pitfall" of any block: the short version."""
    steps = [
        replace(step, blocks=[replace(b, why="", pitfall=None) for b in step.blocks])
        for step in report.steps
    ]
    return replace(report, steps=steps)


def render_markdown(report: Report, mode: str = FULL) -> str:
    if mode == SHORT:
        report = shorten(report)
    byline = report.as_of.strftime("%b %d, %Y") + (
        f" · {report.opening.author}" if report.opening.author else ""
    )
    out: list[str] = [f"# {report.ticker} — Valuation Report", "", byline, ""]
    out += _opening(report)
    for step in report.steps:
        out += _step(step)
    out += _glossary(report)
    if report.notes:
        out += ["## Notes", "", *[f"- {n}" for n in report.notes], ""]
    if report.sources:
        out += ["## Sources", "", *[f"- {s}" for s in report.sources], ""]
    return "\n".join(out).rstrip() + "\n"


def _opening(report: Report) -> list[str]:
    """The top: Bottom line, Disclosure (if any), then "## Opening" with Step 0 and the lines about
    the company. A line with no text is left out."""
    o = report.opening
    lines = [f"**Bottom line:** {o.bottom_line}", ""]
    if o.disclosure:
        lines += [f"**Disclosure:** {o.disclosure}", ""]
    lines += ["## Opening", ""]
    if o.screen:
        lines += [o.screen, ""]
    for label, text in (
        ("What the company does", o.about),
        ("What's special about this case", o.special),
        ("Unusual event", o.unusual_event),
    ):
        if text:
            lines += [f"**{label}:** {text}", ""]
    return lines


def _step(step: Step) -> list[str]:
    lines = [f"## {step.title}", ""]
    nested = len(step.blocks) > 1
    for block in step.blocks:
        lines += _block(block, nested)
    for table in step.tables:
        lines += _table(table)
    if step.bullets:
        lines += [*[f"- {b}" for b in step.bullets], ""]
    if step.paragraph:
        lines += [step.paragraph, ""]
    if step.transition:
        lines += [f"**Next:** {step.transition}", ""]
    return lines


def _block(block: Block, nested: bool) -> list[str]:
    lines: list[str] = []
    if nested:
        lines += [f"### {block.id} {block.title}", ""]
    what = [f"**What we do:** {block.what_we_do}"]
    if block.why:
        what.append(f"**Why:** {block.why}")
    lines += [" ".join(what), ""]
    if block.formula:
        lines += [f"**Formula:** `{block.formula}`", ""]
    if block.substitution:
        lines += ["**Substitution:**", "", *[f"- {s}" for s in block.substitution], ""]
    if block.headline:
        lines += [f"**Result:** **{block.headline}**", ""]
    for table in block.tables:
        lines += _table(table)
    if block.bullets:
        lines += [*[f"- {b}" for b in block.bullets], ""]
    if block.what_it_means:
        lines += [f"**What it means:** {block.what_it_means}", ""]
    if block.pitfall:
        lines += [f"**Pitfall:** {block.pitfall}", ""]
    if nested and block.transition:
        lines += [f"**Next:** {block.transition}", ""]
    return lines


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _table(table: Table) -> list[str]:
    lines: list[str] = []
    if table.title:
        lines += [f"**{table.title}**", ""]
    lines += [
        "| " + " | ".join(_cell(h) for h in table.header) + " |",
        "| " + " | ".join("---" for _ in table.header) + " |",
    ]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in table.rows]
    lines.append("")
    if table.note:
        lines += [table.note, ""]
    return lines


def _glossary(report: Report) -> list[str]:
    if not report.glossary:
        return []
    table = Table(["Term", "Definition"], [[t, d] for t, d in report.glossary])
    return ["## Glossary", "", *_table(table)]
