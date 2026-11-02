"""Keyword ranking (BM25) and rank fusion: the two pieces of hybrid search.

Pure functions, no database and no model, so the same code runs in production and in the tuning
scripts, and a test can feed it three short strings.

Vector search finds passages that MEAN something similar; keyword search finds passages that
CONTAIN the words. Each misses what the other catches, so a section can merge the two rankings.
"""

import math
import re
from collections import Counter

K1 = 1.5  # how quickly repeating a word stops adding score
B = 0.75  # how much a long passage is penalised for being long
RRF_K = 60  # the usual constant in reciprocal rank fusion; it only softens the first ranks


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def bm25_rank(query: str, texts: list[str]) -> list[int]:
    """Positions in `texts` that share a word with `query`, best match first.

    BM25: each query word scores higher the rarer it is across `texts` (a word in every passage
    says nothing) and the more often it appears in the passage (with diminishing returns).
    Passages with no query word are left out, not ranked last.
    """
    docs = [Counter(tokens(t)) for t in texts]
    lengths = [sum(d.values()) for d in docs]
    average = (sum(lengths) / len(lengths)) if lengths else 0.0
    words = set(tokens(query))
    scores: dict[int, float] = {}
    for word in words:
        containing = sum(1 for d in docs if word in d)
        if containing == 0:
            continue
        idf = math.log(1 + (len(docs) - containing + 0.5) / (containing + 0.5))
        for position, d in enumerate(docs):
            count = d.get(word, 0)
            if count == 0:
                continue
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
