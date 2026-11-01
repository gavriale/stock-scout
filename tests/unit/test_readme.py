"""Keeps the README honest: what it names must exist.

Documentation drifts silently (a file is renamed, an endpoint is dropped, and
the README still describes the old world). These tests read the README and
check its concrete claims against the code, so drift fails CI.
"""

import re
from pathlib import Path

from app.main import app

README = Path("README.md").read_text(encoding="utf-8")

# Backticked text that starts with one of these is a path inside the repo.
REPO_PREFIXES = ("app/", "docs/", "config/", "data/", "tests/", "alembic/", ".github/")
REPO_FILES = {
    "README.md",
    "kickoff_prompt.md",
    "requirements.txt",
    "docker-compose.yml",
    ".env.example",
}


def backticked() -> list[str]:
    return re.findall(r"`([^`\n]+)`", README)


def test_every_repo_path_the_readme_names_exists() -> None:
    paths = [
        token
        for token in backticked()
        if (token.startswith(REPO_PREFIXES) or token in REPO_FILES)
        # skip patterns and placeholders such as data/themes/*.yaml or <run>.jsonl
        and not any(ch in token for ch in "*<>{} ")
    ]

    assert paths, "the README should name some files"
    missing = [p for p in paths if not Path(p).exists()]
    assert not missing, f"README names files that do not exist: {missing}"


def test_every_error_class_in_the_readme_exists() -> None:
    exceptions_source = Path("app/core/exceptions.py").read_text(encoding="utf-8")
    names = {t for t in backticked() if re.fullmatch(r"[A-Z]\w+Error", t)}

    assert "UpstreamProviderError" in names
    missing = [n for n in sorted(names) if f"class {n}(" not in exceptions_source]
    assert not missing, f"README names error classes that do not exist: {missing}"


def test_every_endpoint_in_the_readme_table_exists_in_the_app() -> None:
    def shape(path: str) -> str:
        return re.sub(r"\{[^}]*\}", "{}", path)  # {slug} and {theme_slug} are the same route

    served = {
        (method, shape(route.path))  # type: ignore[attr-defined]
        for route in app.routes
        for method in getattr(route, "methods", None) or ()
        if method in {"GET", "POST"}
    }
    # Table rows look like: | `POST /themes/{slug}/screen` | ... |
    documented = {
        (m.group(1), shape(m.group(2).split("?")[0]))
        for m in re.finditer(r"^\| `(GET|POST) (/\S*?)` \|", README, flags=re.MULTILINE)
    }

    assert len(documented) >= 10
    assert (
        documented <= served
    ), f"README lists endpoints the app does not serve: {documented - served}"


def test_the_readme_has_its_mermaid_diagrams() -> None:
    kinds = re.findall(r"```mermaid\n(\w+)", README)

    assert {"flowchart", "sequenceDiagram", "erDiagram"} <= set(kinds)
