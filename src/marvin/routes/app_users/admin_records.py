"""What a workspace Admin may do about a person's records: count them, and delete them. There is no route here that returns contents."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import UUID4
from sqlalchemy.orm import Session

from marvin.core.dependencies import get_current_user
from marvin.db.db_setup import generate_session
from marvin.db.models.app_users import AppRecords
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.routes._base.checks import OperationChecks
from marvin.schemas.app_users import AccountInventory, FileTotals, FormerMember, InventoryLine, PromoteRequest
from marvin.schemas.response.responses import SuccessResponse
from marvin.schemas.user import PrivateUser
from marvin.services.app_users import events as site_events
from marvin.services.app_users import merge, records
from marvin.services.event_bus_service.event_bus_service import EventBusService

from .admin import _workspace

router = APIRouter(tags=["app-users admin"])


@router.get("/accounts/{account_id}/inventory", summary="What an account has saved: counts, sizes and dates, never the data")
def account_inventory(
    account_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> AccountInventory:
    group = _workspace(user, session)
    found = records.inventory(session, group.id, account_id)
    return AccountInventory(records=[InventoryLine(**line) for line in found["records"]], files=FileTotals(**found["files"]))


@router.delete("/accounts/{account_id}", summary="Delete an account and everything it owns, without opening any of it")
def delete_account(
    account_id: UUID4,
    user: PrivateUser = Depends(get_current_user),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    group = _workspace(user, session)
    removed = session.query(AppRecords).filter(AppRecords.workspace_id == group.id, AppRecords.owner_account_id == account_id).count()
    records.delete_account_data(session, group.id, account_id)
    site_events.deleted(bus, group, account_id, records_removed=removed, admin_user_id=user.id)
    return SuccessResponse(message="Account and its data deleted.")


@router.post("/accounts/{account_id}/promote", summary="Give a site account a role in the workspace, keeping everything it saved")
def promote_account(
    account_id: UUID4,
    body: PromoteRequest,
    user: PrivateUser = Depends(get_current_user),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    group = _workspace(user, session)
    try:
        role = WorkspaceRole(body.role.upper())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Role must be one of OWNER, ADMIN, EDITOR, AUTHOR, VIEWER."
        ) from None
    OperationChecks(user).can_manage_members(group.id, granting=role)  # nobody grants above their own role
    member = merge.promote(session, group, account_id, role)
    site_events.promoted(bus, group, member.id, role.value, admin_user_id=user.id)
    return SuccessResponse(message="The account is now a workspace member, with its records.")


@router.post("/members/{user_id}/to-account", summary="Turn a member into a site account, keeping everything they saved")
def member_to_account(
    user_id: UUID4,
    user: PrivateUser = Depends(get_current_user),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    group = _workspace(user, session)
    target = session.query(WorkspaceMembers).filter_by(group_id=group.id, user_id=user_id).one_or_none()
    if target is not None:
        OperationChecks(user).can_manage_members(group.id, granting=target.workspace_role)  # nobody removes a role above their own
    account = merge.demote(session, group, user_id, actor_id=user.id)
    site_events.demoted(bus, group, account.id, admin_user_id=user.id)
    return SuccessResponse(message="The member is now a site account, with their records.")


@router.get("/former-members", summary="People who left the workspace but still have saved data here: counts only")
def list_former_members(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> list[FormerMember]:
    group = _workspace(user, session)
    return [
        FormerMember(user_id=r["userId"], email=r["email"], records=r["records"], files=FileTotals(**r["files"]))
        for r in records.former_members(session, group.id)
    ]


@router.delete("/former-members/{user_id}", summary="Delete what a former member left here, without opening it")
def delete_former_member(
    user_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> SuccessResponse:
    group = _workspace(user, session)
    records.delete_former_member_data(session, group.id, user_id)
    return SuccessResponse(message="Their saved data here has been deleted.")
