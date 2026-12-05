from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from tests.unit.agent_fakes import ScriptedChatModel, say, tool_call

from app.agent.api_client import StockScoutApi
from app.config import settings
from app.main import app
from app.routers.agent import get_agent_api, get_agent_model

client = TestClient(app)
AUTH_HEADERS = {"X-API-Key": settings.api_key}


def in_process_api() -> StockScoutApi:
    """The agent's tools call this very app through httpx.ASGITransport: real
    routes, no network, no need for a server on port 8000."""
    return StockScoutApi(
        base_url="http://test",
        api_key=settings.api_key,
        max_retries=0,
        transport=httpx.ASGITransport(app=app),
    )


@pytest.fixture(autouse=True)
def offline_agent() -> Iterator[None]:
    app.dependency_overrides[get_agent_api] = in_process_api
    yield
    app.dependency_overrides.pop(get_agent_api, None)
    app.dependency_overrides.pop(get_agent_model, None)


def script(*items: object) -> None:
    app.dependency_overrides[get_agent_model] = lambda: ScriptedChatModel(script=list(items))


def test_ask_runs_the_agent_and_returns_its_answer_and_steps() -> None:
    script(tool_call("generate_brief", ticker="NOPE"), say("There is no brief."))

    response = client.post(
        "/agent/ask", json={"question": "Brief me on NOPE"}, headers=AUTH_HEADERS
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["answer"] == "There is no brief."
    assert body["tool_calls"] == [
        {"name": "generate_brief", "args": {"ticker": "NOPE"}, "ok": False}
    ]
    assert body["model_calls"] == 2
    assert [(e["kind"], e["name"]) for e in body["trace"]] == [
        ("run", "start"),
        ("model", "reply"),
        ("tool", "generate_brief"),
        ("model", "reply"),
        ("run", "finish"),
    ]
    assert body["run_id"]


def test_a_run_stopped_by_the_step_limit_is_reported_in_the_body_not_as_an_http_error() -> None:
    script(tool_call("generate_brief", ticker="NOPE"))  # the model never stops asking

    response = client.post(
        "/agent/ask", json={"question": "Loop forever", "max_steps": 2}, headers=AUTH_HEADERS
    )

    assert response.status_code == 200
    assert response.json()["status"] == "max_steps"


def test_ask_requires_an_api_key() -> None:
    response = client.post("/agent/ask", json={"question": "Brief me on NOPE"})

    assert response.status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {"question": "hi"},
        {"question": "ok?" * 400},
        {},
        {"question": "fine question", "max_steps": 0},
    ],
)
def test_a_bad_request_is_rejected_before_the_model_is_called(body: dict[str, object]) -> None:
    script(say("should never be reached"))

    response = client.post("/agent/ask", json=body, headers=AUTH_HEADERS)

    assert response.status_code == 422


def test_without_an_anthropic_key_it_says_so_with_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "anthropic_api_key", None)  # use the real model builder

    response = client.post(
        "/agent/ask", json={"question": "Brief me on NOPE"}, headers=AUTH_HEADERS
    )

    assert response.status_code == 503
    assert response.json()["error"]["type"] == "LlmNotConfiguredError"


def test_swagger_offers_one_authorize_button_for_the_api_key() -> None:
    schema = client.get("/openapi.json").json()

    scheme = schema["components"]["securitySchemes"]["APIKeyHeader"]
    assert (scheme["type"], scheme["in"], scheme["name"]) == ("apiKey", "header", "X-API-Key")
    assert "/agent/ask" in schema["paths"]
