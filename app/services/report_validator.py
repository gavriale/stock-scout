"""The number check for the text Claude writes: every number in it must match a number the code
computed (or the research found and cited), within rounding. Claude never does arithmetic, so a
number that matches nothing is either invented or computed in its head, and both are wrong.

How a match works: the data gives a set of "provided" numbers. A number in the text, written with
d decimals, matches a provided number v when |v - n| is within half a unit of the last digit written
-- so "49.8" matches 49.81 and "50" matches 49.81, but "52" does not. Because text writes the same
quantity in different units, each provided number also stands for itself times 100 and 1/100 (a
fraction and its percent) and times 1000 and 1/1000 (billions and trillions). Signs are ignored
("fell 6.3%" matches -6.26).

Exceptions, which are not data: years, whole numbers up to a small limit (counts and horizons such
as "three of ten years"), assumption IDs (A1, g2: a letter before the digit), and references
("Step 2.3").
"""

import bisect
import re
from dataclasses import dataclass, field
from typing import Any

from app.services.config_models import AiValidatorConfig

# a number not glued to a word or another number: "A1" and "g2" are IDs, not numbers
_NUMBER = re.compile(r"(?<![\w.])[-−]?\$?\d[\d,]*(?:\.\d+)?%?")
_STEP_REF = re.compile(r"(?:step|steps|stage)\s*$", re.IGNORECASE)
_SCALES = (1.0, 100.0, 0.01, 1000.0, 0.001)
_EPS = 1e-9


def _parse(token: str) -> tuple[float, int] | None:
    """(absolute value, decimals written) of a number token."""
    cleaned = token.replace("−", "-").replace("$", "").replace("%", "").replace(",", "")
    cleaned = cleaned.lstrip("-")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    decimals = len(cleaned.split(".")[1]) if "." in cleaned else 0
    return value, decimals


def numbers_in(text: str) -> list[tuple[str, float, int, int]]:
    """(token, absolute value, decimals, start offset) for every number in the text."""
    found = []
    for match in _NUMBER.finditer(text):
        parsed = _parse(match.group())
        if parsed is not None:
            found.append((match.group(), parsed[0], parsed[1], match.start()))
    return found


def collect_provided(values: Any) -> list[float]:
    """Every number inside strings, numbers, lists and dicts: the data the text may draw on."""
    out: list[float] = []

    def walk(node: Any) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, int | float):
            out.append(abs(float(node)))
        elif isinstance(node, str):
            out.extend(v for _, v, _, _ in numbers_in(node))
        elif isinstance(node, dict):
            for key, item in node.items():
                walk(key)
                walk(item)
        elif isinstance(node, list | tuple | set):
            for item in node:
                walk(item)
        elif hasattr(node, "__dict__"):
            walk(vars(node))

    walk(values)
    return out


@dataclass
class NumberChecker:
    provided: list[float]
    config: AiValidatorConfig
    _sorted: list[float] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        candidates = {abs(v) * s for v in self.provided for s in _SCALES if v == v}  # skip NaN
        self._sorted = sorted(candidates)

    def _matches(self, value: float, decimals: int) -> bool:
        tolerance = 0.5 * 10 ** (-decimals) + _EPS
        i = bisect.bisect_left(self._sorted, value - tolerance)
        return i < len(self._sorted) and self._sorted[i] <= value + tolerance

    def unmatched(self, text: str) -> list[str]:
        """The numbers in `text` that match no provided number and are not exempt."""
        bad: list[str] = []
        for token, value, decimals, start in numbers_in(text):
            if _STEP_REF.search(text[max(0, start - 8) : start]):
                continue  # "Step 2.3"
            if decimals == 0 and "%" not in token and "$" not in token:
                if self.config.year_min <= value <= self.config.year_max:
                    continue
                if value <= self.config.free_integer_max:
                    continue
            if not self._matches(value, decimals):
                bad.append(token)
        return bad
