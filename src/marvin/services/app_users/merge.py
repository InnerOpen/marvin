"""Moving between a site account and a workspace member, without losing what the person saved.

The same person can end up as both: a site account that is later given a place in the workspace, or a member who should only have the
site. Records and files each have exactly one owner, an account or a Marvin user, so moving them is one update that swaps the owner; the
files' bytes do not move at all.

- ``promote``: an Admin gives an account a workspace role. The Marvin user is made with the account's own password (the same hasher), the
  records and files go to it, the account is removed. Refused if a Marvin user already uses that email: nothing proves the two are one
  person, so that person claims instead.
- ``claim``: a member signs in and proves they also own the old site account by its password; its records and files come across. An Admin
  cannot do this for someone.
- ``demote``: a member becomes a site account (same password, same records); their place in this workspace is removed. Never the last
  Owner.
"""

from __future__ import annotations

import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from marvin.core.security.security import verify_password
from marvin.db.models.app_users import AppAccounts, AppAccountTokens, AppFiles, AppRecords, AppSessions
from marvin.db.models.app_users.app_users import ACCOUNT_STATUS_ACTIVE
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.db.models.users.users import AuthMethod, Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.services.security.client_info import UNKNOWN_IP

from .service import Principal, _dummy_hash


def _move_to_user(session: Session, account_id, user_id) -> None:
    for model in (AppRecords, AppFiles):
        session.query(model).filter(model.owner_account_id == account_id).update(
            {model.owner_user_id: user_id, model.owner_account_id: None}, synchronize_session=False
        )


def _move_to_account(session: Session, workspace_id, user_id, account_id) -> None:
    for model in (AppRecords, AppFiles):
        query = session.query(model)
        query = query.filter(model.workspace_id == workspace_id, model.owner_user_id == user_id)
        query.update({model.owner_account_id: account_id, model.owner_user_id: None}, synchronize_session=False)


def _drop_account(session: Session, account_id) -> None:
    from marvin.db.models.app_users import attribution

    attribution.clear(session, account_id)
    session.query(AppSessions).filter(AppSessions.account_id == account_id).delete(synchronize_session=False)
    session.query(AppAccountTokens).filter(AppAccountTokens.account_id == account_id).delete(synchronize_session=False)
    session.query(AppAccounts).filter(AppAccounts.id == account_id).delete(synchronize_session=False)


def _username_for(session: Session, email: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0].lower()).strip("-") or "member"
    name = base
    while session.query(Users.id).filter(func.lower(Users.username) == name).first() is not None:
        name = f"{base}-{uuid.uuid4().hex[:6]}"
    return name


def promote(session: Session, group, account_id, role: WorkspaceRole) -> Users:
    account = session.query(AppAccounts).filter_by(id=account_id, workspace_id=group.id).one_or_none()
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")
    if account.status != ACCOUNT_STATUS_ACTIVE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account is disabled; enable it before making it a member.")
    if session.query(Users.id).filter(func.lower(Users.email) == account.email).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "claim_required",
                "message": "A Marvin user already has that email. Add them to the workspace as a member; they then claim their site records by "
                "signing in and entering the site password.",
            },
        )
    user = Users(
        session=session,
        full_name=account.full_name or account.email,
        password=account.password_hash,
        username=_username_for(session, account.email),
        email=account.email,
        auth_method=AuthMethod.MARVIN,
        platform_role=PlatformRole.NONE,
    )
    session.add(user)
    try:
        session.flush()  # a username or email another request just took is caught here
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A Marvin user with that name or email was just created; try again."
        ) from None
    user.group_id = group.id
    user.active_group_id = group.id
    session.add(WorkspaceMembers(session=session, user_id=user.id, group_id=group.id, workspace_role=role))
    session.flush()
    _move_to_user(session, account.id, user.id)
    _drop_account(session, account.id)
    session.commit()
    return user


def claim(session: Session, group, principal: Principal, password: str, throttle) -> int:
    """Bring a same-email site account's records and files across to this member. Returns how many records came."""
    if principal.kind != "user":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only a workspace member can claim a site account.")
    email = (principal.email or "").strip().lower()
    throttle.check(email, UNKNOWN_IP)  # counted per email only: a shared address key would let one guesser lock everyone out of claiming
    account = session.query(AppAccounts).filter_by(workspace_id=group.id, email=email).one_or_none()
    stored = account.password_hash if account is not None and account.status == ACCOUNT_STATUS_ACTIVE else None
    if not (verify_password(password or "", stored or _dummy_hash()) and stored is not None):
        throttle.failed(email, UNKNOWN_IP)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="There is no site account for you to claim, or that password is not its own."
        )
    throttle.succeeded(email)
    moved = session.query(AppRecords).filter(AppRecords.owner_account_id == account.id).count()
    _move_to_user(session, account.id, principal.id)
    _drop_account(session, account.id)
    session.commit()
    return moved


def demote(session: Session, group, user_id, actor_id=None) -> AppAccounts:
    if actor_id is not None and str(actor_id) == str(user_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You cannot turn your own membership into a site account.")
    membership = session.query(WorkspaceMembers).filter_by(group_id=group.id, user_id=user_id).one_or_none()
    user = session.get(Users, user_id)
    if membership is None or user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found.")
    owners = session.query(WorkspaceMembers).filter_by(group_id=group.id, workspace_role=WorkspaceRole.OWNER).count()
    if membership.workspace_role == WorkspaceRole.OWNER and owners <= 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This is the workspace's only Owner; make someone else Owner first.")
    if user.auth_method != AuthMethod.MARVIN or not user.password or not user.email:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This member signs in some other way and has no password to carry over.")
    email = user.email.strip().lower()
    if session.query(AppAccounts.id).filter_by(workspace_id=group.id, email=email).first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A site account with that email already exists here.")
    account = AppAccounts(
        session=session,
        workspace_id=group.id,
        email=email,
        full_name=user.full_name,
        password_hash=user.password,
        status=ACCOUNT_STATUS_ACTIVE,
        email_verified_at=None,  # nothing here proved the address: Marvin does not verify member emails
    )
    session.add(account)
    session.flush()
    _move_to_account(session, group.id, user.id, account.id)
    session.query(AppSessions).filter_by(workspace_id=group.id, user_id=user.id).delete(synchronize_session=False)
    session.delete(membership)
    session.commit()
    return account
