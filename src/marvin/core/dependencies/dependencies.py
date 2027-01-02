from collections.abc import Iterator
from contextlib import contextmanager

import fastapi
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, OAuth2PasswordBearer
from jwt.exceptions import PyJWTError
from pydantic import UUID4
from sqlalchemy import exc as sa_exc
from sqlalchemy.orm.session import Session
from starlette.concurrency import run_in_threadpool

from marvin.core import root_logger
from marvin.core.config import get_app_settings
from marvin.core.security.security import JWT_ALGORITHM
from marvin.db.db_setup import generate_session
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole, lower_workspace_role
from marvin.repos.all_repositories import get_repositories
from marvin.schemas.user import PrivateUser, TokenData

oauth2_scheme_soft_fail = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)
publishing_bearer_scheme = HTTPBearer(
    scheme_name="PublishingAPIToken",
    description="API client token (marvin_sk_ prefix) for Publishing API access",
)
settings = get_app_settings()
logger = root_logger.get_logger("dependencies")

credentials_exception = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)

_DATABASE_TROUBLE = (sa_exc.OperationalError, sa_exc.InterfaceError, sa_exc.DisconnectionError, sa_exc.TimeoutError, TimeoutError, ConnectionError)
"""What a database that cannot answer right now raises: unreachable or restarting (OperationalError, InterfaceError,
DisconnectionError), every pooled connection already lent out (SQLAlchemy's TimeoutError), a socket that timed out or dropped."""

_RETRY_AFTER_SECONDS = 5


@contextmanager
def _retry_when_database_trouble() -> Iterator[None]:
    """A database that cannot answer is "try again" (503 with Retry-After), never "bad credentials": a worker holding a valid
    token treats a 401 as its token being wrong and abandons the work it has in hand, a 503 it just retries."""
    try:
        yield
    except _DATABASE_TROUBLE as e:
        logger.warning(f"could not check the caller's credentials, the database is not answering: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Credentials can't be checked right now: the database is not answering. Try again shortly.",
            headers={"Retry-After": str(_RETRY_AFTER_SECONDS)},
        ) from e


def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme_soft_fail),
    session=Depends(generate_session),
) -> PrivateUser:
    """
    FastAPI dependency to get the current authenticated user.

    It tries to get the token from the Authorization header or a cookie.

    Sync on purpose: it queries the database, and that wait (for a connection when every pooled one is lent out, up to the
    pool's timeout) must happen in a worker thread, not on the event loop, which the sessions of requests already answered
    need to be closed — a loop blocked here waits on connections only it can free.

    Args:
        request (Request): The FastAPI request object.
        token (str | None, optional): The OAuth2 token. Defaults to Depends(oauth2_scheme_soft_fail).
        session: SQLAlchemy session dependency.

    Raises:
        HTTPException: 401 if the user is not authenticated or the token is invalid; 503 (Retry-After) if the database
            could not be asked.

    Returns:
        PrivateUser: The authenticated user.
    """
    with _retry_when_database_trouble():
        return _user_for_credentials(request, token, session)


def _user_for_credentials(request: Request, token: str | None, session) -> PrivateUser:
    if token is None and settings.AUTH_COOKIE_NAME in request.cookies:
        # Try extract from cookie
        token = request.cookies.get(settings.AUTH_COOKIE_NAME, "")
    else:
        token = token or ""

    # Check if this is an API token (starts with configured user token prefix)
    if token.startswith(settings.SECURITY_TOKEN_PREFIX_USER):
        # This is a long-lived API token, not a JWT
        # Validate it directly using the repository
        # validate_token answers None for a token that is unknown, revoked or disabled: that, and nothing else, is "bad
        # credentials". Anything it raises is ours or the database's, and says so (503 above; a bug is a 500).
        repos = get_repositories(session, group_id=None)
        token_model = repos.api_tokens.validate_token(plaintext_token=token)
        if not token_model:
            raise credentials_exception

        # Update last_used_at is handled by validate_token
        session.commit()
        if token_model.group_id is not None:
            return scoped_view(token_model.user, token_model.group_id, token_model.role_cap)  # its 403 says why: it is not "bad credentials"
        return token_model.user

    try:
        payload = jwt.decode(token, settings.SECRET, algorithms=[JWT_ALGORITHM])
        user_id: str | None = payload.get("sub")
        long_token: str | None = payload.get("long_token")

        if long_token is not None:
            return validate_long_live_token(session, token, payload.get("id"))

        if user_id is None:
            raise credentials_exception

        token_data = TokenData(user_id=user_id)
    except PyJWTError as e:
        raise credentials_exception from e

    repos = get_repositories(session, group_id=None)

    user = repos.users.get_one(token_data.user_id, "id", any_case=False)

    # If we don't commit here, lazy-loads from user relationships will leave some table lock in postgres
    # which can cause quite a bit of pain further down the line
    session.commit()
    if user is None:
        raise credentials_exception
    return user


def session_user(request: Request, token: str | None = Depends(oauth2_scheme_soft_fail), session=Depends(generate_session)):
    """The signed-in user, from a session (the browser's JWT), refusing personal API tokens and long-lived JWTs.

    For what a token must not do with its owner's account: minting a session, approving an app.
    """
    raw = token or request.cookies.get(settings.AUTH_COOKIE_NAME, "") or ""
    refused = HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This needs a signed-in session, not an API token.")
    if raw.startswith(settings.SECURITY_TOKEN_PREFIX_USER):
        raise refused
    try:
        if jwt.decode(raw, settings.SECRET, algorithms=[JWT_ALGORITHM]).get("long_token") is not None:
            raise refused
    except PyJWTError:
        pass  # get_current_user answers 401
    return get_current_user(request, token, session)


def _as_workspace_role(value: str | WorkspaceRole) -> WorkspaceRole:
    """A stored cap as a role. A value that is not a role (never written by the API) is read as the least role, so a bad cap closes
    the token rather than opening it."""
    if isinstance(value, WorkspaceRole):
        return value
    try:
        return WorkspaceRole(value)
    except ValueError:
        return WorkspaceRole.VIEWER


def scoped_view(user, group_id: UUID4, role_cap: str | WorkspaceRole | None = None) -> PrivateUser:
    """The person as a workspace-pinned token sees them: a copy (never the stored row) with that one workspace, no platform-admin
    rights and that workspace as the active one, so every existing check and "current workspace" lookup is already bounded.
    The owner no longer being in the workspace ends the token's access (it is not widened, it just stops working).
    A role cap lowers the person's role in that workspace to the cap when they hold more; it never raises it. Every permission check
    reads the role from this copy, so the cap holds everywhere without touching a route."""
    private = PrivateUser.model_validate(user)
    kept = [m for m in private.workspace_memberships if m.group_id == group_id]
    if not kept:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This token's workspace is no longer one you belong to.")
    if role_cap is not None:
        cap = _as_workspace_role(role_cap)
        kept = [m.model_copy(update={"workspace_role": lower_workspace_role(m.workspace_role, cap)}) for m in kept]
    return private.model_copy(
        update={
            "platform_role": PlatformRole.NONE,
            "admin": False,
            "is_superuser": False,
            "workspace_memberships": kept,
            "group_id": group_id,
            "active_group_id": group_id,
            "token_workspace_id": group_id,
        }
    )


async def forbid_scoped_token(current_user: PrivateUser = Depends(get_current_user)) -> PrivateUser:
    """Routes that manage the person or their tokens: refused to a workspace-pinned token, which could otherwise mint a
    wider one or change the account's active workspace."""
    if getattr(current_user, "token_workspace_id", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A token pinned to one workspace can't manage tokens or the account. Use a global token or sign in.",
        )
    return current_user


async def forbid_scoped_token_writes(request: Request, current_user: PrivateUser = Depends(get_current_user)) -> PrivateUser:
    """Account routes a pinned token may read but not change: its owner's profile, password, push subscriptions, active workspace."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        return await forbid_scoped_token(current_user)
    return current_user


async def get_current_superuser(current_user: PrivateUser = Depends(get_current_user)) -> PrivateUser:
    """
    FastAPI dependency to ensure the current user is a super admin (platform administrator).

    Super admins have platform-level privileges:
    - Can view and manage all workspaces (not scoped to group_id)
    - Can create/edit/delete workspaces
    - Can manage workspace settings for any workspace
    - Can perform platform-level operations

    Only `platform_role` counts: the legacy `admin` and `is_superuser` flags grant nothing.

    Args:
        current_user (PrivateUser): The current authenticated user.

    Raises:
        HTTPException: If the user is not a super admin (403 Forbidden).

    Returns:
        PrivateUser: The super admin user.
    """
    if current_user.platform_role != PlatformRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super admin privileges required. This operation requires platform-level access.",
        )
    return current_user


def require_workspace_role(required_role: WorkspaceRole, allow_platform_admin: bool = True):
    """
    Factory function to create a FastAPI dependency that requires a specific workspace role.

    Creates a dependency that checks if the current user has at least the required role
    in the specified workspace. Platform admins can optionally bypass this check.

    Usage:
        @router.get("/workspace/{workspace_id}/settings")
        async def get_settings(
            workspace_id: UUID4,
            user: PrivateUser = Depends(require_workspace_role(WorkspaceRole.ADMIN))
        ):
            ...

    Args:
        required_role (WorkspaceRole): The minimum role required (OWNER, ADMIN, EDITOR, AUTHOR, VIEWER).
        allow_platform_admin (bool): If True, platform admins bypass role check. Defaults to True.

    Returns:
        Callable: A FastAPI dependency function.
    """

    async def check_workspace_role(
        workspace_id: UUID4 = fastapi.Path(..., description="Workspace ID"),
        current_user: PrivateUser = Depends(get_current_user),
    ) -> PrivateUser:
        """
        Check if user has required role in workspace.

        Args:
            workspace_id: The workspace to check permissions for.
            current_user: The authenticated user.

        Raises:
            HTTPException: 403 if user lacks required role.

        Returns:
            PrivateUser: The authenticated user with verified permissions.
        """
        # Platform admins have access to all workspaces (if allowed)
        if allow_platform_admin and current_user.platform_role == PlatformRole.SUPER_ADMIN:
            return current_user

        # Check workspace role
        if not current_user.has_workspace_role(workspace_id, required_role):
            user_role = current_user.get_workspace_role(workspace_id)
            if user_role is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied. You are not a member of this workspace.",
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Access denied. Required role: {required_role.value}, your role: {user_role.value}",
                )

        return current_user

    return check_workspace_role


def require_workspace_member(allow_platform_admin: bool = True):
    """
    Factory function to create a FastAPI dependency that requires workspace membership.

    Ensures the user is a member of the workspace (any role). Platform admins
    can optionally bypass this check.

    Usage:
        @router.get("/workspace/{workspace_id}/content")
        async def get_content(
            workspace_id: UUID4,
            user: PrivateUser = Depends(require_workspace_member())
        ):
            ...

    Args:
        allow_platform_admin (bool): If True, platform admins bypass check. Defaults to True.

    Returns:
        Callable: A FastAPI dependency function.
    """

    async def check_membership(
        workspace_id: UUID4 = fastapi.Path(..., description="Workspace ID"),
        current_user: PrivateUser = Depends(get_current_user),
    ) -> PrivateUser:
        """
        Check if user is a member of the workspace.

        Args:
            workspace_id: The workspace to check membership for.
            current_user: The authenticated user.

        Raises:
            HTTPException: 403 if user is not a member.

        Returns:
            PrivateUser: The authenticated user.
        """
        # Platform admins have access to all workspaces (if allowed)
        if allow_platform_admin and current_user.platform_role == PlatformRole.SUPER_ADMIN:
            return current_user

        # Check if user has any role in the workspace
        user_role = current_user.get_workspace_role(workspace_id)
        if user_role is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. You are not a member of this workspace.",
            )

        return current_user

    return check_membership


# Convenience dependencies for common workspace roles


def require_workspace_admin(allow_platform_admin: bool = True):
    """Require ADMIN role or higher in workspace. Platform admins can bypass if allowed."""
    return require_workspace_role(WorkspaceRole.ADMIN, allow_platform_admin)


def require_workspace_editor(allow_platform_admin: bool = True):
    """Require EDITOR role or higher in workspace. Platform admins can bypass if allowed."""
    return require_workspace_role(WorkspaceRole.EDITOR, allow_platform_admin)


def validate_long_live_token(session: Session, client_token: str, user_id: str) -> PrivateUser:
    """
    Validates a long-lived API token using bcrypt hash verification.

    Security model (upgraded):
    - Tokens are bcrypt-hashed in database (no plaintext storage)
    - Validates by checking hash against all enabled, non-revoked tokens
    - Updates last_used_at timestamp on successful validation
    - Returns user object for authentication

    Args:
        session (Session): SQLAlchemy session.
        client_token (str): The plaintext token provided by the client (format: marvin_tk_...).
        user_id (str): The user ID from JWT payload.

    Raises:
        HTTPException: 401 if token is invalid, revoked, or not found.

    Returns:
        PrivateUser: The user associated with the valid token.
    """
    from pydantic import UUID4

    repos = get_repositories(session, group_id=None)

    # Use repository's validate_token method which handles hash verification
    # and updates last_used_at
    token_model = repos.api_tokens.validate_token(
        plaintext_token=client_token,
        user_id=UUID4(user_id),  # Scope to claimed user for performance
    )

    if not token_model:
        # Token invalid, revoked, or doesn't belong to user
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API token.")

    # Verify token belongs to the claimed user (defense in depth)
    if str(token_model.user_id) != user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token does not belong to this user.")

    # Return the user associated with the token (as seen from its workspace, if it is pinned to one)
    if token_model.group_id is not None:
        return scoped_view(token_model.user, token_model.group_id, token_model.role_cap)
    return token_model.user


# ===============================================
# Publishing API Dependencies
# ===============================================


async def get_publishing_context(
    workspace_slug: str,
    credentials: fastapi.security.HTTPAuthorizationCredentials = Depends(publishing_bearer_scheme),
    session: Session = Depends(generate_session),
) -> tuple:
    """(api_client, group, permission_checker) of a publishing request; what it checks is in `_publishing_context`.

    The lookups are synchronous database calls, so they run in a worker thread. Made here, on the event loop, a request waiting for a
    free connection stops the whole server (the health probes too) until the pool times out."""
    return await run_in_threadpool(_publishing_context, workspace_slug, credentials, session)


def _publishing_context(workspace_slug: str, credentials: fastapi.security.HTTPAuthorizationCredentials, session: Session) -> tuple:
    """
    Validate API client token for publishing API and return context.

    This dependency:
    1. Validates the API client token from Authorization header
    2. Ensures the token is an API client token (marvin_sk_ prefix)
    3. Verifies the workspace_slug matches the client's workspace
    4. Updates last_used_at timestamp
    5. Creates a PermissionChecker from the client's permissions
    6. Returns (api_client, group, permission_checker) tuple for use in publishing routes

    Args:
        workspace_slug: The workspace slug from URL path
        credentials: HTTPBearer credentials from Authorization header
        session: Database session

    Returns:
        tuple: (api_client model, group model, PermissionChecker instance)

    Raises:
        HTTPException 401: Missing, invalid, or expired token
        HTTPException 403: Workspace mismatch or insufficient permissions
    """
    token = credentials.credentials

    # Check token prefix to ensure it's an API client token
    if not token.startswith(settings.SECURITY_TOKEN_PREFIX_CLIENT):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type. Publishing API requires API client token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Validate token using repository (no group_id scope for initial lookup)
    repos = get_repositories(session, group_id=None)
    api_client = repos.api_clients.validate_token(plaintext_token=token)

    if not api_client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API client token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Get the group and verify workspace slug matches. A renamed workspace's former slug still
    # resolves to it, so a site configured with the old slug keeps working.
    from marvin.services.group.workspace_rename import find_group_by_slug

    group_model = find_group_by_slug(session, workspace_slug)

    if not group_model:
        # Return 404 instead of 403 to not leak workspace existence
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )

    # Verify the client's group matches the requested workspace
    if str(api_client.group_id) != str(group_model.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API client does not have access to this workspace",
        )

    # Create PermissionChecker from API client's permissions
    from marvin.core.permissions import PermissionChecker

    permission_checker = PermissionChecker(api_client.permissions)

    # Note: last_used_at is already updated by validate_token()
    # Return the database model instead of schema so publishing routes can access slug
    return api_client, group_model, permission_checker
