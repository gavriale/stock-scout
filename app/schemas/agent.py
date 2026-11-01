from typing import Any, Literal

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    question: str = Field(
        min_length=3,
        max_length=1000,
        description="A question in plain English, e.g. 'Which Nuclear Energy names pass?'",
    )
    max_steps: int | None = Field(
        default=None,
        ge=1,
        le=15,
        description="Tool rounds allowed before the run is stopped. Defaults to AGENT_MAX_STEPS.",
    )


class ToolCallOut(BaseModel):
    name: str
    args: dict[str, Any]
    ok: bool | None  # None = the model asked for it but the step limit stopped it first


class TraceEventOut(BaseModel):
    seq: int
    seconds: float  # since the run started
    kind: Literal["run", "model", "tool"]
    name: str
    data: dict[str, Any]


class AskResponse(BaseModel):
    status: Literal["ok", "max_steps", "model_error"]
    answer: str
    error: str | None
    run_id: str
    model_calls: int
    input_tokens: int
    output_tokens: int
    tool_calls: list[ToolCallOut]
    trace: list[TraceEventOut]  # every model reply and tool call, in order
