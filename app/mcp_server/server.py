"""The Stock Scout MCP server: two read-only tools, one resource, one prompt.

MCP in one line: this process describes what it offers (names, descriptions, argument schemas) and
a client such as Claude Desktop lets the model call it. The model picks a tool from its DESCRIPTION,
so the descriptions below are written for the model, not for us.

  tools      the model calls them to fetch data       list_valuations, get_valuation_report
  resources  the application attaches them as context stockscout://methodology
  prompts    the user picks them (a ready-made request) review_valuation

Nothing here can write, build a valuation or spend money: every call is a GET through `ReadOnlyApi`.

mcp 2.x note: v1's `FastMCP` is called `MCPServer` here (`mcp.server.mcpserver`).
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from app.mcp_server.api import ApiError, ReadOnlyApi
from app.services.report_doc import report_from_dict
from app.services.report_markdown import render_markdown

MAX_REPORT_CHARS = (
    40_000  # a full report is about 33,000 characters; override with MCP_MAX_REPORT_CHARS
)
METHODOLOGY_FILE = Path(__file__).resolve().parents[2] / "config" / "valuation_model.yaml"

# Both tools only read, change nothing and touch only this one API: tell the client so.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

LIST_DESCRIPTION = """List the companies that have a stored valuation report in Stock Scout.

Use this first, to see which tickers have a report and how old each one is. Returns ONE row per
ticker: only the newest stored report of each company, most recently built first. There is no
history of older reports and no report id. Each row has ticker, company_name, built_at (when the
report was stored), as_of (the date of the price it used), age_days (days since built_at),
ai_research_used (a Claude research step wrote part of it) and customized (the owner fixed a price
or assumptions, so it is not the default valuation).

Reports are dated snapshots, not live data: always tell the user the date. Read-only: this never
builds a valuation and costs nothing.

Args: ticker: only this company (case-insensitive); omit for all. limit: at most this many rows
(1 to 50, default 10)."""

GET_DESCRIPTION = """Read the newest stored valuation report for one ticker (the Graham and Buffett
style report: history, DCF, reverse DCF, margin of safety, moat, scenarios).

Use this when the user asks what the valuation of a company says. It returns the report as Markdown
plus its metadata: built_at, as_of (the date of the price it used), age_days, ai_research_used,
customized, truncated. The report is a SNAPSHOT: its price and figures are from as_of, not from
today, so always state built_at and age_days before quoting a number. A very long report is cut at
a size limit; when `truncated` is true the end is missing, and `note` says so.

Read-only: if no report is stored for the ticker this returns an error. It cannot build one, and
you should not suggest the tool can; the owner builds reports in the Stock Scout web page.

Args: ticker: the stock symbol, e.g. NVDA (case-insensitive). Only the newest report can be read."""


def _age_days(built_at: datetime) -> int:
    return (datetime.now(UTC).date() - built_at.astimezone(UTC).date()).days


def _to_tool_error(error: ApiError, what: str) -> ToolError:
    """An API failure as a tool error the model can read. A 404 is rewritten: the API's own message
    says to POST a build, which this server must never suggest or do."""
    if error.kind == "not_found":
        return ToolError(
            f"No stored valuation for {what}. This server is read-only and cannot build one; "
            "the owner builds reports in the Stock Scout web page."
        )
    return ToolError(f"Stock Scout API problem ({error.kind}): {error.message}")


def build_server(api: ReadOnlyApi, max_report_chars: int | None = None) -> MCPServer:
    """Create the server around one API client. Tests pass a client with a fake transport."""
    cap = max_report_chars or int(os.environ.get("MCP_MAX_REPORT_CHARS", MAX_REPORT_CHARS))
    server = MCPServer(
        "stock-scout",
        instructions=(
            "Read-only access to stored Stock Scout valuation reports. Reports are dated "
            "snapshots: always state their date and age. Research leads, not investment advice."
        ),
    )

    @server.tool(description=LIST_DESCRIPTION, annotations=READ_ONLY)
    async def list_valuations(ticker: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        try:
            rows = await api.get_json("/valuations")
        except ApiError as error:
            raise _to_tool_error(error, "the list") from error
        if ticker:
            rows = [r for r in rows if r["ticker"].upper() == ticker.strip().upper()]
        rows = sorted(rows, key=lambda r: r["stored_at"], reverse=True)  # ISO strings sort by time
        return [
            {
                "ticker": r["ticker"],
                "company_name": r["company_name"],
                "built_at": r["stored_at"],
                "as_of": r["as_of"],
                "age_days": _age_days(datetime.fromisoformat(r["stored_at"])),
                "ai_research_used": r["ai"],
                "customized": r["customized"],
            }
            for r in rows[: max(1, min(limit, 50))]
        ]

    @server.tool(description=GET_DESCRIPTION, annotations=READ_ONLY)
    async def get_valuation_report(ticker: str) -> dict[str, Any]:
        symbol = ticker.strip().upper()
        if not symbol.isalnum():  # also keeps "../" and "?x=" out of the URL path
            raise ToolError("ticker must be letters and digits only, for example NVDA.")
        try:
            stored = await api.get_json(f"/companies/{symbol}/valuation/latest")
        except ApiError as error:
            raise _to_tool_error(error, symbol) from error
        # The API returns the report as JSON; render it as the Markdown the web page downloads.
        markdown = render_markdown(report_from_dict(stored["report"]))
        truncated = len(markdown) > cap
        result: dict[str, Any] = {
            "ticker": stored["ticker"],
            "built_at": stored["stored_at"],
            "as_of": stored["as_of"],
            "age_days": _age_days(datetime.fromisoformat(stored["stored_at"])),
            "ai_research_used": stored["ai"],
            "customized": stored["customized"],
            "truncated": truncated,
            "report_markdown": markdown[:cap],
        }
        if truncated:
            result["note"] = (
                f"Report cut at {cap} of {len(markdown)} characters: the end is missing."
            )
        return result

    @server.resource(
        "stockscout://methodology",
        name="valuation-methodology",
        description=(
            "The valuation model's configuration: default assumptions, the ranges outside which "
            "an assumption needs a written reason, and the rules for switching to the "
            "revenue-margin model. Read it to judge whether a report's assumptions are reasonable."
        ),
        mime_type="text/yaml",
    )
    def methodology() -> str:
        return METHODOLOGY_FILE.read_text(encoding="utf-8")

    @server.prompt(description="Review the latest stored valuation of a ticker, without advice.")
    def review_valuation(ticker: str) -> str:
        return (
            f"Review the latest stored Stock Scout valuation of {ticker.upper()}.\n"
            f"1. Call get_valuation_report for {ticker.upper()}. "
            "If there is none, say so and stop.\n"
            "2. First line: the date it was built and its age in days. It is a snapshot; say that "
            "its price is from its as_of date, not from today.\n"
            "3. Summarise the key assumptions (growth, discount rate, terminal multiple and so on) "
            "and the valuation model used. If the report does not say which model, say it is "
            "not stated; do not guess.\n"
            "4. Flag what is missing, estimated or marked unverified, and whether the report was "
            "customized or written without the AI research step.\n"
            "5. Do not give investment advice or a buy/sell view. These are research leads.\n"
            "You may read the stockscout://methodology resource to judge the assumptions."
        )

    return server
