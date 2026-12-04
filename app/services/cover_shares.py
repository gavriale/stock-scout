"""The cover-page share count, read from a filing's own inline XBRL.

SEC's "company facts" API leaves out any value that carries a dimension, and a company with several
classes of common stock (Planet Labs has Class A and Class B) reports its cover-page count once per
class, each with the class as a dimension. So that API has no cover-page count for such a company,
and the report could not compute a market cap or a value per share. The filing itself has the
numbers: `<ix:nonFraction name="dei:EntityCommonStockSharesOutstanding" contextRef="...">`, where
the context says the date and the class.

Rules, so nothing is guessed:
- a count without a class dimension is the company's total: use it as is;
- otherwise add up the per-class counts, taking each class's newest value once;
- a figure that cannot be read as a plain number (a word, a dash) is skipped, and if nothing can be
  read the answer is None, which the report states as missing.

Pure functions over text, no network: the client downloads the filing, this file reads it.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

COVER_TAG = "dei:EntityCommonStockSharesOutstanding"

_CONTEXT = re.compile(
    r"<xbrli:context\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</xbrli:context>", re.S | re.I
)
_INSTANT = re.compile(r"<xbrli:instant>\s*(\d{4}-\d{2}-\d{2})\s*</xbrli:instant>", re.I)
_MEMBER = re.compile(
    r"<xbrldi:(?:explicit|typed)member\b[^>]*>(.*?)</xbrldi:(?:explicit|typed)member>", re.S | re.I
)
_FACT = re.compile(r"<ix:nonfraction\b([^>]*)>(.*?)</ix:nonfraction>", re.S | re.I)
_ATTR = re.compile(r"([\w:.-]+)\s*=\s*\"([^\"]*)\"")
_TAG = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class CoverShares:
    value: int  # shares outstanding, all classes together
    as_of: date  # the date the cover page gives the count for
    classes: dict[str, int]  # per class (empty when the filing gives one total)


def _contexts(html: str) -> dict[str, tuple[date, str | None]]:
    """context id -> (instant, class member or None) for every context with an instant date."""
    found: dict[str, tuple[date, str | None]] = {}
    for match in _CONTEXT.finditer(html):
        instant = _INSTANT.search(match.group(2))
        if instant is None:
            continue
        member = _MEMBER.search(match.group(2))
        label = _TAG.sub("", member.group(1)).strip() if member else None
        found[match.group(1)] = (date.fromisoformat(instant.group(1)), label)
    return found


def _number(text: str, attrs: dict[str, str]) -> int | None:
    """The fact's value as a whole number of shares, or None if it is not a plain number."""
    cleaned = _TAG.sub("", text).replace(",", "").replace(" ", "")
    if not re.fullmatch(r"\d+(\.\d+)?", cleaned):
        return None
    try:
        value = Decimal(cleaned) * (Decimal(10) ** int(attrs.get("scale", "0") or 0))
    except (InvalidOperation, ValueError):
        return None
    if attrs.get("sign") == "-":
        return None  # a share count is never negative: do not guess what this means
    return int(value)


def cover_share_count(html: str) -> CoverShares | None:
    """The cover-page share count in an inline-XBRL filing, or None if it has none we can read."""
    contexts = _contexts(html)
    total: tuple[date, int] | None = None  # newest count with no class dimension
    per_class: dict[str, tuple[date, int]] = {}  # class -> its newest count
    for match in _FACT.finditer(html):
        attrs = {k.lower(): v for k, v in _ATTR.findall(match.group(1))}
        if attrs.get("name", "").lower() != COVER_TAG.lower():
            continue
        context = contexts.get(attrs.get("contextref", ""))
        value = _number(match.group(2), attrs)
        if context is None or value is None:
            continue
        instant, member = context
        if member is None:
            if total is None or instant >= total[0]:
                total = (instant, value)
        elif member not in per_class or instant >= per_class[member][0]:
            per_class[member] = (instant, value)
    if total is not None:
        return CoverShares(total[1], total[0], {})
    if per_class:
        return CoverShares(
            sum(v for _, v in per_class.values()),
            max(d for d, _ in per_class.values()),
            {member: v for member, (_, v) in per_class.items()},
        )
    return None
