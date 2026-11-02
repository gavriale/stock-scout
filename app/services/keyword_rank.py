"""Keyword ranking (BM25) and rank fusion: the two pieces of hybrid search.

Pure functions, no database and no model, so the same code runs in production and in the tuning
scripts, and a test can feed it three short strings.

Vector search finds passages that MEAN something similar; keyword search finds passages that
CONTAIN the words. Each misses what the other catches, so a section can merge the two rankings
or, where the answer is worded predictably, use the keyword ranking alone.
"""

import math
import re

K1 = 1.5  # how quickly repeating a term stops adding score
B = 0.75  # how much a long passage is penalised for being long
RRF_K = 60  # the usual constant in reciprocal rank fusion; it only softens the first ranks


def tokens(text: str, fold_plurals: bool = False) -> list[str]:
    """Lower-case words. `fold_plurals` makes "revenues" and "revenue" the same word by cutting a
    trailing "s" (crude, but the same cut is applied to passages and terms, so they still agree)."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    if fold_plurals:
        words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]
    return words


def bm25_rank(terms: list[str], texts: list[str], fold_plurals: bool = False) -> list[int]:
    """Positions in `texts` that contain at least one of `terms`, best match first.

    A term is a word ("revenue") or a phrase ("revenue increased"); a phrase counts only where its
    words appear next to each other, in order. BM25: each term scores higher the rarer it is
    across `texts` (a term in every passage says nothing) and the more often it appears in the
    passage (with diminishing returns). Passages with no term are left out, not ranked last.
    """
    # Pad with spaces so " revenue increased " cannot match inside "cost of revenue increased"'s
    # neighbours by accident, and so a term at the very start or end still has its two spaces.
    padded = [" " + " ".join(tokens(t, fold_plurals)) + " " for t in texts]
    lengths = [p.count(" ") - 1 for p in padded]
    average = (sum(lengths) / len(lengths)) if lengths else 0.0
    scores: dict[int, float] = {}
    for term in {" " + " ".join(tokens(t, fold_plurals)) + " " for t in terms}:
        if term.strip() == "":
            continue
        counts = [p.count(term) for p in padded]
        containing = sum(1 for c in counts if c)
        if containing == 0:
            continue
        idf = math.log(1 + (len(padded) - containing + 0.5) / (containing + 0.5))
        for position, count in enumerate(counts):
            if count:
                norm = count + K1 * (1 - B + B * lengths[position] / average)
                scores[position] = scores.get(position, 0.0) + idf * count * (K1 + 1) / norm
    return sorted(scores, key=lambda p: scores[p], reverse=True)


def fuse(rankings: list[list[int]]) -> list[int]:
    """Reciprocal rank fusion: score = sum of 1/(RRF_K + rank) over the rankings.

    A passage that ranks well in EITHER list rises; one that ranks well in both rises most.
    Only ranks are used, so scores from different scales (cosine vs. BM25) need no conversion.
    """
    score: dict[int, float] = {}
    for order in rankings:
        for rank, position in enumerate(order, start=1):
            score[position] = score.get(position, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(score, key=lambda p: score[p], reverse=True)
