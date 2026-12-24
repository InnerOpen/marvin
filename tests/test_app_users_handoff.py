# ruff: noqa: F811
"""Handing a hosted sign-in over to a site's own server: a one-time code, for the site's own address, spent with the site's API client for a
separate session of the site's own."""

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from marvin.core.permissions import Permissions
from marvin.db.models.app_users import AppAccounts, AppHandoffCodes, AppSessions
from marvin.db.models.platform.api_clients import APIClients
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.repos.all_repositories import get_repositories
from marvin.schemas.platform.api_clients import APIClientCreate
from marvin.services.app_users import service
from marvin.services.platform_policy import site_users
from tests.test_app_users import PASSWORD, SITE, _call, _make_account, _sign_in, _user, mailbox, other, site  # noqa: F401
from tests.test_app_users_hosted import _hosted, _hosted_account

CALLBACK = f"{SITE}/auth/callback"


def _hosted_in(db, site, mailbox, email="alice@t.test"):
    _hosted_account(db, site, mailbox, email=email)
    return _hosted(site, "POST", "/sign-in", json={"email": email, "password": PASSWORD}).json()["sessionToken"]


def _handoff(site, hosted_token, redirect=CALLBACK, state="s-123"):
    return _hosted(site, "POST", "/handoff", session_token=hosted_token, json={"redirectUri": redirect, "state": state})


def _code(res):
    assert res.status_code == 200, res.text
    return parse_qs(urlparse(res.json()["location"]).query)["code"][0]


def _exchange(site, code, redirect=CALLBACK):
    return _call(site, "POST", "/exchange", json={"code": code, "redirectUri": redirect})


def test_a_hosted_sign_in_becomes_a_sign_in_of_the_sites_own_and_is_itself_spent(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    res = _handoff(site, hosted)
    location = urlparse(res.json()["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == CALLBACK
    query = parse_qs(location.query)
    assert query["state"] == ["s-123"] and len(query["code"][0]) >= 32  # the site's own state, untouched

    spent = _exchange(site, query["code"][0])
    assert spent.status_code == 200, spent.text
    own = spent.json()["sessionToken"]
    assert own.startswith("marvin_ap_") and own != hosted
    assert _call(site, "GET", "/me", session_token=own).json()["email"] == "alice@t.test"
    assert spent.json()["me"]["kind"] == "account"

    # the hosted sign-in did its work and is gone: the site cannot end it, so it must not be left to sign the next person in at a shared computer
    assert _hosted(site, "GET", "/me", session_token=hosted).status_code == 401
    assert _handoff(site, hosted).status_code == 401
    assert _call(site, "POST", "/sign-out", session_token=own).status_code == 200
    assert _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).status_code == 200  # asks for the password again


def test_a_code_works_once_and_only_for_the_address_it_was_sent_to(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    code = _code(_handoff(site, hosted))
    assert _exchange(site, code).status_code == 200
    assert _exchange(site, code).status_code == 400  # spent

    hosted = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).json()["sessionToken"]
    code = _code(_handoff(site, hosted))
    assert _exchange(site, code, redirect=f"{SITE}/somewhere/else").status_code == 400
    assert _exchange(site, code).status_code == 400  # a wrong try spends it too: nothing to guess at


def test_a_code_expires_and_is_not_stored_as_given(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    code = _code(_handoff(site, hosted))
    row = db_session.query(AppHandoffCodes).filter_by(workspace_id=site.gid).one()
    assert code not in (row.token_hash, row.redirect_uri) and len(row.token_hash) == 64
    assert row.expires_at - datetime.now(UTC) <= timedelta(seconds=site_users().handoff_seconds + 5)
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    assert _exchange(site, code).status_code == 400


def test_nothing_is_sent_to_an_address_that_is_not_the_sites_own(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    for bad in (
        "https://evil.test/auth/callback",
        "https://site.test.evil.test/cb",
        "http://site.test/cb",  # not the site's scheme
        "https://site.test:8443/cb",  # not its port
        "https://user:pw@site.test/cb",
        "https://site.test/cb#fragment",
        "https://site.test\\@evil.test/cb",
        "https://site.test/cb with space",
        "//evil.test/cb",
        "/auth/callback",
        "javascript:alert(1)",
        "",
        "https://site.test/" + "a" * 1100,
        "https://site.test:x/cb",  # a port that is not a number is a refusal, not a server error
        "https://site.test:99999/cb",
        "https://site.test:0/cb",
        "https://[::1/cb",
        "https://site.test/cb?code=EVIL",  # the code and state are the ones added, never the caller's
        "https://site.test/cb?next=1&state=EVIL",
    ):
        assert _handoff(site, hosted, redirect=bad).status_code == 422, bad
    assert db_session.query(AppHandoffCodes).filter_by(workspace_id=site.gid).count() == 0
    # and a query string on the site's own page is kept
    kept = _handoff(site, hosted, redirect=f"{CALLBACK}?next=%2Fprojects").json()["location"]
    assert parse_qs(urlparse(kept).query)["next"] == ["/projects"]


def test_a_site_with_no_address_has_nowhere_to_send_anyone(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    service.save_settings(db_session, site.gid, site_url=None, site_url_given=True)
    assert _handoff(site, hosted).status_code == 409


def test_each_side_of_the_hand_over_answers_only_to_its_own_caller(db_session, site, other, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    code = _code(_handoff(site, hosted))
    # the exchange is not on the hosted pages' routes: it needs the site's API client
    assert _hosted(site, "POST", "/exchange", json={"code": code, "redirectUri": CALLBACK}).status_code == 404
    from fastapi.testclient import TestClient

    from marvin.app import app

    assert TestClient(app).post(f"/api/app-users/{site.slug}/exchange", json={"code": code, "redirectUri": CALLBACK}).status_code in (401, 403)
    # another site's client cannot spend it, and asking the hand-over of a session on the site's own routes is refused
    assert _call(other, "POST", "/exchange", json={"code": code, "redirectUri": CALLBACK}).status_code == 400
    assert _call(site, "POST", "/handoff", session_token=hosted, json={"redirectUri": CALLBACK}).status_code == 404
    assert _exchange(site, code).status_code == 200  # still good for the right caller: the wrong ones did not spend it


def test_a_code_dies_with_the_hosted_sign_in_it_came_from(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    code = _code(_handoff(site, hosted))
    _hosted(site, "POST", "/sign-out", session_token=hosted)
    assert _exchange(site, code).status_code == 400


def test_a_disabled_account_gets_no_sign_in_from_a_code_it_already_had(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    code = _code(_handoff(site, hosted))
    account = db_session.query(AppAccounts).filter_by(workspace_id=site.gid).one()
    account.status = "disabled"
    db_session.commit()
    assert _exchange(site, code).status_code == 400


def test_the_thirty_day_limit_carries_over_to_the_new_sign_in(db_session, site, mailbox):
    hosted = _hosted_in(db_session, site, mailbox)
    code = _code(_handoff(site, hosted))
    source = db_session.query(AppSessions).filter_by(workspace_id=site.gid).one()
    started = datetime.now(UTC) - timedelta(days=site_users().session_max_days - 1)
    source.created_at = started
    db_session.commit()
    spent = _exchange(site, code).json()
    ends = datetime.fromisoformat(spent["expiresAt"])
    assert ends <= started + timedelta(days=site_users().session_max_days, seconds=5)  # a day left, not a fresh week


def _member_in(site):
    """A team member's sign-in, made through the site's own server (the hosted pages do not take member passwords)."""
    return _call(site, "POST", "/sign-in", json={"email": "staff@t.test", "password": PASSWORD}).json()["sessionToken"]


def test_a_team_member_hands_over_as_a_member_and_loses_it_with_the_membership(db_session, site):
    _user(db_session, "staff@t.test", member_of=[site.gid], role=WorkspaceRole.EDITOR, ws=site)
    spent = _exchange(site, _code(_handoff(site, _member_in(site))))
    assert spent.status_code == 200 and spent.json()["me"]["kind"] == "user" and spent.json()["me"]["role"] == "EDITOR"
    own = spent.json()["sessionToken"]
    assert _call(site, "GET", "/me", session_token=own).status_code == 200

    code = _code(_handoff(site, _member_in(site)))
    db_session.query(WorkspaceMembers).filter_by(group_id=site.gid).delete()
    db_session.commit()
    assert _exchange(site, code).status_code == 400
    assert _call(site, "GET", "/me", session_token=own).status_code == 401


def test_the_hosted_about_tells_the_sites_address_for_a_link_back(db_session, site):
    assert _hosted(site, "GET", "/about").json()["siteUrl"] == SITE


# --- passing a person on to another app of the workspace ----------------------------------------------------------------------

APP = "https://cutter.test"
ARRIVE = f"{APP}/auth/arrive"


def _app_client(db, site, origin=APP, *, signin=True, **extra):
    """A second API client of the workspace for an app of its own at `origin`. Returns its token."""
    perms = {**({Permissions.APP_SIGNIN: True} if signin else {}), **({"app:origin": origin} if origin is not None else {}), **extra}
    return get_repositories(db, group_id=site.gid).api_clients.create(APIClientCreate(name=f"app {uuid.uuid4().hex[:8]}", permissions=perms)).token


def _site_in(db, site, mailbox):
    _make_account(db, site, mailbox)
    return _sign_in(site).json()["sessionToken"]


def _pass_on(site, token, redirect=ARRIVE, state="s-9"):
    return _call(site, "POST", "/pass-on", session_token=token, json={"redirectUri": redirect, "state": state})


def _spend(site, app_token, code, redirect=ARRIVE):
    return _call(site, "POST", "/exchange", token=app_token, json={"code": code, "redirectUri": redirect})


def test_a_person_signed_in_to_the_site_is_passed_on_to_the_app_and_stays_signed_in_to_the_site(db_session, site, mailbox):
    app_token = _app_client(db_session, site)
    mine = _site_in(db_session, site, mailbox)
    res = _pass_on(site, mine)
    location = urlparse(res.json()["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == ARRIVE
    query = parse_qs(location.query)
    assert query["state"] == ["s-9"]  # the app's own, untouched

    spent = _spend(site, app_token, query["code"][0])
    assert spent.status_code == 200, spent.text
    theirs = spent.json()["sessionToken"]
    assert theirs.startswith("marvin_ap_") and theirs != mine
    assert _call(site, "GET", "/me", session_token=theirs, token=app_token).json()["email"] == "alice@t.test"
    assert _call(site, "GET", "/me", session_token=mine).json()["email"] == "alice@t.test"  # the site's own sign-in is left alone
    assert _spend(site, app_token, query["code"][0]).status_code == 400  # once


def test_the_new_sign_in_carries_the_original_date_and_ends_with_the_site_sign_in_that_made_it_never(db_session, site, mailbox):
    app_token = _app_client(db_session, site)
    mine = _site_in(db_session, site, mailbox)
    source = db_session.query(AppSessions).filter_by(workspace_id=site.gid).one()
    started = datetime.now(UTC) - timedelta(days=site_users().session_max_days - 1)
    source.created_at = started
    db_session.commit()
    spent = _spend(site, app_token, _code(_pass_on(site, mine))).json()
    assert datetime.fromisoformat(spent["expiresAt"]) <= started + timedelta(days=site_users().session_max_days, seconds=5)


def test_a_person_is_only_passed_on_to_a_page_at_an_address_an_app_of_the_workspace_has_given(db_session, site, mailbox):
    _app_client(db_session, site)
    mine = _site_in(db_session, site, mailbox)
    for bad in (
        f"{SITE}/auth/arrive",  # the site's own address is not an app's
        "https://evil.test/auth/arrive",
        "https://cutter.test.evil.test/auth/arrive",
        "http://cutter.test/auth/arrive",
        "https://cutter.test:8443/auth/arrive",
        "https://user:pw@cutter.test/auth/arrive",
        "https://cutter.test/auth/arrive#x",
        "https://cutter.test/auth/arrive?code=mine",
        "https://cutter.test/auth\\arrive",
    ):
        assert _pass_on(site, mine, bad).status_code == 422, bad
    assert db_session.query(AppHandoffCodes).filter_by(workspace_id=site.gid).count() == 0
    assert _pass_on(site, mine, f"{APP}/anything?x=1").status_code == 200


def test_a_client_that_cannot_sign_people_in_or_is_switched_off_is_no_destination(db_session, site, mailbox):
    mine = _site_in(db_session, site, mailbox)
    _app_client(db_session, site, "https://nosignin.test", signin=False)
    _app_client(db_session, site, "not an address")
    _app_client(db_session, site, 42)
    off = _app_client(db_session, site, "https://off.test")
    db_session.query(APIClients).filter(
        APIClients.group_id == site.gid, APIClients.permissions["app:origin"].as_string() == "https://off.test"
    ).update({"enabled": False}, synchronize_session=False)
    db_session.commit()
    assert off
    for bad in ("https://nosignin.test/a", "https://off.test/a", "not an address", "https://other.test/a"):
        assert _pass_on(site, mine, bad).status_code == 422, bad


def test_a_code_is_for_the_kind_of_caller_it_was_made_for(db_session, site, mailbox):
    app_token = _app_client(db_session, site)
    mine = _site_in(db_session, site, mailbox)
    code = _code(_pass_on(site, mine))
    assert _exchange(site, code, ARRIVE).status_code == 400  # the site's own client cannot spend the app's code
    code = _code(_pass_on(site, mine))
    assert _spend(site, app_token, code, redirect=f"{APP}/elsewhere").status_code == 400  # nor the app one for another page
    assert _spend(site, app_token, code).status_code == 400  # a wrong try spends it

    other_app = _app_client(db_session, site, "https://second.test")
    code = _code(_pass_on(site, mine))
    assert _spend(site, other_app, code).status_code == 400  # nor can another app's client

    hosted = _hosted_account(db_session, site, mailbox, email="bob@t.test") or None
    hosted_token = _hosted(site, "POST", "/sign-in", json={"email": "bob@t.test", "password": PASSWORD}).json()["sessionToken"]
    assert hosted is None or hosted
    hosted_code = _code(_handoff(site, hosted_token))
    assert _spend(site, app_token, hosted_code, redirect=CALLBACK).status_code == 400  # an app cannot spend a hosted code for the site
    assert _hosted(site, "GET", "/me", session_token=hosted_token).status_code == 200  # (and that did not end the hosted sign-in)


def test_passing_on_needs_the_site_client_and_a_sign_in_and_is_not_on_the_hosted_pages(db_session, site, mailbox):
    app_token = _app_client(db_session, site)
    mine = _site_in(db_session, site, mailbox)
    assert _call(site, "POST", "/pass-on", json={"redirectUri": ARRIVE}).status_code == 401  # no sign-in
    assert _call(site, "POST", "/pass-on", token="marvin_sk_nope", session_token=mine, json={"redirectUri": ARRIVE}).status_code in (401, 403)
    assert _hosted(site, "POST", "/pass-on", session_token=mine, json={"redirectUri": ARRIVE}).status_code == 404
    assert _call(site, "POST", "/exchange", token=app_token, json={"code": "x" * 40, "redirectUri": ARRIVE}).status_code == 400


def test_a_code_for_an_app_dies_with_the_site_sign_in_it_came_from_and_with_a_disabled_account(db_session, site, mailbox):
    app_token = _app_client(db_session, site)
    mine = _site_in(db_session, site, mailbox)
    code = _code(_pass_on(site, mine))
    _call(site, "POST", "/sign-out", session_token=mine)
    assert _spend(site, app_token, code).status_code == 400

    mine = _sign_in(site).json()["sessionToken"]
    code = _code(_pass_on(site, mine))
    db_session.query(AppAccounts).filter_by(workspace_id=site.gid).one().status = "disabled"
    db_session.commit()
    assert _spend(site, app_token, code).status_code == 400
