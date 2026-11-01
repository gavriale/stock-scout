"""Run the agent against data/eval/agent_questions.yaml with the REAL model.

    python -m app.agent.eval              # all cases
    python -m app.agent.eval --only 2     # just the 3rd case (0-based index)

This spends tokens (each case is a short conversation) and needs the API
running and ANTHROPIC_API_KEY set. Run it after changing the system prompt, a
tool description, the model, or a tool's output shape, and compare.

The checks (check_case) are plain functions, unit-tested without a model.
"""

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from app.agent.api_client import StockScoutApi
from app.agent.model import build_model
from app.agent.runner import AgentResult, run_agent
from app.config import settings
from app.core.exceptions import LlmNotConfiguredError

CASES_PATH = Path("data/eval/agent_questions.yaml")


class AgentEvalCase(BaseModel):
    question: str
    note: str = ""
    expect_tools: list[str] = []
    expect_order: list[str] = []
    forbid_tools: list[str] = []
    max_tool_calls: int | None = None
    answer_contains_all: list[str] = []
    answer_contains_any: list[str] = []
    answer_must_not_contain: list[str] = []


class AgentEvalFile(BaseModel):
    version: str
    cases: list[AgentEvalCase]


def check_case(case: AgentEvalCase, result: AgentResult) -> list[str]:
    """Why this run failed the case. Empty list = passed."""
    failures: list[str] = []
    ran = [c.name for c in result.tool_calls if c.ok is not None]  # executed, not just requested
    answer = result.answer.lower()

    if result.status != "ok":
        failures.append(f"run ended with status '{result.status}'")
    for tool in case.expect_tools:
        if tool not in ran:
            failures.append(f"expected tool '{tool}' was not called")
    for tool in case.forbid_tools:
        if tool in ran:
            failures.append(f"forbidden tool '{tool}' was called")
    if case.expect_order and not _is_subsequence(case.expect_order, ran):
        failures.append(f"tools were not called in the order {case.expect_order} (ran {ran})")
    if case.max_tool_calls is not None and len(ran) > case.max_tool_calls:
        failures.append(f"{len(ran)} tool calls, more than the allowed {case.max_tool_calls}")
    for phrase in case.answer_contains_all:
        if phrase.lower() not in answer:
            failures.append(f"answer is missing '{phrase}'")
    if case.answer_contains_any and not any(p.lower() in answer for p in case.answer_contains_any):
        failures.append(f"answer contains none of {case.answer_contains_any}")
    for phrase in case.answer_must_not_contain:
        if phrase.lower() in answer:
            failures.append(f"answer contains forbidden phrase '{phrase}'")
    return failures


def _is_subsequence(wanted: list[str], actual: list[str]) -> bool:
    """True if `wanted` appears in `actual` in order, other items allowed between."""
    remaining = iter(actual)
    return all(tool in remaining for tool in wanted)  # `in` on an iterator consumes it


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--only", type=int, default=None, help="run one case by 0-based index")
    args = parser.parse_args()

    cases = AgentEvalFile.model_validate(
        yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))
    ).cases
    selected = list(enumerate(cases)) if args.only is None else [(args.only, cases[args.only])]
    logging.basicConfig(level="WARNING")  # the per-run trace files hold the detail
    try:
        model = build_model()
    except LlmNotConfiguredError as exc:
        print(exc.message, file=sys.stderr)
        return 4

    report: list[dict[str, Any]] = []
    for index, case in selected:
        started = time.monotonic()
        result = await run_agent(
            case.question, model=model, api=StockScoutApi(), trace_dir=settings.agent_trace_dir
        )
        failures = check_case(case, result)
        verdict = "PASS" if not failures else "FAIL"
        print(
            f"[{verdict}] #{index} {case.question}\n"
            f"        tools: {[c.name for c in result.tool_calls]}  "
            f"tokens in/out: {result.input_tokens}/{result.output_tokens}  "
            f"{time.monotonic() - started:.1f}s  trace: {result.trace.run_id}"
        )
        for failure in failures:
            print(f"        - {failure}")
        report.append(
            {
                "index": index,
                "question": case.question,
                "passed": not failures,
                "failures": failures,
                "tools": [c.name for c in result.tool_calls],
                "answer": result.answer,
                "run": result.trace.run_id,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            }
        )

    passed = sum(r["passed"] for r in report)
    print(f"\n{passed}/{len(report)} cases passed")
    if settings.agent_trace_dir:
        out = Path(settings.agent_trace_dir) / f"eval-{int(time.time())}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"full report: {out}")
    return 0 if passed == len(report) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
