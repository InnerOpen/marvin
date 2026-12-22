"""The Site users screen's data: overview, people, locks, invitations. Admin or Owner of the workspace; counts, dates and actions, never contents."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import UUID4
from sqlalchemy.orm import Session

from marvin.core.dependencies import get_current_user
from marvin.db.db_setup import generate_session
from marvin.schemas.app_users import (
    AccountDetail,
    AccountPage,
    LockedEmail,
    MemberOnSite,
    Overview,
    PendingInvite,
    PersonRecordsOfType,
    RecordLabel,
    Summary,
    UsageLine,
    UsageReport,
)
from marvin.schemas.response.responses import SuccessResponse
from marvin.schemas.user import PrivateUser
from marvin.services.app_users import admin_view, usage

from .admin import _workspace

router = APIRouter(tags=["app-users admin"])


@router.get("/overview", summary="The Site users page: the switch, the people in numbers, the storage and its backup limit")
def get_overview(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> Overview:
    group = _workspace(user, session)
    return Overview(**admin_view.overview(session, group))


@router.get("/summary", summary="The few numbers for the workspace Dashboard's Site users panel")
def get_summary(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> Summary:
    group = _workspace(user, session)
    return Summary(**admin_view.summary(session, group))


@router.get("/people", summary="One page of the site's accounts, searched by name or email, in an order")
def list_people(
    q: str | None = Query(None, max_length=200, description="Part of a name or email"),
    sort: Literal["newest", "oldest", "name", "signin"] = "newest",
    status: Literal["active", "disabled", "locked", "never"] | None = Query(
        None, description="active, disabled, locked right now, or never signed in"
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: PrivateUser = Depends(get_current_user),
    session: Session = Depends(generate_session),
) -> AccountPage:
    group = _workspace(user, session)
    rows, total = admin_view.accounts(session, group.id, q=q, sort=sort, status=status, limit=limit, offset=offset)
    return AccountPage(items=[AccountDetail(**row) for row in rows], total=total)


@router.get("/members-on-site", summary="Workspace members who have used the site with their own login")
def list_members_on_site(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> list[MemberOnSite]:
    group = _workspace(user, session)
    return [MemberOnSite(**row) for row in admin_view.members_on_site(session, group.id)]


@router.get("/locked", summary="Emails refused right now after too many wrong passwords, and until when")
def list_locked(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> list[LockedEmail]:
    group = _workspace(user, session)
    from marvin.db.models.app_users import AppAccounts

    known = {e for (e,) in session.query(AppAccounts.email).filter_by(workspace_id=group.id)}
    return [
        LockedEmail(email=e, locked_until=until, has_account=e in known) for e, until in sorted(admin_view.locked_until(session, group.id).items())
    ]


@router.post("/unlock", summary="End a lockout on one email now")
def unlock_email(email: str, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> SuccessResponse:
    group = _workspace(user, session)
    admin_view.unlock(session, group.id, email)
    return SuccessResponse(message="Unlocked.")


@router.get("/invites", summary="Invitations not yet accepted")
def list_invites(user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> list[PendingInvite]:
    group = _workspace(user, session)
    return [PendingInvite(**row) for row in admin_view.pending_invites(session, group.id)]


@router.delete("/invites/{invite_id}", summary="Withdraw an invitation")
def revoke_invite(invite_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> SuccessResponse:
    group = _workspace(user, session)
    admin_view.revoke_invite(session, group.id, invite_id)
    return SuccessResponse(message="Invitation withdrawn.")


@router.delete("/accounts/{account_id}/sessions", summary="Sign an account out everywhere")
def sign_out_account(
    account_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> SuccessResponse:
    group = _workspace(user, session)
    ended = admin_view.sign_out_everywhere(session, group.id, account_id)
    return SuccessResponse(message=f"Signed out of {ended} place{'s' if ended != 1 else ''}.")


def _person_records(session: Session, group, **owner) -> list[PersonRecordsOfType]:
    found = admin_view.records_of(session, group.id, **owner)
    return [PersonRecordsOfType(**{**kind, "items": [RecordLabel(**item) for item in kind["items"]]}) for kind in found]


@router.get(
    "/accounts/{account_id}/records", summary="What an account has saved, by kind: counts, space and display names where the package allows them"
)
def account_records(
    account_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> list[PersonRecordsOfType]:
    group = _workspace(user, session)
    from marvin.db.models.app_users import AppAccounts

    if session.query(AppAccounts.id).filter_by(id=account_id, workspace_id=group.id).one_or_none() is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Account not found.")
    return _person_records(session, group, account_id=account_id)


@router.get("/members/{user_id}/records", summary="What a workspace member has saved on the site, by kind (same view as for accounts)")
def member_records(
    user_id: UUID4, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)
) -> list[PersonRecordsOfType]:
    group = _workspace(user, session)
    return _person_records(session, group, user_id=user_id)


def _month(label: str | None):
    try:
        return usage.parse_month(label)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


@router.get("/usage", summary="What each site person cost this month (AI and integration runs done for them)")
def get_usage(month: str | None = None, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> UsageReport:
    group = _workspace(user, session)
    start = _month(month)
    rows = usage.by_person(session, group.id, start)
    return UsageReport(
        month=start.strftime("%Y-%m"),
        cap_usd=usage.cap(session, group.id),
        total_cost_usd=round(sum(r["cost_usd"] for r in rows), 6),
        total_runs=sum(r["runs"] for r in rows),
        people=[UsageLine(**r) for r in rows],
    )


@router.get("/usage.csv", summary="The same, as a spreadsheet file")
def get_usage_csv(month: str | None = None, user: PrivateUser = Depends(get_current_user), session: Session = Depends(generate_session)) -> Response:
    group = _workspace(user, session)
    start = _month(month)
    label = start.strftime("%Y-%m")
    body = usage.as_csv(label, usage.by_person(session, group.id, start))
    return Response(body, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="site-usage-{label}.csv"'})
