"""Tests for the opt-in token auth layer (``shea.api.auth``).

Uses TestClient without a context manager so the lifespan (and the full
runtime build) does not run; auth is enforced by middleware and the auth
routes, none of which touch ``app.state.runtime``.
"""
from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from shea.api.auth import AUTH_COOKIE_NAME, token_digest
from shea.api.server import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_auth_disabled_by_default(client: TestClient) -> None:
    status = client.get("/api/auth/status").json()
    assert status == {"required": False, "authenticated": False}
    # The API is open when SHEA_API_TOKEN is unset (desktop behaviour).
    assert client.get("/api/consent/status").status_code == 200


def test_enabled_token_blocks_unauthenticated_requests(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_API_TOKEN", "s3cret-token")

    assert client.get("/api/consent/status").status_code == 401

    status = client.get("/api/auth/status").json()
    assert status == {"required": True, "authenticated": False}

    # Auth bootstrap endpoints stay open.
    assert client.get("/api/auth/status").status_code == 200


def test_bearer_token_grants_access(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_API_TOKEN", "s3cret-token")
    headers = {"Authorization": "Bearer s3cret-token"}

    assert client.get("/api/consent/status", headers=headers).status_code == 200

    wrong = {"Authorization": "Bearer not-the-token"}
    assert client.get("/api/consent/status", headers=wrong).status_code == 401


def test_static_gui_is_not_blocked_by_auth(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_API_TOKEN", "s3cret-token")
    # The GUI shell contains no secrets; only /api routes are protected.
    assert client.get("/").status_code == 200


def test_login_sets_digest_cookie_not_raw_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_API_TOKEN", "s3cret-token")

    rejected = client.post("/api/auth/login", json={"token": "wrong"})
    assert rejected.status_code == 401

    accepted = client.post("/api/auth/login", json={"token": "s3cret-token"})
    assert accepted.status_code == 200
    cookie_value = accepted.cookies[AUTH_COOKIE_NAME]
    assert cookie_value == token_digest("s3cret-token")
    assert cookie_value != "s3cret-token"
    assert len(cookie_value) == len(hashlib.sha256(b"").hexdigest())

    # The cookie authenticates subsequent requests.
    status = client.get("/api/auth/status").json()
    assert status == {"required": True, "authenticated": True}
    assert client.get("/api/consent/status").status_code == 200


def test_logout_clears_cookie(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_API_TOKEN", "s3cret-token")
    client.post("/api/auth/login", json={"token": "s3cret-token"})
    assert client.get("/api/auth/status").json()["authenticated"] is True

    client.post("/api/auth/logout")

    status = client.get("/api/auth/status").json()
    assert status == {"required": True, "authenticated": False}
    assert client.get("/api/consent/status").status_code == 401


def test_healthz_is_never_blocked_by_auth(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The liveness probe must stay reachable for platform health checks."""
    monkeypatch.setenv("SHEA_API_TOKEN", "s3cret-token")
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
