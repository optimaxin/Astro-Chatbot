"""The ASGI app must actually start: a lazily-imported module that does not exist (a PR that adds the
import before the file it imports) is invisible to every other test, since nothing else exercises
`lifespan()`. Found 2026-11-30: `app/api/server.py` imported `app.config.verify`, a module merged by a
later PR, and no test caught it until a manual `uvicorn` boot did."""
from __future__ import annotations

import pytest


@pytest.fixture
def started_client(monkeypatch):
    """A real TestClient-driven startup/shutdown cycle (`with` runs `lifespan()`), with the one env
    var `check_session_secret` requires so an otherwise-healthy app does not fail for an unrelated
    reason in a bare test environment."""
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    monkeypatch.setenv("CHAT_SESSION_SECRET", "x" * 32)
    from app.api.server import app

    with fastapi_testclient.TestClient(app) as client:
        yield client


def test_the_app_starts_without_an_import_error(started_client) -> None:
    """If any module `lifespan()` imports is missing, TestClient's `__enter__` raises here —
    this is the one test standing between a dangling import and a crash-on-boot deploy."""
    response = started_client.get("/health")
    assert response.status_code == 200


def test_health_reports_a_body_even_when_nothing_is_configured(started_client) -> None:
    body = started_client.get("/health").json()
    assert body["status"] in ("ok", "degraded")
    assert "llm" in body["dependencies"]
