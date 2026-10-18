import re
from dataclasses import dataclass
from html.parser import HTMLParser

# The 10-K form is defined by SEC regulation (Regulation S-K): "Item 1A" is
# always Risk Factors. So these section names are facts about the form, not
# tunable config -- unlike themes or scoring weights.
KEPT_SECTIONS: dict[str, str] = {
    "1": "Business",
    "1A": "Risk Factors",
    "3": "Legal Proceedings",
    "7": "Management's Discussion and Analysis",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
}

# A span shorter than this is treated as "heading with no real body" (e.g. a
# table-of-contents line, or a one-line "None."), not as a usable section.
MIN_SECTION_CHARS = 200

_SKIP_TAGS = {"script", "style", "title", "head", "ix:header"}
_BLOCK_TAGS = {
    "p", "div", "br", "tr", "li", "ul", "ol", "table", "section",
    "h1", "h2", "h3", "h4", "h5", "h6",
}  # fmt: skip
_CELL_TAGS = {"td", "th"}

# A heading is a line that STARTS with "Item <number><optional letter>".
# Anchoring to the line start (re.MULTILINE) is what keeps mid-sentence
# cross-references like "...see Item 1A, Risk Factors..." from counting.
_ITEM_HEADING = re.compile(r"^\s*item\s+(\d{1,2}[ab]?)(?![a-z0-9])", re.IGNORECASE | re.MULTILINE)
_MAX_HEADING_LINE_CHARS = 200


class _TextExtractor(HTMLParser):
    """Collects visible text from HTML, one line per block element.

    Uses the stdlib parser (not BeautifulSoup) to keep dependencies down; it
    is event-driven like a SAX parser in Java/C#: the methods below are
    callbacks fired as the parser walks the document.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")
        elif tag in _CELL_TAGS:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def html_to_text(html: str) -> str:
    """Visible text of an HTML filing: one non-empty line per paragraph, with
    scripts, styles and hidden inline-XBRL metadata (`ix:header`) removed.
    """
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    lines = []
    for raw_line in extractor.text().split("\n"):
        line = re.sub(r"\s+", " ", raw_line.replace("\xa0", " ")).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


@dataclass
class Section:
    item: str  # "1A"
    name: str  # "Risk Factors"
    text: str


@dataclass
class ParsedFiling:
    sections: list[Section]
    missing: list[str]  # item keys we wanted but could not find real content for


def split_sections(text: str) -> ParsedFiling:
    """Split a filing's plain text into its Items.

    The hard part: every Item heading appears twice -- once in the table of
    contents (followed by almost nothing) and once for real. So we find
    *every* heading, measure the text each one spans up to the next heading,
    and for each Item keep the longest span. The table-of-contents span is
    always tiny, so it loses.

    Honest about failure: Items we can't find real content for are listed in
    `missing`, never guessed or padded.
    """
    headings: list[tuple[int, int, str]] = []  # (heading start, body start, item key)
    for match in _ITEM_HEADING.finditer(text):
        line_end = text.find("\n", match.start() + 1)
        line_end = len(text) if line_end == -1 else line_end
        # The heading may continue on this line ("Item 1A. Risk Factors");
        # body text starts on the next line. A very long line starting with
        # "Item 1" is a paragraph, not a heading.
        if line_end - match.start() > _MAX_HEADING_LINE_CHARS:
            continue
        headings.append((match.start(), line_end, match.group(1).upper()))

    best: dict[str, str] = {}
    for i, (_, body_start, item) in enumerate(headings):
        body_end = headings[i + 1][0] if i + 1 < len(headings) else len(text)
        body = text[body_start:body_end].strip()
        if (
            item in KEPT_SECTIONS
            and len(body) >= MIN_SECTION_CHARS
            and len(body) > len(best.get(item, ""))
        ):
            best[item] = body

    sections = [
        Section(item, KEPT_SECTIONS[item], best[item]) for item in KEPT_SECTIONS if item in best
    ]
    missing = [item for item in KEPT_SECTIONS if item not in best]
    return ParsedFiling(sections=sections, missing=missing)
