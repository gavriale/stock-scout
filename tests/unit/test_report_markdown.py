"""The Markdown rendering of the TSLA golden report: SKILL.md block format, short mode, tables."""

import re

import pytest
from tests.unit.golden_report import golden_report

from app.services.report_markdown import render_markdown, shorten


@pytest.fixture(scope="module")
def golden():  # type: ignore[no-untyped-def]
    return golden_report()


@pytest.fixture(scope="module")
def full(golden) -> str:  # type: ignore[no-untyped-def]
    return render_markdown(golden.report)


def test_the_document_opens_like_the_reference_report(full: str) -> None:
    assert full.startswith("# TSLA — Valuation Report\n")
    bottom = full.index("**Bottom line:** Under my assumptions the value is about $49.81")
    assert bottom < full.index("## Opening") < full.index("**Step 0, quick screen:")
    assert "This is not investment advice." in full[bottom : full.index("## Opening")]
    assert "`data → history → assumptions → DCF" not in full  # the map line is gone
    assert "market cap" not in full[: full.index("## Step 1")]
    assert "**Disclosure:**" not in full  # TSLA is not on the disclosure list


def test_every_step_is_a_heading_in_order(full: str) -> None:
    titles = re.findall(r"^## (Step \d+: .+)$", full, flags=re.M)

    assert [t.split(":")[0] for t in titles] == [f"Step {n}" for n in range(1, 12)]
    assert full.index("## Opening") < full.index("## Step 1") < full.index("## Glossary")
    assert full.index("## Step 11") < full.index("## Glossary") < full.index("## Sources")


def test_step_two_nests_its_five_items(full: str) -> None:
    assert re.findall(r"^### (2\.\d) ", full, flags=re.M) == ["2.1", "2.2", "2.3", "2.4", "2.5"]


def test_a_block_has_the_skill_md_parts_in_order(full: str) -> None:
    dcf = full[full.index("## Step 4: DCF") : full.index("## Step 5")]
    order = ["**What we do:**", "**Why:**", "**Formula:**", "**Substitution:**", "**Result:**"]

    positions = [dcf.index(part) for part in order]
    assert positions == sorted(positions)
    assert "**Result:** **$49.81 per share**" in dcf
    assert "- At 11%: 100 / 1.11^10 = $35.22." in dcf
    assert dcf.rstrip().endswith("**Next:** Compare the value with the price.")


def test_the_substitution_lines_are_the_ones_the_code_computed(full: str) -> None:
    assert "- FCF 2025 = 14.747 − 8.527 = 6.220" in full
    assert "- Year 1: FCF_1 = 6.702 × 1.12 = 7.507, then PV_1 = 7.507 / 1.11 = 6.763" in full
    assert "**Result:** **Moat" not in full  # a result is a number or a rating, never a placeholder
    assert "**Result:** **Narrow moat**" in full


def test_tables_are_markdown_tables_with_bold_base_cells(full: str) -> None:
    assert "| --- | --- | --- | --- |" in full
    assert "| **49.81** |" in full  # the base cell of the sensitivity grid
    assert "| Year | 1 | 2 | 3 |" in full
    assert "| A1 | FCF_0, cash-flow base | 6.702 |" in full


def test_a_pipe_inside_a_cell_does_not_break_the_table() -> None:
    from app.services.report_markdown import _cell

    assert _cell("a | b\nc") == r"a \| b c"


def test_interpretation_is_left_to_the_model_and_the_answers_stay_out(golden, full: str) -> None:  # type: ignore[no-untyped-def]
    assert "**What it means:**" not in full  # nothing wrote it yet: no empty heading either
    answers = (
        next(s for s in golden.report.steps if s.id == "11").blocks[0].results["practice_answers"]
    )
    assert answers and all(a not in full for a in answers)
    assert "Practice questions:" in full


def test_short_mode_drops_why_and_pitfall_but_keeps_the_derivations(golden, full: str) -> None:  # type: ignore[no-untyped-def]
    short = render_markdown(golden.report, "short")

    assert "**Why:**" not in short and "**Pitfall:**" not in short
    assert "**Why:**" in full and "**Pitfall:**" in full
    for kept in (
        "**What we do:**",
        "**Formula:**",
        "**Substitution:**",
        "**Result:**",
        "**Next:**",
    ):
        assert kept in short
    assert "- FCF 2025 = 14.747 − 8.527 = 6.220" in short
    assert len(short) < len(full)


def test_shorten_does_not_change_the_original_report(golden) -> None:  # type: ignore[no-untyped-def]
    before = golden.report.steps[3].blocks[0].why

    shorten(golden.report)

    assert golden.report.steps[3].blocks[0].why == before != ""


def test_the_disclosure_and_sources_are_in_the_document(golden) -> None:  # type: ignore[no-untyped-def]
    from dataclasses import replace

    opening = replace(golden.report.opening, disclosure="I'm a model made by Anthropic.")
    text = render_markdown(replace(golden.report, opening=opening))

    assert "**Disclosure:** I'm a model made by Anthropic." in text
    assert "## Sources" in text and "SEC EDGAR XBRL company facts" in text
