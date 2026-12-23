"""Managing a workspace's site sign-in: turn it on, invite people, see and disable accounts. Admin or Owner of the workspace.

There is no way here to read what an account holds: an Admin sees who has an account and its status, nothing more."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import UUID4
from sqlalchemy.orm import Session

from marvin.core.dependencies import get_current_user
from marvin.db.db_setup import generate_session
from marvin.db.models.groups import Groups
from marvin.routes._base.checks import require_workspace_admin
from marvin.schemas.app_users import (
    AppAccountRead,
    AppAccountStatus,
    AppBulkInviteCreate,
    AppBulkInviteOut,
    AppBulkInviteResult,
    AppInviteOut,
    AppSettingsRead,
    AppSettingsUpdate,
    InviteCreate,
)
from marvin.schemas.user import PrivateUser
from marvin.services.app_users import events as site_events
from marvin.services.app_users import service
from marvin.services.app_users.throttle import AppThrottle
from marvin.services.event_bus_service.event_bus_service import EventBusService
from marvin.services.platform_policy import site_users
from marvin.services.workspace.current import current_workspace_id

router = APIRouter(tags=["app-users admin"])


def _workspace(user: PrivateUser, session: Session) -> Groups:
    gid = current_workspace_id(user, session)
    if gid is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "no_workspace", "message": "You aren't in a workspace yet."})
    require_workspace_admin(user, gid)
    return session.get(Groups, gid)


def _settings_out(row) -> AppSettingsRead:
    if row is None:
        return AppSettingsRead(
            signin_enabled=False, platform_enabled=site_users().enabled, registration_mode="invite", site_url=None, person_month_usd=None
        )
    return AppSettingsRead(
        signin_enabled=row.signin_enabled,
        platform_enabled=site_users().enabled,
        registration_mode=row.registration_mode,
        site_url=row.site_url,
        person_month_usd=row.person_month_usd,
    )


@router.get("/settings", summary="Site sign-in settings")
def get_settings(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> AppSettingsRead:
    group = _workspace(user, session)
    return _settings_out(service.get_settings(session, group.id))


@router.put("/settings", summary="Turn site sign-in on or off, and set the site address")
def put_settings(
    body: AppSettingsUpdate, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> AppSettingsRead:
    group = _workspace(user, session)
    row = service.save_settings(
        session,
        group.id,
        signin_enabled=body.signin_enabled,
        site_url=body.site_url,
        site_url_given="site_url" in body.model_fields_set,
        person_month_usd=body.person_month_usd,
        person_month_given="person_month_usd" in body.model_fields_set,
    )
    return _settings_out(row)


@router.post("/invites", status_code=status.HTTP_201_CREATED, summary="Email an invitation to the site")
def create_invite(body: InviteCreate, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> AppInviteOut:
    group = _workspace(user, session)
    result = service.invite(session, group, body.email, user.id)
    if not result.delivered:
        # The invitation is saved, but nobody got the link: say so, and give the link, because there is no other way to get it to them.
        return AppInviteOut(
            message="The invitation was saved but the email could not be sent (check Marvin's email settings). Send the link yourself.",
            error=True,
            link=result.link,
        )
    # Delivered: the link is given too, so the admin can also pass it on (for example to a person whose mail is slow). It is the same
    # one-time link as in the email.
    return AppInviteOut(message="Invitation sent.", link=result.link)


@router.post("/invites/bulk", status_code=status.HTTP_201_CREATED, summary="Email invitations to several people at once (at most 50)")
def create_invites(
    body: AppBulkInviteCreate, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> AppBulkInviteOut:
    group = _workspace(user, session)
    results: list[AppBulkInviteResult] = []
    seen: set[str] = set()
    for raw in body.emails:
        email = (raw or "").strip().lower()
        if not email or email in seen:
            continue  # a repeated address is one invitation
        seen.add(email)
        try:
            made = service.invite(session, group, email, user.id)
        except HTTPException as e:
            if e.status_code == status.HTTP_409_CONFLICT:
                kind = "member" if "member" in str(e.detail) else "exists"
                results.append(AppBulkInviteResult(email=email, status=kind))
            elif e.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY:
                results.append(AppBulkInviteResult(email=email[:254], status="invalid"))
            else:
                raise
            continue
        status_name = "sent" if made.delivered else "not_sent"
        results.append(AppBulkInviteResult(email=email, status=status_name, link=None if made.delivered else made.link))
    sent = sum(1 for r in results if r.status == "sent")
    return AppBulkInviteOut(results=results, sent=sent, problems=len(results) - sent)


@router.get("/accounts", summary="Accounts on this site (no contents)")
def list_accounts(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> list[AppAccountRead]:
    group = _workspace(user, session)
    return [AppAccountRead.model_validate(a, from_attributes=True) for a in service.list_accounts(session, group.id)]


@router.post("/accounts/{account_id}/send-reset", summary="Email a password reset link to a site account's own address")
def send_account_reset(
    account_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> AppInviteOut:
    group = _workspace(user, session)
    delivered = service.send_reset_for(session, group, account_id, AppThrottle(session, group.id))
    if not delivered:
        return AppInviteOut(message="The email could not be sent. Check Marvin's email settings (the platform's), then try again.", error=True)
    return AppInviteOut(message="A reset email was sent to the person's own address.")


@router.patch("/accounts/{account_id}", summary="Disable or re-enable an account")
def patch_account(
    account_id: UUID4,
    body: AppAccountStatus,
    user: PrivateUser = Depends(get_current_user),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> AppAccountRead:
    group = _workspace(user, session)
    before = next((a.status for a in service.list_accounts(session, group.id) if a.id == account_id), None)
    account = service.set_account_status(session, group.id, account_id, body.status)
    if before != account.status:
        site_events.status_changed(bus, group, account.id, account.status, before, admin_user_id=user.id)
    return AppAccountRead.model_validate(account, from_attributes=True)
