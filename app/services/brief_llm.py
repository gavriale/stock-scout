"""Prompt building and reply checking for LLM-written briefs. Pure functions:
the LLM call itself happens in brief_service via an LlmClient.

The contract with the model: it sees numbered sources ([S1], [S2], ...) and
must answer with JSON, every claim naming the sources it rests on. We then
check the reply in code. A claim that cites nothing, or cites an id that was
never offered, is dropped -- we do not repair or keep it.

What this does NOT prove: that a cited source really says what the claim says.
That needs a human (or a second checking step). It only guarantees every
surviving claim points at something real.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.exceptions import UpstreamProviderError
from app.services.brief_sources import Source

SYSTEM_PROMPT = (
    "You write one section of a research brief about a company from its 10-K. "
    "Use ONLY the numbered sources you are given. Never use outside knowledge and never "
    "estimate a number. Every claim must cite the source ids it rests on. If the sources do "
    "not support an answer, return no claims. Reply with JSON only, in exactly this shape: "
    '{"claims": [{"text": "one sentence", "sources": ["S1", "S3"]}]}'
)


@dataclass
class Claim:
    text: str
    source_ids: list[str]


@dataclass
class ParsedClaims:
    claims: list[Claim]
    dropped: int  # claims discarded for missing or unknown citations


def build_user_prompt(title: str, instruction: str, sources: Sequence[Source]) -> str:
    # Each source starts its own line with "[S1]" -- the fake LLM client relies on that.
    listing = "\n\n".join(f"[{s.id}] {s.text}" for s in sources)
    return f"Section: {title}\nTask: {instruction}\n\nSources:\n\n{listing}"


def parse_claims(raw: str, valid_ids: set[str]) -> ParsedClaims:
    """Read the model's JSON reply and keep only well-cited claims.

    Raises UpstreamProviderError when the reply is not the agreed JSON at all
    (garbled output is a provider failure, not something to guess around).
    """
    text = raw.strip()
    # Models often wrap JSON in a ```json fence despite being told not to.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        payload = json.loads(text)
        items = payload["claims"]
        if not isinstance(items, list):
            raise TypeError("claims is not a list")
    except (ValueError, KeyError, TypeError) as exc:
        raise UpstreamProviderError("The LLM reply was not the expected JSON") from exc

    claims: list[Claim] = []
    dropped = 0
    for item in items:
        claim = _valid_claim(item, valid_ids)
        if claim is None:
            dropped += 1
        else:
            claims.append(claim)
    return ParsedClaims(claims=claims, dropped=dropped)


def _valid_claim(item: object, valid_ids: set[str]) -> Claim | None:
    if not isinstance(item, dict):
        return None
    text, ids = item.get("text"), item.get("sources")
    if not isinstance(text, str) or not text.strip():
        return None
    if not isinstance(ids, list) or not ids:
        return None
    if not all(isinstance(i, str) and i in valid_ids for i in ids):
        return None
    return Claim(text=text.strip(), source_ids=list(dict.fromkeys(ids)))
