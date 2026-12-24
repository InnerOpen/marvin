"""Site sign-in routes. Every call carries the site's API client (``Authorization: Bearer marvin_sk_...``, with the
``app:signin`` permission); calls that need a person also carry their session in ``X-App-Session``."""

from dataclasses import replace

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from marvin.db.db_setup import generate_session
from marvin.schemas.app_users import (
    AcceptInvite,
    AppAbout,
    AppChangePassword,
    AppMe,
    AppUpdateProfile,
    EmailOnly,
    ExchangeRequest,
    HandoffLocation,
    HandoffRequest,
    ResetPasswordRequest,
    SessionOut,
    SignInRequest,
)
from marvin.schemas.response.responses import SuccessResponse
from marvin.services.app_users import events as site_events
from marvin.services.app_users import service
from marvin.services.app_users.throttle import AppThrottle
from marvin.services.event_bus_service.event_bus_service import EventBusService
from marvin.services.security.login_throttle import Throttled

from .deps import app_context, app_principal, is_hosted, visitor_ip

router = APIRouter(prefix="/{workspace_slug}", tags=["app-users"])


def _me(p: service.Principal) -> AppMe:
    return AppMe(kind=p.kind, id=p.id, email=p.email, full_name=p.full_name, role=p.role, workspace_id=p.workspace_id, expires_at=p.expires_at)


def _too_many(e: Throttled) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many sign-in attempts. Try again in {e.minutes} minute{'s' if e.minutes != 1 else ''}.",
        headers={"Retry-After": str(e.retry_after)},
    )


@router.get("/about", summary="The site's name, for a sign-in page (404 when this site has sign-in off)")
def about(context: tuple = Depends(app_context), session: Session = Depends(generate_session)) -> AppAbout:
    _client, group, _perms = context
    service.require_enabled(session, group.id)
    settings = service.get_settings(session, group.id)
    return AppAbout(name=group.name, site_url=settings.site_url if settings else None)


@router.post("/accept-invite", status_code=status.HTTP_201_CREATED, summary="Create an account from an emailed invitation")
def accept_invite(
    body: AcceptInvite,
    background: BackgroundTasks,
    context: tuple = Depends(app_context),
    session: Session = Depends(generate_session),
    bus: EventBusService = Depends(EventBusService.as_dependency),
) -> SuccessResponse:
    _client, group, _perms = context
    account = service.accept_invite(session, group, body.token, body.password, body.full_name)
    site_events.signed_up(bus, group, account.id)
    # A welcome to the person's own address, after the answer (a slow mail server must not slow it): where to sign in.
    background.add_task(
        service.mailer.deliver, "welcome", account.email, service.page_url(service.get_settings(session, group.id), group, "sign-in"), group.name
    )
    return SuccessResponse(message="Your account is ready. You can sign in.")


@router.post("/sign-in", summary="Sign in to the site")
def sign_in(
    request: Request,
    body: SignInRequest,
    context: tuple = Depends(app_context),
    session: Session = Depends(generate_session),
) -> SessionOut:
    _client, group, _perms = context
    # Sent at once, not as a background task: the answer to a lock is an error response, which carries no background work.
    bus = EventBusService(bg_tasks=None, session=session)
    ip = visitor_ip(request)
    try:
        token, principal = service.sign_in(
            session,
            group,
            body.email,
            body.password,
            ip,
            AppThrottle(session, group.id),
            on_locked=lambda account_id: site_events.locked(bus, group, account_id),
            members=not is_hosted(request),  # a team member signs in on the site itself, with their own login
        )
    except Throttled as e:
        raise _too_many(e) from None
    return SessionOut(session_token=token, expires_at=principal.expires_at, me=_me(principal))


@router.post("/sign-out", summary="End this sign-in")
def sign_out(principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> SuccessResponse:
    service.end_session(session, principal.session_id)
    return SuccessResponse(message="Signed out.")


@router.post("/refresh", summary="Swap this sign-in for a fresh one")
def refresh(principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> SessionOut:
    token, fresh = service.refresh_session(session, principal)
    return SessionOut(session_token=token, expires_at=fresh.expires_at, me=_me(fresh))


@router.get("/me", summary="Who is signed in")
def me(principal: service.Principal = Depends(app_principal)) -> AppMe:
    return _me(principal)


@router.patch("/me", summary="Change my name")
def update_me(body: AppUpdateProfile, principal: service.Principal = Depends(app_principal), session: Session = Depends(generate_session)) -> AppMe:
    account = service.update_profile(session, principal, body.full_name)
    return _me(replace(principal, full_name=account.full_name))


@router.post("/me/password", summary="Change my password, given the current one; my other sign-ins end")
def change_my_password(
    request: Request,
    body: AppChangePassword,
    context: tuple = Depends(app_context),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> SuccessResponse:
    _client, group, _perms = context
    try:
        service.change_password(session, principal, body.current_password, body.new_password, visitor_ip(request), AppThrottle(session, group.id))
    except Throttled as e:
        raise _too_many(e) from None
    return SuccessResponse(message="Your password has been changed. Your other sign-ins have ended.")


@router.post("/handoff", summary="Where to send me so the site's own server can take over my sign-in (the hosted pages only)")
def handoff(
    request: Request,
    body: HandoffRequest,
    context: tuple = Depends(app_context),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> HandoffLocation:
    if not is_hosted(request):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    _client, group, _perms = context
    return HandoffLocation(location=service.issue_handoff(session, group, principal, body.redirect_uri, body.state))


@router.post("/pass-on", summary="Where to send me so another app of this site can sign me in too (the site's server only)")
def pass_on(
    request: Request,
    body: HandoffRequest,
    context: tuple = Depends(app_context),
    principal: service.Principal = Depends(app_principal),
    session: Session = Depends(generate_session),
) -> HandoffLocation:
    if is_hosted(request):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    _client, group, _perms = context
    return HandoffLocation(location=service.pass_on(session, group, principal, body.redirect_uri, body.state))


@router.post("/exchange", summary="Spend the one-time code a visitor came back with for a sign-in of the site's own (the site's server only)")
def exchange(
    request: Request,
    body: ExchangeRequest,
    context: tuple = Depends(app_context),
    session: Session = Depends(generate_session),
) -> SessionOut:
    if is_hosted(request):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")  # only with the site's API client
    client, group, _perms = context
    token, principal = service.exchange_handoff(session, group, body.code, body.redirect_uri, client)
    return SessionOut(session_token=token, expires_at=principal.expires_at, me=_me(principal))


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED, summary="Email a password reset link")
def forgot_password(
    request: Request,
    body: EmailOnly,
    background: BackgroundTasks,
    context: tuple = Depends(app_context),
    session: Session = Depends(generate_session),
) -> SuccessResponse:
    _client, group, _perms = context
    mail = service.forgot_password(session, group, body.email, visitor_ip(request), AppThrottle(session, group.id))
    if mail is not None:
        background.add_task(service.mailer.deliver, *mail)  # after the answer: a slow mail server must not tell anyone there was an account
    return SuccessResponse(message="If there is an account for that email, a reset link has been sent.")


@router.post("/reset-password", summary="Choose a new password from an emailed link")
def reset_password(
    body: ResetPasswordRequest, context: tuple = Depends(app_context), session: Session = Depends(generate_session)
) -> SuccessResponse:
    _client, group, _perms = context
    service.reset_password(session, group, body.token, body.password)
    return SuccessResponse(message="Your password has been changed. Sign in with it.")
