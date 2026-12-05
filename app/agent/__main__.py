"""Ask the agent a question from the command line.

    python -m app.agent "What are NVDA's main risks, and does its valuation account for them?"
    python -m app.agent --max-steps 4 "Brief me on LEU"

The API must be running (docker compose up) and .env must hold ANTHROPIC_API_KEY.
The live trace goes to stderr; the answer goes to stdout.

Exit codes: 0 answered, 2 stopped at the step limit, 3 the model failed, 4 not configured.
"""

import argparse
import asyncio
import logging
import sys

from app.agent.api_client import StockScoutApi
from app.agent.model import build_model
from app.agent.runner import run_agent
from app.config import settings
from app.core.exceptions import LlmNotConfiguredError

EXIT_CODES = {"ok": 0, "max_steps": 2, "model_error": 3}


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("question", help="what to ask, in plain English")
    parser.add_argument(
        "--max-steps", type=int, default=None, help="model->tools round trips allowed"
    )
    parser.add_argument(
        "--no-trace-file", action="store_true", help="do not write logs/agent/<run>.jsonl"
    )
    args = parser.parse_args()

    logging.basicConfig(level="INFO", format="%(message)s", stream=sys.stderr)
    try:
        model = build_model()
    except LlmNotConfiguredError as exc:
        print(exc.message, file=sys.stderr)
        return 4

    result = await run_agent(
        args.question,
        model=model,
        api=StockScoutApi(),
        max_steps=args.max_steps,
        trace_dir=None if args.no_trace_file else settings.agent_trace_dir,
    )
    print(result.answer)
    if result.status != "ok":
        print(f"\n[status: {result.status}] {result.error or ''}".rstrip(), file=sys.stderr)
    return EXIT_CODES[result.status]


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
