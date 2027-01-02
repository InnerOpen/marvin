"""The remote MCP server's OAuth endpoints (root level, outside /api; 404 while the platform switch is off):

- POST /oauth/register: dynamic client registration (RFC 7591), 10/h per IP.
- GET /oauth/authorize: validate, store the request pending, send the browser to the consent page on the UI host.
- POST /oauth/token: authorization_code (PKCE S256) and refresh_token (rotating).
- POST /oauth/revoke: RFC 7009.

Every rejection is logged at warning (a silent 401 costs hours: BrainMCP). No route sets a cookie.
"""

from __future__ import annotations

import base64
import html
import json
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from marvin.core.root_logger import get_logger
from marvin.db.db_setup import session_context
from marvin.services.mcp_remote import limits
from marvin.services.mcp_remote import oauth as svc
from marvin.services.mcp_remote.policy import issuer

logger = get_logger(__name__)
router = APIRouter()
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _on(request: Request):
    """(issuer, policy) while remote MCP is on; 404 otherwise."""
    from marvin.services.platform_policy import remote_mcp

    policy = remote_mcp()
    issuer_url = issuer(request) if policy.enabled else None
    if not issuer_url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    return issuer_url, policy


def _ip(request: Request) -> str:
    from marvin.services.security.login_throttle import login_client_ip

    return login_client_ip(request)


def _error(e: svc.OAuthError, headers: dict | None = None) -> JSONResponse:
    logger.warning("remote MCP: %s %s", e.error, e.description)
    return JSONResponse(e.body(), status_code=e.status, headers={**NO_STORE, **(headers or {})})


def _limited(e: limits.RateLimited) -> JSONResponse:
    return JSONResponse(
        {"error": "slow_down", "error_description": "Too many requests"}, status_code=429, headers={"Retry-After": str(e.retry_after)}
    )


async def _form(request: Request) -> dict:
    return {k: str(v) for k, v in (await request.form()).items()}


def _basic(request: Request) -> tuple[str, str] | None:
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("basic "):
        return None
    try:
        raw = base64.b64decode(header[6:].strip()).decode()
        client_id, _, secret = raw.partition(":")
        return unquote(client_id), unquote(secret)  # RFC 6749 §2.3.1: form-encoded before base64
    except Exception:  # noqa: BLE001
        raise svc.OAuthError("invalid_client", "malformed Basic credentials", 401) from None


# ── registration ─────────────────────────────────────────────────────────────


@router.post("/oauth/register")
async def register(request: Request) -> Response:
    _issuer, policy = _on(request)
    if not policy.allow_dynamic_registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    ip = _ip(request)
    try:
        limits.check("register", ip)
    except limits.RateLimited as e:
        return _limited(e)
    limits.hit("register", ip)
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return _error(svc.OAuthError("invalid_client_metadata", "the body must be JSON"))
    if not isinstance(body, dict):
        return _error(svc.OAuthError("invalid_client_metadata", "the body must be a JSON object"))

    def register_it() -> dict:
        with session_context() as session:
            return svc.register_client(session, body, ip=ip, extra_redirect_uris=policy.extra_redirect_uris)

    try:
        out = await run_in_threadpool(register_it)  # database calls: in a worker thread, never on the event loop
    except svc.OAuthError as e:
        return _error(e)
    return JSONResponse(out, status_code=201, headers=NO_STORE)


# ── authorize ────────────────────────────────────────────────────────────────


def _error_page(e: svc.OAuthError) -> HTMLResponse:
    logger.warning("remote MCP authorize refused (no redirect): %s %s", e.error, e.description)
    body = (
        "<!doctype html><meta charset='utf-8'><title>Can't connect to Marvin</title>"
        "<body style='font-family:system-ui;max-width:36rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1>Can't connect to Marvin</h1><p>{html.escape(e.description or e.error)}</p>"
        "<p>Start the connection again from your app.</p></body>"
    )
    return HTMLResponse(body, status_code=400, headers={"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"})


@router.get("/oauth/authorize")
def authorize(request: Request) -> Response:
    from marvin.core.config import get_app_settings

    issuer_url, _policy = _on(request)
    ip = _ip(request)
    try:
        limits.check("authorize", ip)
    except limits.RateLimited as e:
        return _limited(e)
    limits.hit("authorize", ip)
    params = dict(request.query_params)
    with session_context() as session:
        try:
            pending = svc.start_authorization(session, params, ip=ip, issuer=issuer_url)
        except svc.AuthorizeError as e:
            if not e.redirect_uri:
                return _error_page(e)
            logger.warning("remote MCP authorize refused: %s %s", e.error, e.description)
            back = svc._with_query(e.redirect_uri, {"error": e.error, "error_description": e.description, "state": e.state, "iss": issuer_url})
            return RedirectResponse(back, status_code=302)
    ui = (get_app_settings().BASE_URL or "").rstrip("/")
    return RedirectResponse(f"{ui}/oauth/consent?req={pending.ref}", status_code=302)


# ── token and revoke ─────────────────────────────────────────────────────────


@router.post("/oauth/token")
async def token(request: Request) -> Response:
    issuer_url, policy = _on(request)
    ip = _ip(request)
    try:
        limits.check("token_failure", ip)
    except limits.RateLimited as e:
        return _limited(e)
    form = await _form(request)
    basic = _basic(request)

    def exchange() -> dict:
        with session_context() as session:
            client = svc.authenticate_client(session, basic=basic, form=form)
            grant_type = form.get("grant_type")
            if grant_type == "authorization_code":
                return svc.exchange_code(session, client, form, policy=policy, issuer=issuer_url)
            if grant_type == "refresh_token":
                return svc.refresh(
                    session,
                    client,
                    form,
                    policy=policy,
                    on_reuse=lambda grant: limits.announce("mcp_token_reuse_detected", session, grant, reason="reuse_detected"),
                )
            raise svc.OAuthError("unsupported_grant_type", "grant_type must be authorization_code or refresh_token")

    try:
        out = await run_in_threadpool(exchange)  # database calls: in a worker thread, never on the event loop
    except svc.OAuthError as e:
        limits.hit("token_failure", ip)
        return _error(e, {"WWW-Authenticate": 'Basic realm="marvin"'} if e.status == 401 else None)
    return JSONResponse(out, headers=NO_STORE)


@router.post("/oauth/revoke")
async def revoke(request: Request) -> Response:
    _on(request)
    form = await _form(request)
    basic = _basic(request)

    def revoke_it() -> svc.OAuthError | None:
        with session_context() as session:
            try:
                client = svc.authenticate_client(session, basic=basic, form=form)
            except svc.OAuthError as e:
                return e
            grant = svc.revoke_token(session, client, form.get("token") or "")
            if grant is not None:
                limits.announce("mcp_connection_revoked", session, grant, reason="client")
        return None

    refused = await run_in_threadpool(revoke_it)  # database calls: in a worker thread, never on the event loop
    if refused is not None:
        return _error(refused, {"WWW-Authenticate": 'Basic realm="marvin"'})
    return Response(status_code=200, headers=NO_STORE)
