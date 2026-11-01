from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel

from app.config import settings
from app.core.exceptions import LlmNotConfiguredError


def build_model() -> BaseChatModel:
    """The real Claude model, through LangChain's Anthropic adapter.

    This is the one place that knows which model the agent uses. Everything
    else takes a `BaseChatModel`, so tests pass a scripted fake and this
    function is only called by the command line.

    `max_retries` is the Anthropic SDK's own retry (rate limits, 5xx, dropped
    connections, with backoff). Our extra failure handling is for the tools
    and the step limit, not for re-implementing that.
    """
    if not settings.anthropic_api_key:
        raise LlmNotConfiguredError(
            "The agent needs ANTHROPIC_API_KEY (a paid API key, separate from a Claude.ai "
            "or Claude Code subscription). Set it in .env."
        )
    return ChatAnthropic(
        model=settings.agent_model or settings.llm_model,
        api_key=settings.anthropic_api_key,
        max_tokens=settings.agent_model_max_tokens,
        timeout=settings.agent_model_timeout_seconds,
        max_retries=settings.agent_model_max_retries,
    )
