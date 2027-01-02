"""Site sign-in: invitations, accounts, sessions and password reset for a workspace's frontend.

Who may sign in to a workspace's site:
- an existing Marvin user who is a **member of that workspace** (any role), with their own password. Only a membership of
  this workspace counts: not a platform super admin's reach, not a membership elsewhere;
- a frontend-only ``AppAccounts`` person of that workspace.

Either gets an opaque session (``tokens.py``) that only ``/api/app-users`` accepts. Every failure to sign in is the same answer,
so nothing tells a caller which emails exist, which are staff, or which are disabled.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from marvin.core.config import get_app_settings
from marvin.core.permissions import Permissions
from marvin.core.security.security import hash_password, verify_password
from marvin.db.models.app_users import AppAccounts, AppAccountTokens, AppHandoffCodes, AppInvites, AppSessions, AppWorkspaceSettings
from marvin.db.models.app_users.app_users import ACCOUNT_STATUS_ACTIVE, ACCOUNT_STATUS_DISABLED
from marvin.db.models.platform.api_clients import APIClients
from marvin.db.models.users.users import AuthMethod, Users
from marvin.services.platform_policy import security, site_users
from marvin.services.security.client_info import UNKNOWN_IP

from . import mailer
from .tokens import hash_token, new_link_token, new_session_token

MAX_PASSWORD_BYTES = 72  # all bcrypt reads
TOUCH_MINUTES = 5
_EMAIL = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")  # labels cannot hold a dot, so there is one way to match (linear time)
_BAD_SIGN_IN = "Incorrect email or password."


@dataclass
class Principal:
    """Who a frontend session is: an account of the site, or a member of the workspace using their own login."""

    kind: str  # "account" | "user"
    session_id: object
    workspace_id: object
    id: object
    email: str
    full_name: str | None
    role: str | None  # the workspace role, for kind "user" only
    expires_at: datetime


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """A real hash to check against when the email is unknown, so a miss costs the same time as a wrong password."""
    return hash_password("not-a-real-password")


def _now() -> datetime:
    return datetime.now(UTC)


def normalize_email(value: str) -> str:
    email = (value or "").strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter a valid email address.")
    return email


def check_password_rules(password: str) -> None:
    minimum = security("SECURITY_PASSWORD_MIN_LENGTH")
    if len(password or "") < minimum or len(password.encode()) > MAX_PASSWORD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Use a password of {minimum} characters or more, and at most {MAX_PASSWORD_BYTES} bytes.",
        )


# --- settings ------------------------------------------------------------------------------------------------------------


def get_settings(session: Session, workspace_id) -> AppWorkspaceSettings | None:
    return session.query(AppWorkspaceSettings).filter_by(workspace_id=workspace_id).one_or_none()


def clean_site_url(value: str | None) -> str | None:
    """https://host (no path, no credentials). Plain http is allowed for localhost only."""
    if value is None or not value.strip():
        return None
    parsed = urlparse(value.strip())
    local = parsed.hostname in ("localhost", "127.0.0.1")
    ok = parsed.scheme == "https" or (parsed.scheme == "http" and local)
    if not ok or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The site address must look like https://example.com.")
    return f"{parsed.scheme}://{parsed.netloc}"


def save_settings(
    session: Session,
    workspace_id,
    *,
    signin_enabled: bool | None = None,
    site_url: str | None = None,
    site_url_given: bool = False,
    person_month_usd: float | None = None,
    person_month_given: bool = False,
):
    row = get_settings(session, workspace_id)
    if signin_enabled and not site_users().enabled and not (row is not None and row.signin_enabled):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PLATFORM_OFF)
    if row is None:
        row = AppWorkspaceSettings(session=session, workspace_id=workspace_id)
        session.add(row)
    if signin_enabled is not None:
        if row.signin_enabled and not signin_enabled:
            session.query(AppSessions).filter_by(workspace_id=workspace_id).delete(synchronize_session=False)  # off means signed out, for good
        row.signin_enabled = signin_enabled
    if site_url_given:
        row.site_url = clean_site_url(site_url)
    if person_month_given:
        if person_month_usd is not None and person_month_usd < 0:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The monthly cap cannot be negative.")
        row.person_month_usd = person_month_usd or None  # zero or none: no cap
    session.commit()
    return row


def hosted_url(group, path: str = "sign-in") -> str:
    """A page of the sign-in Marvin hosts for this workspace (works for any site, with no code of its own)."""
    return f"{get_app_settings().BASE_URL.rstrip('/')}/site/{group.slug}/{path}"


def page_url(settings: AppWorkspaceSettings | None, group, path: str, token: str | None = None) -> str:
    """Where an emailed link goes: the site's own page when the site has said it built one (its address is set), else Marvin's hosted page."""
    query = f"?token={token}" if token else ""
    if settings is not None and settings.site_url:
        return f"{settings.site_url}/{path}{query}"
    return hosted_url(group, path) + query


PLATFORM_OFF = "Site sign-in is turned off for this Marvin. A platform administrator can turn it on in Admin > Site settings."


def signin_on(settings: AppWorkspaceSettings | None) -> bool:
    """Whether sign-in runs for a workspace: Marvin allows it at all, and the workspace has turned it on."""
    return bool(settings and settings.signin_enabled and site_users().enabled)


def require_enabled(session: Session, workspace_id) -> AppWorkspaceSettings:
    row = get_settings(session, workspace_id)
    if not signin_on(row):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign-in is not turned on for this site.")
    return row


# --- who is who ----------------------------------------------------------------------------------------------------------


def _member_user(session: Session, workspace_id, email: str) -> Users | None:
    """The Marvin user with this email, if they are a member of this workspace. Membership only: platform_role is not looked at."""
    user = session.query(Users).filter(func.lower(Users.email) == email).first()
    if user is not None and user.get_workspace_role(workspace_id) is not None:
        return user
    return None


def _account(session: Session, workspace_id, email: str) -> AppAccounts | None:
    return session.query(AppAccounts).filter_by(workspace_id=workspace_id, email=email).one_or_none()


# --- invitations ---------------------------------------------------------------------------------------------------------


class InviteResult(NamedTuple):
    delivered: bool
    """Whether the email was handed to the mail server."""
    link: str
    """The link in it. Given to the admin for a single invitation (to copy), and always when it was not delivered."""


def invite(session: Session, group, email: str, invited_by) -> InviteResult:
    """Email an invitation. Refused when the email already has a way in: a Marvin member of this workspace signs in with their
    own account, and an existing account does not need one."""
    email = normalize_email(email)
    settings = require_enabled(session, group.id)
    if _member_user(session, group.id, email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That email is already a member of this workspace; they sign in with their own account."
        )
    if _account(session, group.id, email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That email already has an account on this site.")
    token = new_link_token()
    session.query(AppInvites).filter_by(workspace_id=group.id, email=email).delete(synchronize_session=False)
    session.add(
        AppInvites(
            session=session,
            workspace_id=group.id,
            email=email,
            token_hash=hash_token(token),
            expires_at=_now() + timedelta(hours=site_users().invite_hours),
            invited_by=invited_by,
        )
    )
    session.commit()
    link = page_url(settings, group, "accept-invite", token)
    return InviteResult(mailer.deliver("invite", email, link, group.name), link)


def accept_invite(session: Session, group, token: str, password: str, full_name: str | None) -> AppAccounts:
    """Make the account. Following the emailed link proves the address, so the account starts verified."""
    require_enabled(session, group.id)
    check_password_rules(password)
    row = session.query(AppInvites).filter_by(workspace_id=group.id, token_hash=hash_token(token or "")).one_or_none()
    if row is None or row.expires_at < _now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This invitation is not valid or has expired.")
    if _member_user(session, group.id, row.email) is not None or _account(session, group.id, row.email) is not None:
        session.delete(row)
        session.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This invitation is not valid or has expired.")
    account = AppAccounts(
        session=session,
        workspace_id=group.id,
        email=row.email,
        full_name=(full_name or "").strip()[:255] or None,
        password_hash=hash_password(password),
        status=ACCOUNT_STATUS_ACTIVE,
        email_verified_at=_now(),
    )
    session.add(account)
    session.delete(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This invitation is not valid or has expired.") from None
    return account


# --- sessions ------------------------------------------------------------------------------------------------------------


def _stamp(user) -> str | None:
    """What says "this is the password the member signed in with", so that changing it ends the sign-in. The salt of the stored bcrypt hash
    (`$2b$12$` then 22 characters): new every time a password is set, and not a secret (it sits in the open in the hash), so it names the
    password without carrying any of its digest."""
    if user is None:
        return None
    stored = user.password or ""
    if stored.startswith("$2") and len(stored) >= 29:
        return stored[7:29]
    return format(zlib.crc32(stored.encode()), "08x")  # any other format (a test's stand-in hasher): a checksum, enough to notice a change


def _too_old(row: AppSessions) -> bool:
    return row.created_at is not None and row.created_at < _now() - timedelta(days=site_users().session_max_days)


def _issue(
    session: Session, workspace_id, *, user_id=None, account_id=None, started: datetime | None = None, stamp: str | None = None
) -> tuple[str, AppSessions]:
    token = new_session_token()
    now = _now()
    row = AppSessions(
        session=session,
        workspace_id=workspace_id,
        kind="user" if user_id else "account",
        user_id=user_id,
        account_id=account_id,
        token_hash=hash_token(token),
        expires_at=now + timedelta(hours=site_users().session_hours),
        last_used_at=now,
        credential_stamp=stamp,
    )
    if started is not None:
        row.created_at = started  # a refreshed sign-in keeps the date the person actually signed in
    session.add(row)
    session.query(AppSessions).filter(AppSessions.expires_at < now).delete(synchronize_session=False)
    session.commit()
    return token, row


def sign_in(session: Session, group, email: str, password: str, ip: str, throttle, on_locked=None, *, members: bool = True) -> tuple[str, Principal]:
    """Check the email and password. Throttle first, hash second; every failure is the same 401.

    `members` False: only a site account's own password counts (the hosted pages are public, and a member's password is their Marvin one: a
    guess at it there would be counted apart from Marvin's own sign-in lockout)."""
    require_enabled(session, group.id)
    email = (email or "").strip().lower()[:254]
    throttle.check(email, ip)  # raises Throttled before any password is hashed

    user = _member_user(session, group.id, email) if members else None
    account = _account(session, group.id, email)
    user_hash = user.password if user is not None and user.auth_method == AuthMethod.MARVIN and user.password else None
    account_hash = account.password_hash if account is not None and account.status == ACCOUNT_STATUS_ACTIVE else None
    # Both checks always run, so a miss costs the same however the email is known. A member whose email matches someone's site account
    # (members can change their own email) would otherwise lock that person out of the site.
    member_ok = verify_password(password or "", user_hash or _dummy_hash()) and user_hash is not None
    account_ok = verify_password(password or "", account_hash or _dummy_hash()) and account_hash is not None
    if not (member_ok or account_ok):
        if throttle.failed(email, ip) and account is not None and on_locked is not None:
            on_locked(account.id)  # a real account has just been locked: the site's people can be told
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_BAD_SIGN_IN)
    if not member_ok:
        user = None  # the password is the site account's own

    throttle.succeeded(email)
    token, row = _issue(
        session, group.id, user_id=user.id if user else None, account_id=account.id if account and not user else None, stamp=_stamp(user)
    )
    if account is not None and user is None:
        account.last_sign_in_at = _now()
        session.commit()
    return token, _principal(session, row)


def _principal(session: Session, row: AppSessions) -> Principal:
    if row.kind == "user":
        user = session.get(Users, row.user_id)
        role = user.get_workspace_role(row.workspace_id)
        return Principal("user", row.id, row.workspace_id, user.id, user.email or "", user.full_name, getattr(role, "value", None), row.expires_at)
    account = session.get(AppAccounts, row.account_id)
    return Principal("account", row.id, row.workspace_id, account.id, account.email, account.full_name, None, row.expires_at)


def _still_holds(session: Session, row: AppSessions) -> bool:
    """Whether the person behind a sign-in may still be signed in: a member still a member and with the Marvin password they signed in
    with, an account still active. A member's sign-in that no longer holds is removed."""
    if row.kind == "user":
        user = session.get(Users, row.user_id)
        if user is None or user.get_workspace_role(row.workspace_id) is None or row.credential_stamp != _stamp(user):
            session.delete(row)  # no longer a member, or the Marvin password has changed since this sign-in
            session.commit()
            return False
        return True
    account = session.get(AppAccounts, row.account_id)
    return account is not None and account.status == ACCOUNT_STATUS_ACTIVE


def resolve_session(session: Session, workspace_id, token: str | None) -> Principal | None:
    """The person behind a session token on this workspace, or None. Rechecked on every call: a removed membership, a disabled
    account and an expired or foreign session all end it."""
    if not token:
        return None
    row = session.query(AppSessions).filter_by(token_hash=hash_token(token)).one_or_none()
    if row is None or str(row.workspace_id) != str(workspace_id) or row.expires_at < _now() or _too_old(row):
        return None
    if not _still_holds(session, row):
        return None
    if row.last_used_at is None or row.last_used_at < _now() - timedelta(minutes=TOUCH_MINUTES):
        row.last_used_at = _now()  # not on every request: that would be a database write per call
        session.commit()
    return _principal(session, row)


def end_session(session: Session, session_id) -> None:
    session.query(AppSessions).filter_by(id=session_id).delete(synchronize_session=False)
    session.commit()


def refresh_session(session: Session, principal: Principal) -> tuple[str, Principal]:
    """Swap the session for a new token with a fresh expiry. The old token stops working."""
    old = session.get(AppSessions, principal.session_id)
    token, row = _issue(
        session, principal.workspace_id, user_id=old.user_id, account_id=old.account_id, started=old.created_at, stamp=old.credential_stamp
    )
    row.expires_at = min(row.expires_at, old.created_at + timedelta(days=site_users().session_max_days))  # the answer says when it really ends
    session.query(AppSessions).filter_by(id=principal.session_id).delete(synchronize_session=False)
    session.commit()
    return token, _principal(session, row)


# --- handing a hosted sign-in over to the site's own server ------------------------------------------------------------------

_UNSAFE_URL = re.compile(r"[\\\x00-\x20\x7f-\x9f]")
_BAD_HANDOFF = "This sign-in code is not valid or has expired."


def _origin(url: str) -> tuple[str, str, int] | None:
    """(scheme, host, port) of an http(s) address, or None when it is not one (a malformed port or host included, which urllib raises on)."""
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in ("https", "http") or not parsed.hostname or port == 0:
        return None
    return parsed.scheme, parsed.hostname.lower(), port or (443 if parsed.scheme == "https" else 80)


def _check_address(origin_of: str, redirect_uri: str) -> str:
    """`redirect_uri` if it is a page of the site at `origin_of` (same scheme, host and port), else 422. Nothing is ever sent to an address
    that is not that site's own: no credentials, no fragment, no control characters or backslashes, and no `code` or `state` of its own
    (they are the ones added)."""
    value = (redirect_uri or "").strip()
    refused = HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="That address is not a page of this site.")
    if len(value) > 1000 or _UNSAFE_URL.search(value):
        raise refused
    try:
        parsed = urlparse(value)
        queried = {k for k, _ in parse_qsl(parsed.query, keep_blank_values=True)}
    except ValueError:
        raise refused from None
    site = _origin(origin_of)
    if site is None or _origin(value) != site or parsed.username or parsed.password or parsed.fragment or queried & {"code", "state"}:
        raise refused
    return value


def check_redirect(settings: AppWorkspaceSettings | None, redirect_uri: str) -> str:
    """`redirect_uri` if it is a page of the site whose address the workspace has given, else 422."""
    if settings is None or not settings.site_url:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This site has no address set, so there is nowhere to send a sign-in.")
    return _check_address(settings.site_url, redirect_uri)


APP_ORIGIN = "app:origin"


def app_origin_of(client) -> str | None:
    """Where this API client says its own pages are (`app:origin`, an http(s) address), when it is a usable one: that makes it an app of its
    own next to the site (a tool that has its own server and signs the same people in), not the site itself."""
    value = (getattr(client, "permissions", None) or {}).get(APP_ORIGIN)
    return value if isinstance(value, str) and _origin(value) is not None else None


def _make_code(session: Session, group, session_id, target: str, state: str | None) -> str:
    """A one-time code for `target`, from the sign-in `session_id`, and `target` with it (and the caller's own `state`, untouched) added."""
    now = _now()
    session.query(AppHandoffCodes).filter(AppHandoffCodes.expires_at < now).delete(synchronize_session=False)
    code = new_link_token()
    session.add(
        AppHandoffCodes(
            session=session,
            workspace_id=group.id,
            session_id=session_id,
            token_hash=hash_token(code),
            redirect_uri=target,
            expires_at=now + timedelta(seconds=site_users().handoff_seconds),
        )
    )
    session.commit()
    parsed = urlparse(target)
    query = parse_qsl(parsed.query, keep_blank_values=True) + [("code", code)] + ([("state", state)] if state else [])
    return urlunparse(parsed._replace(query=urlencode(query)))


def issue_handoff(session: Session, group, principal: Principal, redirect_uri: str, state: str | None) -> str:
    """Where to send a signed-in visitor so the site's own server can take their sign-in over: `redirect_uri` with a one-time `code` (and the
    site's own `state`, untouched). The code is good for a minute, for that address, and only once."""
    settings = require_enabled(session, group.id)
    return _make_code(session, group, principal.session_id, check_redirect(settings, redirect_uri), state)


def pass_on(session: Session, group, principal: Principal, redirect_uri: str, state: str | None) -> str:
    """Where to send a person who is signed in to the site so another app of the workspace (an API client with its own `app:origin`) can
    sign them in too: `redirect_uri`, which must be a page at one of those addresses, with a one-time code. The person's own sign-in stays."""
    require_enabled(session, group.id)
    for client in session.query(APIClients).filter(APIClients.group_id == group.id, APIClients.enabled.is_(True), APIClients.revoked_at.is_(None)):
        origin = app_origin_of(client)
        if origin and (client.permissions or {}).get(Permissions.APP_SIGNIN) is True:
            try:
                return _make_code(session, group, principal.session_id, _check_address(origin, redirect_uri), state)
            except HTTPException:
                continue
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="That address is not a page of an app of this site.")


def exchange_handoff(session: Session, group, code: str, redirect_uri: str, client=None) -> tuple[str, Principal]:
    """Spend a code for a session of the caller's own: the same person, a new token, the same original sign-in date (so the 30-day limit carries
    over). The code is gone however this ends. Every refusal is the same 400.

    A code is for the kind of caller it was made for. The site's own client (no `app:origin`) spends only a code for a page of the site, made
    from a hosted sign-in, which ends that hosted sign-in. An app's client spends only a code for a page at its own address, made from a person's
    sign-in to the site, which stays."""
    settings = require_enabled(session, group.id)
    row = session.query(AppHandoffCodes).filter_by(workspace_id=group.id, token_hash=hash_token(code or "")).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_BAD_HANDOFF)
    expires_at, sent_to, source_id = row.expires_at, row.redirect_uri, row.session_id  # read before the row is gone
    if session.query(AppHandoffCodes).filter_by(id=row.id).delete(synchronize_session=False) == 0:  # a second use at the same moment
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_BAD_HANDOFF)
    session.commit()
    own = app_origin_of(client)
    try:
        _check_address(own, sent_to) if own else check_redirect(settings, sent_to)
    except HTTPException:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_BAD_HANDOFF) from None
    source = session.get(AppSessions, source_id)
    if expires_at < _now() or sent_to != (redirect_uri or "").strip() or source is None or source.expires_at < _now() or _too_old(source):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_BAD_HANDOFF)
    if not _still_holds(session, source):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_BAD_HANDOFF)
    token, fresh = _issue(
        session, group.id, user_id=source.user_id, account_id=source.account_id, started=source.created_at, stamp=source.credential_stamp
    )
    fresh.expires_at = min(fresh.expires_at, source.created_at + timedelta(days=site_users().session_max_days))
    if own is None:
        # The hosted sign-in has done its work: left alive, it would sign the next person at a shared computer straight back in to the site
        # after the site signed the first one out (the site cannot end it). Signing in through the site again asks for the password.
        session.query(AppSessions).filter_by(id=source.id).delete(synchronize_session=False)
    session.commit()
    return token, _principal(session, fresh)


# --- password reset ------------------------------------------------------------------------------------------------------


def _reset_mail(session: Session, group, settings, account: AppAccounts) -> tuple:
    """Make a reset link for this account (any earlier one stops working) and return the mail to send: (kind, to, link, workspace name)."""
    token = new_link_token()
    session.query(AppAccountTokens).filter_by(account_id=account.id).delete(synchronize_session=False)
    session.add(
        AppAccountTokens(
            session=session,
            account_id=account.id,
            purpose="reset",
            token_hash=hash_token(token),
            expires_at=_now() + timedelta(minutes=max(1, security("SECURITY_PASSWORD_RESET_TOKEN_MINUTES"))),
        )
    )
    session.commit()
    return ("reset", account.email, page_url(settings, group, "reset-password", token), group.name)


def forgot_password(session: Session, group, email: str, ip: str, throttle) -> tuple | None:
    """Make a reset link when there is an account to reset. Returns the mail to send (kind, to, link, workspace name), or None. The route sends it
    after the response, so how long the answer takes says nothing about whether there was an account. Marvin members reset through Marvin."""
    settings = require_enabled(session, group.id)
    email = (email or "").strip().lower()[:254]
    if not _EMAIL.match(email) or not throttle.allow_reset(email, ip):
        return None
    account = _account(session, group.id, email)
    if account is None or account.status != ACCOUNT_STATUS_ACTIVE or account.email_verified_at is None:
        return None  # a member's own password is reset in Marvin; this link only ever changes the site account's
    return _reset_mail(session, group, settings, account)


def send_reset_for(session: Session, group, account_id, throttle) -> bool:
    """An admin asks for a reset email to be sent to a site account's own address. The link goes only to that address, never back to the
    admin: with it they could set a password and sign in as the person, and see what the person saved. Counts against the address's hourly
    cap, the same as the person asking themselves. Returns whether the mail was handed to the mail server."""
    settings = require_enabled(session, group.id)
    account = session.query(AppAccounts).filter_by(id=account_id, workspace_id=group.id).one_or_none()
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")
    if account.status != ACCOUNT_STATUS_ACTIVE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account is disabled. Enable it first.")
    if not throttle.allow_reset(account.email, UNKNOWN_IP):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many reset emails went to that address this hour. Try later.")
    return mailer.deliver(*_reset_mail(session, group, settings, account))


def reset_password(session: Session, group, token: str, password: str) -> None:
    require_enabled(session, group.id)
    check_password_rules(password)
    row = session.query(AppAccountTokens).filter_by(token_hash=hash_token(token or ""), purpose="reset").one_or_none()
    account = session.get(AppAccounts, row.account_id) if row is not None else None
    if row is None or account is None or str(account.workspace_id) != str(group.id) or row.expires_at < _now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This reset link is not valid or has expired.")
    account.password_hash = hash_password(password)
    session.delete(row)
    session.query(AppSessions).filter_by(account_id=account.id).delete(synchronize_session=False)  # every sign-in ends
    session.commit()


# --- my own details ------------------------------------------------------------------------------------------------------


def principal_without_session(session: Session, workspace_id, *, account_id=None, user_id=None) -> Principal | None:
    """The person a workflow run acts for, as a Principal with no sign-in behind it (``session_id`` None): what the record and file services
    take, so a run is held to exactly the owner scoping the website is. The same people a sign-in would hold: an account of this workspace
    that is still active, or a Marvin user who is still a member of it. None for anyone else."""
    now = _now()
    if account_id is not None:
        account = session.get(AppAccounts, account_id)
        if account is None or str(account.workspace_id) != str(workspace_id) or account.status != ACCOUNT_STATUS_ACTIVE:
            return None
        return Principal("account", None, account.workspace_id, account.id, account.email, account.full_name, None, now)
    if user_id is not None:
        user = session.get(Users, user_id)
        role = user.get_workspace_role(workspace_id) if user is not None else None
        if role is None:
            return None
        return Principal("user", None, workspace_id, user.id, user.email or "", user.full_name, getattr(role, "value", None), now)
    return None


def _own_account(session: Session, principal: Principal) -> AppAccounts:
    """The signed-in person's site account. A team member signed in with their own login has none: their name and password are their Marvin
    profile's, changed in Marvin."""
    account = session.get(AppAccounts, principal.id) if principal.kind == "account" else None
    if account is None or str(account.workspace_id) != str(principal.workspace_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A team member changes these in Marvin, not on the site.")
    return account


def update_profile(session: Session, principal: Principal, full_name: str | None) -> AppAccounts:
    """Change the name shown for this account. Blank clears it. The email is the sign-in and is not changed here."""
    account = _own_account(session, principal)
    account.full_name = (full_name or "").strip() or None
    session.commit()
    return account


def change_password(session: Session, principal: Principal, current: str, new: str, ip: str, throttle) -> None:
    """Choose a new password, given the current one. A wrong current password counts like a wrong sign-in (a stolen session must not be a
    way to guess it). Every other sign-in of this account ends; this one stays."""
    account = _own_account(session, principal)
    throttle.check(account.email, ip)
    if not verify_password(current or "", account.password_hash):
        throttle.failed(account.email, ip)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your current password is not right.")
    check_password_rules(new)
    account.password_hash = hash_password(new)
    session.query(AppAccountTokens).filter_by(account_id=account.id).delete(synchronize_session=False)  # a reset link sent earlier is void
    session.query(AppSessions).filter(AppSessions.account_id == account.id, AppSessions.id != principal.session_id).delete(synchronize_session=False)
    session.commit()
    throttle.succeeded(account.email)


# --- admin ---------------------------------------------------------------------------------------------------------------


def list_accounts(session: Session, workspace_id) -> list[AppAccounts]:
    return session.query(AppAccounts).filter_by(workspace_id=workspace_id).order_by(AppAccounts.email).all()


def set_account_status(session: Session, workspace_id, account_id, new_status: str) -> AppAccounts:
    if new_status not in (ACCOUNT_STATUS_ACTIVE, ACCOUNT_STATUS_DISABLED):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Status must be active or disabled.")
    account = session.query(AppAccounts).filter_by(id=account_id, workspace_id=workspace_id).one_or_none()
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")
    account.status = new_status
    if new_status == ACCOUNT_STATUS_DISABLED:
        session.query(AppSessions).filter_by(account_id=account.id).delete(synchronize_session=False)
    session.commit()
    return account
