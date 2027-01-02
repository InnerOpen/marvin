"""What a site's sign-in routes need: the site's API client (opted in), and, past sign-in, the person's session."""

import ipaddress

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPBearer
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from marvin.core.acting import current_app_account
from marvin.core.dependencies.dependencies import get_publishing_context, publishing_bearer_scheme
from marvin.core.permissions import Permissions
from marvin.db.db_setup import generate_session
from marvin.services.app_users import service
from marvin.services.app_users.tokens import APP_SESSION_HEADER
from marvin.services.group.workspace_rename import find_group_by_slug
from marvin.services.platform_policy import site_users
from marvin.services.security.client_info import UNKNOWN_IP, get_client_ip

VISITOR_IP_HEADER = "X-App-Visitor-IP"

# The same routes are also served at /api/app-users-hosted/{workspace_slug}/..., for the sign-in pages Marvin hosts itself. There the caller
# is Marvin's own frontend, not a site's server with an API client, so no client token is asked for; everything else (the person's session,
# the workspace's switch, the throttles) is the same.
HOSTED_PATH = "/api/app-users-hosted/"
_optional_bearer = HTTPBearer(auto_error=False, scheme_name="PublishingAPIToken")


def is_hosted(request: Request) -> bool:
    """Whether this call came in on the hosted prefix: the address STARTS with it, right after the API's own prefix. Nothing a caller can put in
    a workspace slug or a record id further along the address changes that (the first segments are what the router matched on)."""
    return request.url.path.startswith(HOSTED_PATH)


def _hosted_group(session: Session, workspace_slug: str) -> tuple:
    """(workspace, its site settings), or (None, None). Database calls: run in a worker thread, never on the event loop."""
    group = find_group_by_slug(session, workspace_slug)
    return group, (service.get_settings(session, group.id) if group else None)


def _signed_in(session: Session, group_id, app_session: str | None) -> service.Principal:
    """The signed-in person, or a 401. Database calls: run in a worker thread, never on the event loop."""
    settings = service.get_settings(session, group_id)
    if not service.signin_on(settings):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in.")  # turning sign-in off ends every sign-in
    principal = service.resolve_session(session, group_id, app_session)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in.")
    return principal


async def app_context(
    request: Request,
    workspace_slug: str,
    credentials=Depends(_optional_bearer),
    session: Session = Depends(generate_session),
) -> tuple:
    """(api_client, workspace, permissions) of a site whose client may drive sign-in. Off unless granted.

    On the hosted routes there is no client: (None, workspace, None), and a workspace that does not exist or has sign-in off both answer
    the same 404, so the pages say nothing about which workspaces exist."""
    if is_hosted(request):
        group, settings = await run_in_threadpool(_hosted_group, session, workspace_slug)
        if group is None or not service.signin_on(settings) or not site_users().hosted_pages:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sign-in is not available here.")
        return None, group, None
    if credentials is None:
        await publishing_bearer_scheme(request)  # the same refusal as before for a call with no client token
    context = await get_publishing_context(workspace_slug, credentials, session)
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
    principal = await run_in_threadpool(_signed_in, session, group.id, app_session)  # the lookups are database calls: not on the event loop
    if principal.kind == "account":
        # Everything this request sets off (events, workflow runs, AI runs) is for this person. An async dependency runs in the request's own
        # context (so this stays async, with only the lookups in a thread), and the route handler (run in a thread) is handed a copy of it.
        # A member on the site already has a Marvin user id.
        current_app_account.set(principal.id)
    return principal


def visitor_ip(request: Request) -> str:
    """The visitor's address. On the hosted routes: the one the request really came from (Marvin's frontend passes the visitor's on,
    and the API resolves it through its trusted proxies), never a header. Otherwise, as the site's own server reports it in
    ``X-App-Visitor-IP``.

    The caller of these routes is the site's server, so the connection's address is the same for every visitor: counting failures on it would
    lock one site's whole sign-in after a handful of typos. The header is believed because the call already carries the site's API client
    with the ``app:signin`` permission (nobody else can reach these routes). Missing or not an address: no per-address counting at all, only
    per-email."""
    if is_hosted(request):
        return get_client_ip(request)
    value = (request.headers.get(VISITOR_IP_HEADER) or "").strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return UNKNOWN_IP
