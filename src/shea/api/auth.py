"""Opt-in token authentication for hosted deployments.

SHEA's API was designed for a localhost desktop app and has no built-in
authentication. When the app is hosted (Render, Railway, Fly.io, a VPS, ...)
the public URL would otherwise expose chat, memory, credentials, and
tool-execution routes to anyone who finds it.

Setting the ``SHEA_API_TOKEN`` environment variable switches on a shared-token
gate:

* every ``/api`` request must present the token, either as
  ``Authorization: Bearer <token>`` or via the ``shea_auth`` login cookie;
* the bundled web GUI shows a login overlay that exchanges the token for an
  HTTP-only cookie (see ``gui/web/auth.js``);
* static GUI assets stay reachable (they contain no secrets) and the
  ``/api/auth/*`` endpoints stay open so the login flow can bootstrap.

When ``SHEA_API_TOKEN`` is unset the middleware is a no-op and desktop /
localhost behaviour is unchanged.

The cookie stores only a SHA-256 digest of the token, never the token itself,
so a cookie leak does not reveal the credential.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from http.cookies import CookieError, SimpleCookie
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

AUTH_COOKIE_NAME = "shea_auth"
AUTH_COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days


def configured_token() -> str:
    """Return the configured API token, or "" when auth is disabled."""
    return os.environ.get("SHEA_API_TOKEN", "").strip()


def token_digest(token: str) -> str:
    """Return the SHA-256 hex digest used as the cookie value."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _is_protected_path(path: str) -> bool:
    """Every API route is protected except the auth bootstrap endpoints."""
    return path.startswith("/api/") and not path.startswith("/api/auth/")


def _bearer_token(scope: Scope) -> str:
    value = Headers(scope=scope).get("authorization", "")
    if value[:7].lower() == "bearer ":
        return value[7:].strip()
    return ""


def _cookie_digest(scope: Scope) -> str:
    raw = Headers(scope=scope).get("cookie", "")
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except CookieError:
        return ""
    morsel = jar.get(AUTH_COOKIE_NAME)
    return morsel.value if morsel is not None else ""


def request_is_authorized(scope: Scope, token: str) -> bool:
    """Check the ASGI scope against the configured token.

    Accepts either a matching ``Authorization: Bearer <token>`` header or an
    auth cookie holding the token digest. Both comparisons are
    constant-time.
    """
    if _bearer_token(scope) and hmac.compare_digest(_bearer_token(scope), token):
        return True
    cookie_digest = _cookie_digest(scope)
    return bool(cookie_digest) and hmac.compare_digest(cookie_digest, token_digest(token))


class TokenAuthMiddleware:
    """Pure ASGI middleware enforcing ``SHEA_API_TOKEN`` on ``/api`` routes.

    Implemented against the raw ASGI interface (rather than
    ``BaseHTTPMiddleware``) so long-lived streaming responses such as the
    SSE chat endpoint are never buffered.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        token = configured_token()
        if not token or not _is_protected_path(scope["path"]):
            await self.app(scope, receive, send)
            return

        if request_is_authorized(scope, token):
            await self.app(scope, receive, send)
            return

        response = JSONResponse({"detail": "Not authenticated"}, status_code=401)
        await response(scope, receive, send)


class LoginRequest(BaseModel):
    """Body of ``POST /api/auth/login``."""

    token: Annotated[str, "The shared API token configured via SHEA_API_TOKEN."]


class AuthStatus(BaseModel):
    """Response of ``GET /api/auth/status``."""

    required: bool
    authenticated: bool


router = APIRouter(prefix="/auth", tags=["Auth"])


def _is_authenticated_request(request: Request, token: str) -> bool:
    bearer = request.headers.get("authorization", "")
    if bearer[:7].lower() == "bearer " and hmac.compare_digest(bearer[7:].strip(), token):
        return True
    cookie_digest = request.cookies.get(AUTH_COOKIE_NAME, "")
    return bool(cookie_digest) and hmac.compare_digest(cookie_digest, token_digest(token))


@router.get("/status", response_model=AuthStatus)
async def auth_status(request: Request) -> AuthStatus:
    """Report whether auth is required and whether this request passed it."""
    token = configured_token()
    if not token:
        return AuthStatus(required=False, authenticated=False)
    return AuthStatus(
        required=True,
        authenticated=_is_authenticated_request(request, token),
    )


@router.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, str]:
    """Exchange the shared token for an HTTP-only auth cookie."""
    token = configured_token()
    if not token:
        # Auth is disabled: nothing to log in to, report success so the GUI
        # does not show a login screen on a server without SHEA_API_TOKEN.
        return {"status": "ok"}
    if not hmac.compare_digest(payload.token, token):
        raise HTTPException(status_code=401, detail="Invalid token")
    response.set_cookie(
        AUTH_COOKIE_NAME,
        token_digest(token),
        max_age=AUTH_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return {"status": "ok"}


@router.post("/logout")
async def logout(response: Response) -> dict[str, str]:
    """Clear the auth cookie."""
    response.delete_cookie(AUTH_COOKIE_NAME)
    return {"status": "ok"}
