# ruff: noqa: F811
"""A signed-in person changes their own name and password. Only a site account does: a team member's are their Marvin profile's."""

from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.platform_policy import security
from tests.test_app_users import PASSWORD, _call, _make_account, _sign_in, _user, mailbox, site  # noqa: F401

NEW = "a-brand-new-passphrase"


def _signed_in(db, site, mailbox, email="alice@t.test"):
    _make_account(db, site, mailbox, email=email)
    return _sign_in(site, email).json()["sessionToken"]


def test_a_person_changes_their_name_and_clears_it(db_session, site, mailbox):
    token = _signed_in(db_session, site, mailbox)
    res = _call(site, "PATCH", "/me", session_token=token, json={"fullName": "  Alice Archer "})
    assert res.status_code == 200 and res.json()["fullName"] == "Alice Archer"
    assert _call(site, "GET", "/me", session_token=token).json()["fullName"] == "Alice Archer"
    assert _call(site, "PATCH", "/me", session_token=token, json={"fullName": "  "}).json()["fullName"] is None
    assert _call(site, "PATCH", "/me", session_token=token, json={"fullName": "x" * 300}).status_code == 422
    assert _call(site, "PATCH", "/me", json={"fullName": "x"}).status_code == 401  # needs a sign-in


def test_the_email_cannot_be_changed_here(db_session, site, mailbox):
    token = _signed_in(db_session, site, mailbox)
    _call(site, "PATCH", "/me", session_token=token, json={"fullName": "A", "email": "other@t.test"})
    assert _call(site, "GET", "/me", session_token=token).json()["email"] == "alice@t.test"


def test_a_new_password_needs_the_current_one_and_ends_the_other_sign_ins(db_session, site, mailbox):
    here = _signed_in(db_session, site, mailbox)
    elsewhere = _sign_in(site).json()["sessionToken"]
    res = _call(site, "POST", "/me/password", session_token=here, json={"currentPassword": PASSWORD, "newPassword": NEW})
    assert res.status_code == 200, res.text
    assert _call(site, "GET", "/me", session_token=here).status_code == 200  # this sign-in stays
    assert _call(site, "GET", "/me", session_token=elsewhere).status_code == 401  # the other one ends
    assert _sign_in(site, password=PASSWORD).status_code == 401
    assert _sign_in(site, password=NEW).status_code == 200


def test_a_wrong_current_password_changes_nothing_and_counts_toward_a_lock(db_session, site, mailbox):
    token = _signed_in(db_session, site, mailbox)
    wrong = _call(site, "POST", "/me/password", session_token=token, json={"currentPassword": "not-it-at-all", "newPassword": NEW})
    assert wrong.status_code == 403
    assert _sign_in(site, password=PASSWORD).status_code == 200  # the old password still works
    for _ in range(security("SECURITY_MAX_LOGIN_ATTEMPTS")):
        _call(site, "POST", "/me/password", session_token=token, json={"currentPassword": "not-it-at-all", "newPassword": NEW})
    locked = _call(site, "POST", "/me/password", session_token=token, json={"currentPassword": PASSWORD, "newPassword": NEW})
    assert locked.status_code == 429  # a stolen session cannot be used to guess the password


def test_a_short_new_password_is_refused(db_session, site, mailbox):
    token = _signed_in(db_session, site, mailbox)
    res = _call(site, "POST", "/me/password", session_token=token, json={"currentPassword": PASSWORD, "newPassword": "short"})
    assert res.status_code == 422
    assert _sign_in(site, password=PASSWORD).status_code == 200


def test_a_reset_link_sent_before_the_change_no_longer_works(db_session, site, mailbox):
    token = _signed_in(db_session, site, mailbox)
    _call(site, "POST", "/forgot-password", json={"email": "alice@t.test"})
    link_token = [m for m in mailbox if m.kind == "reset"][-1].link.split("token=")[1]
    _call(site, "POST", "/me/password", session_token=token, json={"currentPassword": PASSWORD, "newPassword": NEW})
    assert _call(site, "POST", "/reset-password", json={"token": link_token, "password": "another-passphrase-1"}).status_code == 400


def test_a_team_member_is_pointed_to_marvin_for_these(db_session, site):
    uid = _user(db_session, "staff@t.test", member_of=[site.gid], role=WorkspaceRole.EDITOR, ws=site)
    token = _call(site, "POST", "/sign-in", json={"email": "staff@t.test", "password": PASSWORD}).json()["sessionToken"]
    assert uid
    assert _call(site, "PATCH", "/me", session_token=token, json={"fullName": "New Name"}).status_code == 409
    assert _call(site, "POST", "/me/password", session_token=token, json={"currentPassword": PASSWORD, "newPassword": NEW}).status_code == 409
