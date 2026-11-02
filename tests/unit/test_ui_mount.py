from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_the_built_page_is_served_at_ui_without_an_api_key(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<title>Stock Scout</title>", encoding="utf-8")
    client = TestClient(create_app(ui_dir=tmp_path))

    response = client.get("/ui/")

    assert response.status_code == 200
    assert "Stock Scout" in response.text


def test_the_api_still_requires_its_key_when_the_page_is_served(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("x", encoding="utf-8")
    client = TestClient(create_app(ui_dir=tmp_path))

    assert client.post("/agent/ask", json={"question": "hello"}).status_code in (401, 403)


def test_without_a_built_page_ui_is_simply_not_there(tmp_path: Path) -> None:
    client = TestClient(create_app(ui_dir=tmp_path / "missing"))

    assert client.get("/ui/").status_code == 404
