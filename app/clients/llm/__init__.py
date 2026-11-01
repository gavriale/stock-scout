from app.clients.llm.base import LlmClient, LlmResult
from app.clients.llm.claude import ClaudeLlmClient
from app.clients.llm.fake import FakeLlmClient
from app.config import settings


def get_llm_client() -> LlmClient | None:
    """FastAPI dependency, same pattern as the other client factories --
    except it may return None: BRIEF_PROVIDER=extractive (the default) means
    "no LLM at all", and the brief service then quotes the filing verbatim.
    Tests swap it with `app.dependency_overrides[get_llm_client] = ...`.
    """
    if settings.brief_provider == "claude":
        return ClaudeLlmClient()
    if settings.brief_provider == "fake":
        return FakeLlmClient()
    return None


__all__ = ["LlmClient", "LlmResult", "get_llm_client"]
