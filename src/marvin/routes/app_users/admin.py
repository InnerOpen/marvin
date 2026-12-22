"""Managing a workspace's site sign-in: turn it on, invite people, see and disable accounts. Admin or Owner of the workspace.

There is no way here to read what an account holds: an Admin sees who has an account and its status, nothing more."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import UUID4
from sqlalchemy.orm import Session

from marvin.core.dependencies import get_current_user
from marvin.db.db_setup import generate_session
from marvin.db.models.groups import Groups
from marvin.routes._base.checks import require_workspace_admin
from marvin.schemas.app_users import AppAccountRead, AppAccountStatus, AppSettingsRead, AppSettingsUpdate, InviteCreate
from marvin.schemas.response.responses import SuccessResponse
from marvin.schemas.user import PrivateUser
from marvin.services.app_users import events as site_events
from marvin.services.app_users import service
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
def create_invite(body: InviteCreate, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> SuccessResponse:
    group = _workspace(user, session)
    delivered = service.invite(session, group, body.email, user.id)
    if not delivered:
        # The invitation is saved, but nobody got the link: say so, because there is no other way to get it to them.
        return SuccessResponse(
            message="The invitation was saved but the email could not be sent. Check Marvin's email settings (the platform's), then invite again.",
            error=True,
        )
    return SuccessResponse(message="Invitation sent.")


@router.get("/accounts", summary="Accounts on this site (no contents)")
def list_accounts(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> list[AppAccountRead]:
    group = _workspace(user, session)
    return [AppAccountRead.model_validate(a, from_attributes=True) for a in service.list_accounts(session, group.id)]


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
