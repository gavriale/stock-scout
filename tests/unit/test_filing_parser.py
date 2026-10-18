import asyncio

from app.clients.sec.fixture import FixtureSecClient
from app.services.filing_parser import MIN_SECTION_CHARS, html_to_text, split_sections

# Filler long enough to count as a real section body (>= MIN_SECTION_CHARS).
BODY = "word " * (MIN_SECTION_CHARS // 5 + 5)


def test_html_to_text_puts_each_block_on_its_own_line() -> None:
    html = "<html><body><p>First paragraph.</p><div>Second&nbsp;one</div></body></html>"

    assert html_to_text(html) == "First paragraph.\nSecond one"


def test_html_to_text_drops_scripts_styles_and_hidden_xbrl_header() -> None:
    html = (
        "<style>p {color: red}</style><script>var x = 1;</script>"
        "<div><ix:header>HIDDEN-FACTS</ix:header></div><p>Visible text</p>"
    )

    assert html_to_text(html) == "Visible text"


def test_html_to_text_keeps_table_row_cells_on_one_line() -> None:
    html = "<table><tr><td>Item 1.</td><td>Business</td><td>3</td></tr></table>"

    assert html_to_text(html) == "Item 1. Business 3"


def test_split_sections_finds_items_and_names_them() -> None:
    text = f"Item 1. Business\n{BODY}\nItem 1A. Risk Factors\n{BODY}\nItem 2. Properties\nx"

    parsed = split_sections(text)

    assert [(s.item, s.name) for s in parsed.sections] == [
        ("1", "Business"),
        ("1A", "Risk Factors"),
    ]


def test_table_of_contents_does_not_win_over_the_real_section() -> None:
    # Every heading appears twice: in the table of contents (no body) and for real.
    text = (
        "Item 1. Business\nItem 1A. Risk Factors\nItem 7. MD&A\n"
        f"Item 1. Business\nREAL-BUSINESS {BODY}\n"
        f"Item 1A. Risk Factors\nREAL-RISKS {BODY}\n"
        f"Item 7. MD&A\nREAL-MDA {BODY}\n"
        "Item 8. Financial Statements\nignored"
    )

    parsed = split_sections(text)

    by_item = {s.item: s.text for s in parsed.sections}
    assert by_item["1"].startswith("REAL-BUSINESS")
    assert by_item["1A"].startswith("REAL-RISKS")
    assert by_item["7"].startswith("REAL-MDA")


def test_missing_and_too_short_sections_are_reported_not_invented() -> None:
    text = f"Item 1. Business\n{BODY}\nItem 1A. Risk Factors\nNone.\nItem 2. Properties\n{BODY}"

    parsed = split_sections(text)

    assert [s.item for s in parsed.sections] == ["1"]
    assert parsed.missing == ["1A", "3", "7", "7A"]


def test_cross_reference_inside_a_sentence_is_not_a_heading() -> None:
    text = (
        f"Item 1. Business\n{BODY} For details see Item 1A. Risk Factors in this report. {BODY}\n"
        "Item 3. Legal Proceedings\nshort"
    )

    parsed = split_sections(text)

    assert [s.item for s in parsed.sections] == ["1"]
    assert "see Item 1A. Risk Factors" in parsed.sections[0].text


def test_no_headings_at_all_yields_no_sections() -> None:
    parsed = split_sections("Just some prose with no item headings.")

    assert parsed.sections == []
    assert parsed.missing == ["1", "1A", "3", "7", "7A"]


def test_fixture_filing_parses_into_all_five_sections() -> None:
    # End-to-end over the synthetic filing: HTML -> text -> sections.
    # asyncio.run() drives the async client from a plain sync test, so no
    # pytest plugin is needed.
    client = FixtureSecClient()
    ref = asyncio.run(client.get_latest_10k_ref("0000000001"))
    html = asyncio.run(client.download_document(ref))

    text = html_to_text(html)
    parsed = split_sections(text)

    assert "ENTITY-METADATA" not in text
    assert [s.item for s in parsed.sections] == ["1", "1A", "3", "7", "7A"]
    assert parsed.missing == []
