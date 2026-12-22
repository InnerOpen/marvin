"""What a site's sign-in routes need: the site's API client (opted in), and, past sign-in, the person's session."""

import ipaddress

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from marvin.core.acting import current_app_account
from marvin.core.dependencies.dependencies import get_publishing_context
from marvin.core.permissions import Permissions
from marvin.db.db_setup import generate_session
from marvin.services.app_users import service
from marvin.services.app_users.tokens import APP_SESSION_HEADER
from marvin.services.security.client_info import UNKNOWN_IP

VISITOR_IP_HEADER = "X-App-Visitor-IP"


async def app_context(context: tuple = Depends(get_publishing_context)) -> tuple:
    """(api_client, workspace, permissions) of a site whose client may drive sign-in. Off unless granted."""
    _client, _group, perms = context
    perms.require_permission(Permissions.APP_SIGNIN, "site sign-in")
    return context


async def app_principal(
    context: tuple = Depends(app_context),
    session: Session = Depends(generate_session),
    app_session: str | None = Header(default=None, alias=APP_SESSION_HEADER),
) -> service.Principal:
    """The signed-in person for this workspace's site. The session travels in its own header, never `Authorization`."""
    _client, group, _perms = context
    settings = service.get_settings(session, group.id)
    if settings is None or not settings.signin_enabled:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in.")  # turning sign-in off ends every sign-in
    principal = service.resolve_session(session, group.id, app_session)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in.")
    if principal.kind == "account":
        # Everything this request sets off (events, workflow runs, AI runs) is for this person. An async dependency runs in the request's own
        # context, and the route handler (run in a thread) is handed a copy of it. A member on the site already has a Marvin user id.
        current_app_account.set(principal.id)
    return principal


def visitor_ip(request: Request) -> str:
    """The visitor's address, as the site's own server reports it in ``X-App-Visitor-IP``.

    The caller of these routes is the site's server, so the connection's address is the same for every visitor: counting failures on it would
    lock one site's whole sign-in after a handful of typos. The header is believed because the call already carries the site's API client
    with the ``app:signin`` permission (nobody else can reach these routes). Missing or not an address: no per-address counting at all, only
    per-email."""
    value = (request.headers.get(VISITOR_IP_HEADER) or "").strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return UNKNOWN_IP
