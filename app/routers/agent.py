from fastapi import APIRouter, Depends
from langchain_core.language_models import BaseChatModel

from app.agent.api_client import StockScoutApi
from app.agent.model import build_model
from app.agent.runner import run_agent
from app.config import settings
from app.core.security import require_api_key
from app.schemas.agent import AskRequest, AskResponse, ToolCallOut, TraceEventOut

router = APIRouter(prefix="/agent", tags=["agent"], dependencies=[Depends(require_api_key)])


def get_agent_model() -> BaseChatModel:
    """FastAPI dependency for the agent's model, so tests can swap in a scripted
    one with `app.dependency_overrides`. Raises LlmNotConfiguredError (a 503)
    when ANTHROPIC_API_KEY is missing.
    """
    return build_model()


def get_agent_api() -> StockScoutApi:
    """The HTTP client the agent's tools use. It calls this same service over
    HTTP (AGENT_API_BASE_URL), exactly as the command-line agent does, so a tool
    can time out or fail like any other client's.
    """
    return StockScoutApi()


@router.post("/ask")
async def ask_agent(
    body: AskRequest,
    model: BaseChatModel = Depends(get_agent_model),
    api: StockScoutApi = Depends(get_agent_api),
) -> AskResponse:
    """Ask the agent a question. It decides which tools to call (read the stored
    valuation, generate a brief of the stored 10-K), reads the results, and answers. The
    response includes every step it took.

    This can take a while (each tool call is a real request) and costs tokens
    on every call. It can also write: `get_valuation` builds and stores the free valuation
    when none is stored. HTTP 200 means the run finished; read `status` for how:
    `ok`, `max_steps` (stopped at the step limit) or `model_error`.
    """
    result = await run_agent(
        body.question,
        model=model,
        api=api,
        max_steps=body.max_steps,
        trace_dir=settings.agent_trace_dir,
    )
    return AskResponse(
        status=result.status,
        answer=result.answer,
        error=result.error,
        run_id=result.trace.run_id,
        model_calls=result.model_calls,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        tool_calls=[ToolCallOut(name=c.name, args=c.args, ok=c.ok) for c in result.tool_calls],
        trace=[
            TraceEventOut(
                seq=e.seq,
                seconds=e.elapsed,
                kind=e.kind,
                name=e.name,
                data=e.data,
            )
            for e in result.trace.events
        ],
    )
