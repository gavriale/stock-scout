import re
from collections.abc import Callable
from json import dumps

from app.clients.llm.base import LlmClient

Responder = Callable[[str, str], str]


def _cite_first_source(system: str, user: str) -> str:
    """Default fake reply: one claim citing the first source in the prompt,
    or no claims when the prompt lists none (so the fake also behaves
    "honestly" when there is nothing to cite).
    """
    ids = re.findall(r"^\[(S\d+)\]", user, flags=re.MULTILINE)
    if not ids:
        return dumps({"claims": []})
    return dumps({"claims": [{"text": f"Canned summary based on {ids[0]}.", "sources": [ids[0]]}]})


class FakeLlmClient(LlmClient):
    """No network, no key. Tests pass their own `responder` to script exactly
    what the "model" says, including bad output (unknown source ids, garbage)
    to prove the citation checks reject it.
    """

    name = "fake"

    def __init__(self, responder: Responder | None = None) -> None:
        self._responder = responder or _cite_first_source
        self.calls: list[tuple[str, str]] = []  # (system, user) per call, for assertions

    async def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self._responder(system, user)
