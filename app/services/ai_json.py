"""Read the JSON object a model wrote, tolerating the prose or code fence it may put around it."""

import json
from typing import Any


def extract_json(text: str) -> dict[str, Any]:
    """The first top-level JSON object in `text`. Raises ValueError if there is none."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("the reply is JSON, but not an object")
    return value
