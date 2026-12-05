"""The agent's tools: thin, defensive wrappers around the service's HTTP API.

Each tool does three jobs the model cannot do for itself:
  1. call the service (through StockScoutApi, which owns timeouts and retries),
  2. check the answer has the shape we expect, and shrink it to a size the
     model can use,
  3. turn every failure into an explicit {"ok": false, ...} result, instead of
     an exception or an empty string, so the model is told, in words, that the
     step failed and why.

The model never sees raw HTTP. It sees one JSON object per call.
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.agent.api_client import StockScoutApi, ToolError
from app.agent.trace import Trace

logger = logging.getLogger("stock_scout.agent")

MAX_ITEM_CHARS = 600  # one quoted passage or claim in a compact brief
MAX_ITEMS_PER_SECTION = 14  # newest items come first; 6 hid real content, 10 hid the quarter


# --- input schemas: these become the tool descriptions the model reads -------


class NoInput(BaseModel):
    pass


class ThemeInput(BaseModel):
    theme_slug: str = Field(
        description="Theme slug exactly as returned by list_themes, e.g. 'nuclear-energy'."
    )


class TickerInput(BaseModel):
    ticker: str = Field(description="US stock ticker symbol of a seeded company, e.g. 'LEU'.")


# --- result shaping (pure functions, unit-tested) ----------------------------


def ok_payload(data: dict[str, Any], note: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"ok": True, "data": data}
    if note:
        payload["note"] = note
    return payload


def error_payload(error: ToolError) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {"kind": error.kind, "message": error.message, "retryable": error.retryable},
        "instruction": (
            "This step failed. Tell the user what failed and why. Do not invent the result."
        ),
    }


def require(body: dict[str, Any], key: str, kind: type) -> Any:
    """The service answered with JSON, but is the field we need really there?
    A missing or wrongly typed field is a bad_response, never a silent default.
    """
    value = body.get(key)
    if not isinstance(value, kind):
        raise ToolError("bad_response", f"The service's answer has no usable '{key}'")
    return value


def to_json(payload: dict[str, Any], max_chars: int, list_key: str | None = None) -> str:
    """Serialize a result, shrinking it to `max_chars` if needed by dropping
    items from the end of `payload["data"][list_key]`. Never cuts the JSON text
    itself (that would produce invalid JSON), and never drops silently: the
    result says `truncated` and how many items were `omitted`.
    """
    text = json.dumps(payload, default=str)
    if len(text) <= max_chars or list_key is None:
        return text
    data = payload.get("data", {})
    items = data.get(list_key)
    if not isinstance(items, list):
        return text
    total = len(items)
    while len(text) > max_chars and items:
        del items[len(items) // 2 :]  # keep the first half; the list is already ranked
        data["truncated"] = True
        data["omitted"] = total - len(items)
        text = json.dumps(payload, default=str)
    return text


def compact_brief(body: dict[str, Any]) -> dict[str, Any]:
    """Shrink a brief for the model: keep every section, status and reason,
    cap the number and length of items, and replace each citation object with
    its readable label. Truncation is always marked, never hidden.
    """
    sections = []
    for section in require(body, "sections", list):
        items = []
        for item in section.get("items", [])[:MAX_ITEMS_PER_SECTION]:
            text = str(item.get("text", ""))
            cut = len(text) > MAX_ITEM_CHARS
            items.append(
                {
                    "text": text[:MAX_ITEM_CHARS] + (" ...[cut]" if cut else ""),
                    "cited": [c.get("label", "?") for c in item.get("citations", [])],
                }
            )
        sections.append(
            {
                "title": section.get("title"),
                "status": section.get("status"),
                "reason": section.get("reason"),
                "not_reported": section.get("gaps", []),
                "items": items,
                "omitted_items": max(len(section.get("items", [])) - MAX_ITEMS_PER_SECTION, 0),
            }
        )
    return {
        "ticker": body.get("ticker"),
        "filing": body.get("accession_number"),
        "filing_date": body.get("filing_date"),
        "written_by": body.get("generator"),
        "stored_brief": body.get("cached"),  # True = a stored brief; no model call was made now
        "written_at": body.get("generated_at"),
        "disclaimer": body.get("disclaimer"),
        "data_notice": body.get("data_notice"),  # how current the numbers are
        "sections": sections,
    }


MAX_VALUATION_NOTES = 8
MAX_RESULT_CHARS = 300  # one block's "what it means" in a compact valuation


def compact_valuation(report: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """Shrink a valuation report for the model: the opening's bottom line, each step's result
    lines, a few notes and the sources. The tables and formulas stay out (they are long, and the
    model must not recompute them). `meta` says how old the valuation is and who wrote it."""
    steps = []
    for step in require(report, "steps", list):
        results = []
        for block in step.get("blocks", []):
            line = block.get("headline")
            meaning = str(block.get("what_it_means") or "")
            if line or meaning:
                results.append(
                    {
                        "item": block.get("title"),
                        "result": line,
                        "meaning": meaning[:MAX_RESULT_CHARS]
                        + (" ...[cut]" if len(meaning) > MAX_RESULT_CHARS else ""),
                    }
                )
        steps.append({"step": step.get("title"), "results": results})
    notes = report.get("notes", [])
    return {
        **meta,
        "ticker": report.get("ticker"),
        "company": report.get("company_name"),
        "bottom_line": (report.get("opening") or {}).get("bottom_line"),
        "steps": steps,
        "notes": notes[:MAX_VALUATION_NOTES],
        "omitted_notes": max(len(notes) - MAX_VALUATION_NOTES, 0),
        "sources": report.get("sources", []),
        "disclaimer": (report.get("opening") or {}).get("disclaimer"),
    }


# --- the tools ----------------------------------------------------------------


def build_tools(api: StockScoutApi, trace: Trace, max_chars: int) -> list[BaseTool]:
    """Build the agent's tools around one API client and one trace.

    Closures, not a class, on purpose: each tool is just an async function that
    LangChain wraps. `StructuredTool.from_function(coroutine=...)` plus an
    `args_schema` is how the model learns the tool's name, purpose and arguments.
    """

    def wrap(
        name: str, list_key: str | None = None
    ) -> Callable[[Callable[..., Awaitable[dict[str, Any]]]], Callable[..., Awaitable[str]]]:
        def decorator(
            work: Callable[..., Awaitable[dict[str, Any]]],
        ) -> Callable[..., Awaitable[str]]:
            async def run(**kwargs: Any) -> str:
                started = time.monotonic()
                try:
                    payload = await work(**kwargs)
                except ToolError as error:
                    payload = error_payload(error)
                except Exception as error:  # a bug in our own code: report it, never hide it
                    logger.exception("Tool %s crashed", name)
                    payload = error_payload(ToolError("internal_error", f"{type(error).__name__}"))
                text = to_json(payload, max_chars, list_key)
                trace.record(
                    "tool",
                    name,
                    args=kwargs,
                    ok=payload["ok"],
                    error_kind=None if payload["ok"] else payload["error"]["kind"],
                    seconds=round(time.monotonic() - started, 2),
                    output_chars=len(text),
                )
                return text

            return run

        return decorator

    @wrap("list_themes")
    async def list_themes() -> dict[str, Any]:
        body = await api.get_json("/themes?limit=100")
        items = require(body, "items", list)
        themes = [{"slug": t["slug"], "name": t["name"]} for t in items]
        return ok_payload({"themes": themes}, None if themes else "No themes are seeded.")

    @wrap("screen_theme", list_key="results")
    async def screen_theme(theme_slug: str) -> dict[str, Any]:
        # Not idempotent: a screen appends result rows, so a timeout is not retried.
        body = await api.post_json(f"/themes/{theme_slug}/screen", idempotent=False)
        results = require(body, "results", list)
        ranked = sorted(results, key=lambda r: r.get("score", 0), reverse=True)
        data = {"theme": body.get("theme"), "cutoff": body.get("cutoff"), "results": ranked}
        return ok_payload(data, None if ranked else "The theme has no companies to screen.")

    @wrap("get_company_score")
    async def get_company_score(ticker: str) -> dict[str, Any]:
        body = await api.get_json(f"/companies/{ticker}/score")
        themes = require(body, "themes", list)
        data = {"ticker": body.get("ticker"), "name": body.get("name"), "themes": themes}
        note = None if themes else "Not screened yet. Run screen_theme for its theme first."
        return ok_payload(data, note)

    @wrap("ingest_10k")
    async def ingest_10k(ticker: str) -> dict[str, Any]:
        # Both calls are safe to repeat: a filing is stored once, and the financials call
        # replaces the stored figures with the current ones.
        filing = await api.post_json(f"/companies/{ticker}/filings/ingest", idempotent=True)
        summary: dict[str, Any] = {
            "ticker": filing.get("ticker"),
            "accession_number": filing.get("accession_number"),
            "filing_date": filing.get("filing_date"),
            "already_stored": filing.get("already_ingested"),
            "chunk_count": filing.get("chunk_count"),
            "sections_found": filing.get("sections_found"),
            "sections_missing": filing.get("sections_missing"),
        }
        try:
            fin = await api.post_json(f"/companies/{ticker}/financials/ingest", idempotent=True)
            summary["financials"] = {
                "stored": len(require(fin, "facts", list)),
                "metrics_missing": fin.get("metrics_missing", []),
            }
            return ok_payload(summary)
        except ToolError as error:
            # The filing text is stored and a brief is still possible; its
            # numbers will be missing. Say so instead of failing the whole step.
            summary["financials_error"] = {"kind": error.kind, "message": error.message}
            return ok_payload(
                summary, "10-K stored, but its financial figures could not be fetched."
            )

    @wrap("generate_brief")
    async def generate_brief(ticker: str) -> dict[str, Any]:
        # Not retried after a timeout: with an LLM-written brief that would pay twice.
        body = await api.post_json(f"/companies/{ticker}/brief", idempotent=False)
        return ok_payload(compact_brief(body))

    @wrap("get_valuation")
    async def get_valuation(ticker: str) -> dict[str, Any]:
        """The stored valuation, else build the free arithmetic one (no model call)."""
        try:
            stored = await api.get_json(f"/companies/{ticker}/valuation/latest")
            meta = {
                "from": "stored",
                "stored_at": stored.get("stored_at"),
                "as_of": stored.get("as_of"),
                "written_by_claude": stored.get("ai"),
                "customized": stored.get("customized"),
            }
            return ok_payload(compact_valuation(require(stored, "report", dict), meta))
        except ToolError as error:
            if error.kind != "not_found" or "valuation" not in error.message.lower():
                raise
        # Nothing stored yet: build it now. Arithmetic on SEC and the price only, and the service
        # stores it, so the next question reads it back.
        built = await api.post_json(f"/companies/{ticker}/valuation", idempotent=True)
        meta = {"from": "built now", "as_of": built.get("as_of"), "written_by_claude": False}
        return ok_payload(
            compact_valuation(built, meta), "No valuation was stored, so one was built and saved."
        )

    return [
        StructuredTool.from_function(
            coroutine=list_themes,
            name="list_themes",
            description=(
                "List the investment themes available, with their slugs. Call this first "
                "when the user names a theme, to get its exact slug."
            ),
            args_schema=NoInput,
        ),
        StructuredTool.from_function(
            coroutine=screen_theme,
            name="screen_theme",
            description=(
                "Run the screen for one theme now. Scores every seeded company 0-100 from "
                "its fundamentals and marks each 'active' (passed) or 'rejected', with "
                "reasons. Slow, and it records a new run each time: call it once per "
                "question, and prefer get_company_score when you only need one company."
            ),
            args_schema=ThemeInput,
        ),
        StructuredTool.from_function(
            coroutine=get_company_score,
            name="get_company_score",
            description=(
                "Get one company's latest stored screen result(s): score, active/rejected "
                "status and reasons, per theme. Fast; does not run a screen. An empty "
                "themes list means the company has not been screened."
            ),
            args_schema=TickerInput,
        ),
        StructuredTool.from_function(
            coroutine=ingest_10k,
            name="ingest_10k",
            description=(
                "Download, parse and store a company's latest 10-K and its financial "
                "figures from SEC. Required before generate_brief. Only works for "
                "companies that have a stored valuation (call get_valuation first). "
                "Safe to call again: a stored filing is not downloaded twice."
            ),
            args_schema=TickerInput,
        ),
        StructuredTool.from_function(
            coroutine=get_valuation,
            name="get_valuation",
            description=(
                "Get a company's valuation report: what the market price implies, a DCF "
                "value per share (bear, base, bull), margin of safety, moat, Graham's test. "
                "Returns the newest stored valuation with its date (stored_at, as_of): say how "
                "old it is, because the price moves. If none is stored it builds the "
                "arithmetic-only one (free). Works for any SEC-listed ticker. Having a "
                "valuation is what allows a brief of the company's 10-K. Report what it "
                "says; never recompute or invent a number."
            ),
            args_schema=TickerInput,
        ),
        StructuredTool.from_function(
            coroutine=generate_brief,
            name="generate_brief",
            description=(
                "Build a cited research brief for a company from its stored 10-K: "
                "business summary, revenue drivers, key risks, balance-sheet health, "
                "changes vs. prior year. Needs a stored valuation and ingest_10k to have "
                "run. Every statement carries its citation."
            ),
            args_schema=TickerInput,
        ),
    ]
