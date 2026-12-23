# ruff: noqa: F811
"""Admin polish: an invitation's link when its email could not be sent, inviting several people, an admin sending a person a reset email (never
the link itself), a welcome email, and demoting a member as an event."""

import pytest

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppAccounts
from marvin.db.models.platform.event_log import EventLogModel
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.app_users import service
from marvin.services.platform_policy import security
from tests.test_app_users import PASSWORD, _admin, _call, _make_account, _sign_in, _token_in, _user, mailbox, site  # noqa: F401
from tests.test_app_users_events_usage import sent  # noqa: F401
from tests.test_app_users_hosted import _hosted

BASE = "/api/groups/app-users"


def _post(site, path, json=None, role=WorkspaceRole.ADMIN):
    client = _admin(site, role)
    try:
        return client.post(f"{BASE}{path}", json=json)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def mail_down(monkeypatch):
    monkeypatch.setattr(service.mailer, "deliver", lambda kind, to, link, name: False)


# --- the link, when the email could not go ----------------------------------------------------------------------------------


def test_an_invitation_that_went_by_email_also_gives_the_admin_the_same_link(db_session, site, mailbox):
    res = _post(site, "/invites", {"email": "new@t.test"})
    body = res.json()
    assert res.status_code == 201 and body["message"] == "Invitation sent." and body["error"] is False
    assert mailbox[-1].to == "new@t.test" and body["link"] == mailbox[-1].link  # the one in the email, not a second one
    # and it is the real link: it makes the account
    accepted = _call(site, "POST", "/accept-invite", json={"token": _token_in(body["link"]), "password": PASSWORD})
    assert accepted.status_code == 201


def test_an_invitation_that_could_not_be_emailed_says_so_and_gives_the_link(db_session, site, mail_down):
    res = _post(site, "/invites", {"email": "new@t.test"}).json()
    assert res["error"] is True and "could not be sent" in res["message"]
    assert res["link"].startswith("https://site.test/accept-invite?token=")
    # and it is the real link: it makes the account
    accepted = _call(site, "POST", "/accept-invite", json={"token": _token_in(res["link"]), "password": PASSWORD})
    assert accepted.status_code == 201


# --- several at once ----------------------------------------------------------------------------------------------------------


def test_several_people_are_invited_at_once_and_each_gets_its_own_answer(db_session, site, mailbox):
    _make_account(db_session, site, mailbox, email="have@t.test")
    _user(db_session, "staff@t.test", member_of=[site.gid], role=WorkspaceRole.EDITOR, ws=site)
    sent_before = len(mailbox)
    res = _post(
        site, "/invites/bulk", {"emails": ["New@t.test", "new@t.test", " other@t.test ", "have@t.test", "staff@t.test", "not-an-email", "  "]}
    )
    assert res.status_code == 201, res.text
    body = res.json()
    got = {r["email"]: r["status"] for r in body["results"]}
    assert got == {"new@t.test": "sent", "other@t.test": "sent", "have@t.test": "exists", "staff@t.test": "member", "not-an-email": "invalid"}
    assert body["sent"] == 2 and body["problems"] == 3
    assert [m.to for m in mailbox[sent_before:]] == ["new@t.test", "other@t.test"]  # a repeated address is one invitation


def test_a_bulk_invitation_that_could_not_be_emailed_gives_each_link(db_session, site, mail_down):
    body = _post(site, "/invites/bulk", {"emails": ["a@t.test", "b@t.test"]}).json()
    assert [r["status"] for r in body["results"]] == ["not_sent", "not_sent"] and all(r["link"] for r in body["results"])
    assert body["sent"] == 0 and body["problems"] == 2


def test_a_bulk_invitation_is_at_most_fifty_and_for_admins(db_session, site, mailbox):
    assert _post(site, "/invites/bulk", {"emails": [f"p{i}@t.test" for i in range(51)]}).status_code == 422
    assert _post(site, "/invites/bulk", {"emails": []}).status_code == 422
    assert _post(site, "/invites/bulk", {"emails": ["a@t.test"]}, role=WorkspaceRole.AUTHOR).status_code == 403


# --- a reset email from an admin ----------------------------------------------------------------------------------------------


def _account_id(db, site, email="alice@t.test"):
    return db.query(AppAccounts).filter_by(workspace_id=site.gid, email=email).one().id


def test_an_admin_sends_a_reset_email_to_the_persons_own_address_and_never_sees_the_link(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    res = _post(site, f"/accounts/{_account_id(db_session, site)}/send-reset")
    assert res.status_code == 200, res.text
    assert res.json() == {"message": "A reset email was sent to the person's own address.", "error": False, "link": None}
    mail = mailbox[-1]
    assert mail.kind == "reset" and mail.to == "alice@t.test"
    assert "token" not in str(res.json())  # the link went to the person, not to the admin
    new = "a-brand-new-passphrase"
    assert _call(site, "POST", "/reset-password", json={"token": _token_in(mail.link), "password": new}).status_code == 200
    assert _sign_in(site, password=new).status_code == 200


def test_the_reset_from_an_admin_says_so_when_the_email_could_not_be_sent_and_gives_no_link(db_session, site, mailbox, monkeypatch):
    _make_account(db_session, site, mailbox)
    monkeypatch.setattr(service.mailer, "deliver", lambda kind, to, link, name: False)
    body = _post(site, f"/accounts/{_account_id(db_session, site)}/send-reset").json()
    assert body["error"] is True and body["link"] is None


def test_a_reset_email_is_refused_for_a_disabled_or_unknown_account_and_is_capped_per_address(db_session, site, mailbox):
    import uuid

    _make_account(db_session, site, mailbox)
    aid = _account_id(db_session, site)
    assert _post(site, f"/accounts/{uuid.uuid4()}/send-reset").status_code == 404
    for _ in range(security("SECURITY_PASSWORD_RESET_MAX_PER_HOUR")):
        _post(site, f"/accounts/{aid}/send-reset")
    assert _post(site, f"/accounts/{aid}/send-reset").status_code == 429
    service.set_account_status(db_session, site.gid, aid, "disabled")
    assert _post(site, f"/accounts/{aid}/send-reset").status_code == 409
    assert _post(site, f"/accounts/{aid}/send-reset", role=WorkspaceRole.AUTHOR).status_code == 403


# --- a welcome ----------------------------------------------------------------------------------------------------------------


def test_a_new_person_gets_a_welcome_email_with_where_to_sign_in(db_session, site, mailbox):
    _make_account(db_session, site, mailbox)
    welcome = [m for m in mailbox if m.kind == "welcome"]
    assert len(welcome) == 1 and welcome[0].to == "alice@t.test" and welcome[0].link == "https://site.test/sign-in"


def test_the_welcome_points_at_the_hosted_page_when_the_site_has_no_pages_of_its_own(db_session, site, mailbox):
    service.save_settings(db_session, site.gid, site_url=None, site_url_given=True)
    service.invite(db_session, db_session.get(type(site.group), site.gid), "hosted@t.test", None)
    res = _hosted(site, "POST", "/accept-invite", json={"token": _token_in(mailbox[-1].link), "password": PASSWORD})
    assert res.status_code == 201
    welcome = [m for m in mailbox if m.kind == "welcome"][-1]
    assert welcome.link.endswith(f"/site/{site.slug}/sign-in")


# --- demoting is an event -----------------------------------------------------------------------------------------------------


def test_turning_a_member_into_a_site_account_is_an_event_naming_the_account_and_the_admin(db_session, site, sent):
    uid = _user(db_session, "dana@t.test", member_of=[site.gid], role=WorkspaceRole.EDITOR, ws=site)
    assert _post(site, f"/members/{uid}/to-account", role=WorkspaceRole.OWNER).status_code == 200
    event = next(e for e in sent if e.event_type.name == "app_account_demoted")
    account = db_session.query(AppAccounts).filter_by(workspace_id=site.gid, email="dana@t.test").one()
    assert event.entity_id == account.id and event.document_data.account_id == account.id
    assert "dana@t.test" not in str(event.document_data)  # ids only, never the address
    assert db_session.query(EventLogModel).filter_by(event_type="app_account_demoted", workspace_id=site.gid).count() == 1
