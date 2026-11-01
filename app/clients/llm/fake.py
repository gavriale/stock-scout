import re
from collections.abc import Callable
from json import dumps

from app.clients.llm.base import LlmClient, LlmResult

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

    def __init__(
        self,
        responder: Responder | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        self._responder = responder or _cite_first_source
        self._input_tokens = input_tokens  # reported for every call, to test cost accounting
        self._output_tokens = output_tokens
        self.calls: list[tuple[str, str]] = []  # (system, user) per call, for assertions

    async def complete(self, system: str, user: str) -> LlmResult:
        self.calls.append((system, user))
        return LlmResult(
            text=self._responder(system, user),
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
        )
