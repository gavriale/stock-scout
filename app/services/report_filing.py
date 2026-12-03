"""The 10-K text the research loop reads: Items 1 (business), 1A (risk factors) and 7 (MD&A),
trimmed to the paragraphs that matter most and labelled so the model can cite them.

Why trim: the model is billed for every token it reads, and a full 10-K runs to hundreds of
thousands. The rule is deterministic and simple (no model decides what to keep): the opening of the
Item, then the paragraphs with the most keyword hits (keywords in config/valuation_ai.yaml), in
their original order. A paragraph keeps its number in the Item, so `[1A.12]` always means the 12th
paragraph of Item 1A, trimmed or not.
"""

from dataclasses import dataclass, field

from app.clients.sec import SecFilingClient
from app.clients.sec.base import FilingRef
from app.services.config_models import AiFilingConfig
from app.services.filing_parser import html_to_text, split_sections

GAP = "[...]"
MAX_HITS_PER_PARAGRAPH = 6  # one keyword-stuffed paragraph must not crowd out the rest


@dataclass
class FilingItems:
    ref: FilingRef | None
    items: dict[str, str] = field(default_factory=dict)  # item -> labelled, trimmed text
    missing: list[str] = field(default_factory=list)  # items the filing has no real content for
    full_chars: dict[str, int] = field(default_factory=dict)  # size before trimming

    def labels(self) -> set[str]:
        """Every paragraph label the model was shown, such as "1A.12"."""
        found: set[str] = set()
        for text in self.items.values():
            for line in text.splitlines():
                if line.startswith("[") and "]" in line and line != GAP:
                    found.add(line[1 : line.index("]")])
        return found


def trim_item(item: str, text: str, max_chars: int, keywords: list[str], keep_first: int) -> str:
    paragraphs = [p for p in text.split("\n") if p.strip()]
    labelled = [f"[{item}.{i}] {p}" for i, p in enumerate(paragraphs, 1)]
    if sum(len(p) + 1 for p in labelled) <= max_chars:
        return "\n".join(labelled)

    lowered = [p.lower() for p in paragraphs]
    scores = [
        min(sum(p.count(k.lower()) for k in keywords), MAX_HITS_PER_PARAGRAPH) for p in lowered
    ]
    chosen: set[int] = set()
    used = 0
    for i in range(min(keep_first, len(labelled))):
        chosen.add(i)
        used += len(labelled[i]) + 1
    # best score first; among equals the earlier paragraph (the order of a filing is meaningful)
    for i in sorted(range(len(labelled)), key=lambda j: (-scores[j], j)):
        if i in chosen or scores[i] == 0:
            continue
        if used + len(labelled[i]) + 1 > max_chars:
            continue
        chosen.add(i)
        used += len(labelled[i]) + 1

    out: list[str] = []
    previous = -1
    for i in sorted(chosen):
        if previous != -1 and i != previous + 1:
            out.append(GAP)
        out.append(labelled[i])
        previous = i
    return "\n".join(out)


def items_from_html(html: str, config: AiFilingConfig) -> FilingItems:
    parsed = split_sections(html_to_text(html))
    by_item = {s.item: s.text for s in parsed.sections}
    result = FilingItems(ref=None)
    for item in config.items:
        text = by_item.get(item)
        if text is None:
            result.missing.append(item)
            continue
        result.full_chars[item] = len(text)
        result.items[item] = trim_item(
            item, text, config.max_chars[item], config.keywords, config.keep_first_paragraphs
        )
    return result


async def load_filing_items(
    sec_client: SecFilingClient, cik: str, config: AiFilingConfig
) -> FilingItems:
    """The latest 10-K's Items, trimmed. One request to SEC for the filing list and one for the
    document. Raises FilingNotFoundError / UpstreamProviderError like the client does."""
    ref = await sec_client.get_latest_10k_ref(cik)
    html = await sec_client.download_document(ref)
    result = items_from_html(html, config)
    result.ref = ref
    return result
