import asyncio
import json
from typing import Any

import httpx
import pytest

from app.agent.api_client import StockScoutApi, ToolError
from app.agent.tools import (
    MAX_ITEM_CHARS,
    MAX_ITEMS_PER_SECTION,
    build_tools,
    compact_brief,
    to_json,
)
from app.agent.trace import Trace


def make_tools(handler: Any, max_chars: int = 12000) -> tuple[dict[str, Any], Trace]:
    async def no_sleep(seconds: float) -> None:
        return None

    api = StockScoutApi(
        base_url="http://test",
        api_key="k",
        max_retries=0,
        transport=httpx.MockTransport(handler),
        sleep=no_sleep,
    )
    trace = Trace("test")
    return {t.name: t for t in build_tools(api, trace, max_chars)}, trace


def call(tools: dict[str, Any], name: str, **args: Any) -> dict[str, Any]:
    text = asyncio.run(tools[name].ainvoke(args))
    result: dict[str, Any] = json.loads(text)
    return result


# --- pure helpers -----------------------------------------------------------


def test_to_json_leaves_small_results_alone() -> None:
    payload = {"ok": True, "data": {"results": [1, 2, 3]}}

    assert json.loads(to_json(payload, 1000, "results")) == payload


def test_to_json_drops_items_and_says_so_instead_of_cutting_the_json() -> None:
    payload = {"ok": True, "data": {"results": [{"row": "x" * 100} for _ in range(20)]}}

    text = to_json(payload, 700, "results")

    parsed = json.loads(text)  # still valid JSON
    assert len(text) <= 700
    assert parsed["data"]["truncated"] is True
    assert parsed["data"]["omitted"] == 20 - len(parsed["data"]["results"])
    assert 0 < len(parsed["data"]["results"]) < 20


def test_compact_brief_marks_every_cut() -> None:
    long_text = "a" * (MAX_ITEM_CHARS + 50)
    body = {
        "ticker": "LEU",
        "accession_number": "0001-26-1",
        "disclaimer": "Research lead only.",
        "sections": [
            {
                "title": "Key risks",
                "status": "supported",
                "reason": None,
                "gaps": ["Debt"],
                "items": [
                    {"text": long_text, "citations": [{"label": "Item 1A, chunk 3"}]},
                    *[{"text": f"item {i}", "citations": []} for i in range(MAX_ITEMS_PER_SECTION)],
                ],
            }
        ],
    }

    section = compact_brief(body)["sections"][0]

    assert section["items"][0]["text"].endswith(" ...[cut]")
    assert section["items"][0]["cited"] == ["Item 1A, chunk 3"]  # a label, not the whole object
    assert len(section["items"]) == MAX_ITEMS_PER_SECTION
    assert section["omitted_items"] == 1
    assert section["not_reported"] == ["Debt"]
    assert compact_brief(body)["disclaimer"] == "Research lead only."


def test_compact_brief_passes_on_how_current_the_numbers_are() -> None:
    body = {"sections": [], "data_notice": "Figures are annual, for the year ended 2025-12-31."}

    assert compact_brief(body)["data_notice"] == body["data_notice"]


def test_compact_brief_tells_the_model_when_the_brief_was_stored() -> None:
    body = {"sections": [], "cached": True, "generated_at": "2026-11-01T12:00:00Z"}

    compact = compact_brief(body)

    assert compact["stored_brief"] is True
    assert compact["written_at"] == "2026-11-01T12:00:00Z"


def test_compact_brief_rejects_an_answer_without_sections() -> None:
    with pytest.raises(ToolError) as caught:
        compact_brief({"ticker": "LEU"})

    assert caught.value.kind == "bad_response"


# --- the tools over a fake service -------------------------------------------


def test_list_themes_returns_slugs_and_names_only() -> None:
    page = {
        "items": [{"id": 1, "slug": "space", "name": "Space"}],
        "total": 1,
        "limit": 100,
        "offset": 0,
    }
    tools, _ = make_tools(lambda request: httpx.Response(200, json=page))

    result = call(tools, "list_themes")

    assert result == {"ok": True, "data": {"themes": [{"slug": "space", "name": "Space"}]}}


def test_screen_theme_ranks_by_score_highest_first() -> None:
    body = {
        "theme": "Space",
        "cutoff": 50,
        "results": [
            {"ticker": "LOW", "score": 20, "status": "rejected"},
            {"ticker": "HIGH", "score": 80, "status": "active"},
        ],
    }
    tools, _ = make_tools(lambda request: httpx.Response(200, json=body))

    result = call(tools, "screen_theme", theme_slug="space")

    assert [r["ticker"] for r in result["data"]["results"]] == ["HIGH", "LOW"]


def test_an_empty_result_is_explained_not_returned_blank() -> None:
    tools, _ = make_tools(
        lambda request: httpx.Response(200, json={"theme": "X", "cutoff": 50, "results": []})
    )

    result = call(tools, "screen_theme", theme_slug="x")

    assert result["ok"] is True
    assert "no companies" in result["note"]


def test_a_company_never_screened_says_so() -> None:
    body = {"ticker": "LEU", "name": "Centrus", "themes": []}
    tools, _ = make_tools(lambda request: httpx.Response(200, json=body))

    result = call(tools, "get_company_score", ticker="LEU")

    assert result["ok"] is True
    assert "Not screened yet" in result["note"]


def test_a_service_error_becomes_an_explicit_failed_result() -> None:
    error = {"error": {"type": "CompanyNotActiveError", "message": "LEU is not 'active'"}}
    tools, _ = make_tools(lambda request: httpx.Response(409, json=error))

    result = call(tools, "ingest_10k", ticker="LEU")

    assert result["ok"] is False
    assert result["error"]["kind"] == "conflict"
    assert "not 'active'" in result["error"]["message"]
    assert "Do not invent" in result["instruction"]


def test_ingest_reports_partial_success_when_only_the_financials_fail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/filings/ingest"):
            return httpx.Response(
                200,
                json={
                    "ticker": "LEU",
                    "accession_number": "A-1",
                    "already_ingested": False,
                    "chunk_count": 9,
                },
            )
        return httpx.Response(
            502, json={"error": {"type": "UpstreamProviderError", "message": "SEC down"}}
        )

    tools, _ = make_tools(handler)

    result = call(tools, "ingest_10k", ticker="LEU")

    assert result["ok"] is True
    assert result["data"]["accession_number"] == "A-1"
    assert result["data"]["financials_error"]["kind"] == "upstream"
    assert "could not be fetched" in result["note"]


def test_a_garbled_service_answer_is_reported_not_passed_on() -> None:
    tools, _ = make_tools(lambda request: httpx.Response(200, text="<html>oops</html>"))

    result = call(tools, "get_company_score", ticker="LEU")

    assert result["ok"] is False
    assert result["error"]["kind"] == "bad_response"


def test_an_answer_missing_a_required_field_is_a_bad_response() -> None:
    tools, _ = make_tools(lambda request: httpx.Response(200, json={"theme": "X"}))  # no "results"

    result = call(tools, "screen_theme", theme_slug="x")

    assert result["ok"] is False
    assert result["error"]["kind"] == "bad_response"


def test_a_bug_inside_a_tool_is_reported_as_internal_error_and_traced() -> None:
    tools, trace = make_tools(lambda request: httpx.Response(200, json={"themes": []}))
    # "slug" is missing from the items, which our own code does not expect.
    bad_page = {"items": [{"name": "no slug here"}]}
    tools, trace = make_tools(lambda request: httpx.Response(200, json=bad_page))

    result = call(tools, "list_themes")

    assert result["ok"] is False
    assert result["error"]["kind"] == "internal_error"
    assert trace.events[-1].data["error_kind"] == "internal_error"


def test_every_tool_call_is_traced_with_its_arguments() -> None:
    body = {"ticker": "LEU", "name": "Centrus", "themes": [{"theme_slug": "nuclear-energy"}]}
    tools, trace = make_tools(lambda request: httpx.Response(200, json=body))

    call(tools, "get_company_score", ticker="LEU")

    event = trace.events[-1]
    assert (event.kind, event.name) == ("tool", "get_company_score")
    assert event.data["args"] == {"ticker": "LEU"}
    assert event.data["ok"] is True
    assert event.data["output_chars"] > 0


def test_a_large_screen_is_shrunk_to_the_output_limit_and_says_so() -> None:
    results = [
        {"ticker": f"T{i}", "score": 100 - i, "status": "active", "reasons": ["r" * 80]}
        for i in range(60)
    ]
    tools, _ = make_tools(
        lambda request: httpx.Response(200, json={"theme": "X", "cutoff": 50, "results": results}),
        max_chars=2000,
    )

    result = call(tools, "screen_theme", theme_slug="x")

    assert result["data"]["truncated"] is True
    assert result["data"]["omitted"] > 0
    assert result["data"]["results"][0]["ticker"] == "T0"  # the best-ranked are kept


# --- get_valuation ------------------------------------------------------------

REPORT = {
    "ticker": "LEU",
    "company_name": "Centrus",
    "opening": {
        "bottom_line": "At $100, Centrus is worth $2 billion.",
        "disclaimer": "Not advice.",
    },
    "steps": [
        {
            "title": "Step 4: DCF",
            "blocks": [
                {"title": "DCF", "headline": "$49.81 per share", "what_it_means": "x" * 400},
                {"title": "Empty", "headline": None, "what_it_means": None},
            ],
        }
    ],
    "notes": [f"note {i}" for i in range(12)],
    "sources": ["SEC EDGAR"],
}


def test_get_valuation_reads_the_stored_one_and_shrinks_it() -> None:
    stored = {
        "stored_at": "2026-12-04T10:00:00Z",
        "as_of": "2026-12-04",
        "ai": True,
        "customized": False,
        "report": REPORT,
    }
    tools, _ = make_tools(lambda request: httpx.Response(200, json=stored))

    result = call(tools, "get_valuation", ticker="LEU")

    data = result["data"]
    assert result["ok"] and data["from"] == "stored" and data["as_of"] == "2026-12-04"
    assert data["written_by_claude"] is True and data["bottom_line"].startswith("At $100")
    assert data["steps"][0]["results"][0]["result"] == "$49.81 per share"
    assert len(data["steps"][0]["results"]) == 1  # a block with nothing to say is left out
    assert data["steps"][0]["results"][0]["meaning"].endswith("...[cut]")
    assert len(data["notes"]) == 8 and data["omitted_notes"] == 4  # cut, and said so


def test_get_valuation_builds_the_free_one_when_none_is_stored() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        if request.method == "GET":
            message = "No valuation has been built for LEU yet: POST first."
            return httpx.Response(404, json={"error": {"message": message}})
        return httpx.Response(200, json={**REPORT, "as_of": "2026-12-04"})

    tools, _ = make_tools(handler)

    result = call(tools, "get_valuation", ticker="LEU")

    assert seen == ["GET /companies/LEU/valuation/latest", "POST /companies/LEU/valuation"]
    assert result["ok"] and result["data"]["from"] == "built now"
    assert result["data"]["written_by_claude"] is False and "built and saved" in result["note"]


def test_get_valuation_does_not_hide_an_unrelated_not_found() -> None:
    tools, _ = make_tools(
        lambda request: httpx.Response(404, json={"error": {"message": "Unknown ticker 'ZZZ'."}})
    )

    result = call(tools, "get_valuation", ticker="ZZZ")

    assert result["ok"] is False and result["error"]["kind"] == "not_found"
