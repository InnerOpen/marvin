# ruff: noqa: F811
"""The sign-in Marvin hosts for a workspace: the same routes as a site's own server uses, at /api/app-users-hosted/{slug}, with no API client.
Nothing is reachable for a workspace that has sign-in off (or does not exist), and the emailed links go to Marvin's own pages unless the site
has given the address of pages of its own."""

from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.config import get_app_settings
from marvin.services.app_users import service
from marvin.services.platform_policy import security
from tests.test_app_users import PASSWORD, SITE, _call, _site, _token_in, mailbox, other, site  # noqa: F401


def _hosted(site, method, path, *, session_token=None, json=None, headers=None, slug=None):
    h = dict(headers or {})
    if session_token:
        h["X-App-Session"] = session_token
    return TestClient(app).request(method, f"/api/app-users-hosted/{slug or site.slug}{path}", json=json, headers=h)


def _hosted_account(db, site, mailbox, email="alice@t.test"):
    service.invite(db, db.get(type(site.group), site.gid), email, None)
    res = _hosted(site, "POST", "/accept-invite", json={"token": _token_in(mailbox[-1].link), "password": PASSWORD, "fullName": "Alice"})
    assert res.status_code == 201, res.text


def test_a_person_signs_up_in_signs_out_with_no_client_token_at_all(db_session, site, mailbox):
    _hosted_account(db_session, site, mailbox)
    signed = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD})
    assert signed.status_code == 200, signed.text
    token = signed.json()["sessionToken"]
    assert token.startswith("marvin_ap_")
    assert _hosted(site, "GET", "/me", session_token=token).json()["email"] == "alice@t.test"
    assert _hosted(site, "POST", "/sign-out", session_token=token).status_code == 200
    assert _hosted(site, "GET", "/me", session_token=token).status_code == 401
    assert _hosted(site, "GET", "/me").status_code == 401  # no session, no one


def test_a_session_from_the_hosted_pages_is_the_same_session_a_sites_server_sees(db_session, site, mailbox):
    _hosted_account(db_session, site, mailbox)
    token = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).json()["sessionToken"]
    assert _call(site, "GET", "/me", session_token=token).json()["email"] == "alice@t.test"


def test_nothing_is_there_for_a_workspace_with_sign_in_off_or_one_that_does_not_exist(db_session, site):
    service.save_settings(db_session, site.gid, signin_enabled=False)
    off = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD})
    missing = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}, slug="no-such-workspace-anywhere")
    assert off.status_code == missing.status_code == 404
    assert off.json() == missing.json()  # the answer says nothing about which workspaces exist
    assert _hosted(site, "POST", "/forgot-password", json={"email": "a@t.test"}).status_code == 404


def test_a_hosted_session_belongs_to_one_workspace(db_session, site, other, mailbox):
    _hosted_account(db_session, site, mailbox)
    token = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).json()["sessionToken"]
    assert _hosted(other, "GET", "/me", session_token=token).status_code == 401


def test_the_hosted_routes_count_failures_by_the_real_address_not_a_header_the_caller_wrote(db_session, site):
    limit = security("SECURITY_LOGIN_IP_MAX_FAILURES")
    codes = [
        _hosted(
            site,
            "POST",
            "/sign-in",
            json={"email": f"nobody{i}@t.test", "password": "wrong-wrong-wrong"},
            headers={"X-App-Visitor-IP": f"198.51.100.{i % 250}"},
        ).status_code
        for i in range(limit + 2)
    ]
    assert 429 in codes  # one caller varying the header is still one address


def test_the_site_servers_routes_still_need_its_client_token(db_session, site):
    res = TestClient(app).post(f"/api/app-users/{site.slug}/sign-in", json={"email": "a@t.test", "password": PASSWORD})
    assert res.status_code in (401, 403)


def test_emailed_links_go_to_the_hosted_pages_unless_the_site_has_pages_of_its_own(db_session, site, mailbox):
    group = db_session.get(type(site.group), site.gid)
    base = get_app_settings().BASE_URL.rstrip("/")
    service.invite(db_session, group, "own@t.test", None)
    assert mailbox[-1].link.startswith(f"{SITE}/accept-invite?token=")  # the site said it has its own pages
    service.save_settings(db_session, site.gid, site_url=None, site_url_given=True)
    service.invite(db_session, group, "hosted@t.test", None)
    assert mailbox[-1].link.startswith(f"{base}/site/{site.slug}/accept-invite?token=")
    assert service.hosted_url(group) == f"{base}/site/{site.slug}/sign-in"


def test_the_hosted_page_can_say_whose_it_is_and_the_overview_gives_its_address(db_session, site):
    about = _hosted(site, "GET", "/about")
    assert about.status_code == 200 and about.json()["name"] == site.group.name if hasattr(site, "group") else about.status_code == 200
    from marvin.services.app_users import admin_view

    group = db_session.get(type(site.group), site.gid)
    assert admin_view.overview(db_session, group)["hosted_sign_in_url"] == service.hosted_url(group)


def test_the_data_a_person_downloads_and_the_list_of_what_is_kept_work_with_and_without_a_package(db_session, site, mailbox):
    _hosted_account(db_session, site, mailbox)
    token = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).json()["sessionToken"]
    # no package installed: nothing to list, and the download is just the account's own details
    assert _hosted(site, "GET", "/my/privacy", session_token=token).json() == []
    out = _hosted(site, "GET", "/my/export", session_token=token).json()
    assert out["account"]["email"] == "alice@t.test" and out["account"]["fullName"] == "Alice" and out["account"]["signedUpAt"]
    assert out["records"] == [] and out["files"] == []


def test_only_what_the_pages_need_is_on_the_hosted_prefix(db_session, site, mailbox):
    _hosted_account(db_session, site, mailbox)
    token = _hosted(site, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).json()["sessionToken"]
    # a session alone (curl, or lifted from a cookie) cannot write to a site's records, upload files, refresh itself or claim, or spend a code
    for method, path, body in (
        ("POST", "/my/records", {"type": "project", "data": {"name": "x"}}),
        ("POST", "/my/projects", {"data": {"name": "x"}}),
        ("GET", "/my/records?type=project", None),
        ("GET", "/my/files", None),
        ("POST", "/my/files?type=project", None),
        ("POST", "/refresh", None),
        ("POST", "/claim", None),
        ("POST", "/exchange", {"code": "x", "redirectUri": SITE}),
    ):
        res = _hosted(site, method, path, session_token=token, json=body)
        assert res.status_code in (404, 405), (method, path, res.status_code)
    for method, path in (("GET", "/me"), ("GET", "/my/privacy"), ("GET", "/my/export")):
        assert _hosted(site, method, path, session_token=token).status_code == 200, path
    # the site's own server still has all of them
    assert _call(site, "GET", "/my/files", session_token=token).status_code == 200


def test_a_team_members_password_is_not_checked_on_the_public_hosted_page(db_session, site):
    from marvin.db.models.users.roles import WorkspaceRole
    from tests.test_app_users import _user

    _user(db_session, "staff@t.test", member_of=[site.gid], role=WorkspaceRole.EDITOR, ws=site)
    refused = _hosted(site, "POST", "/sign-in", json={"email": "staff@t.test", "password": PASSWORD})
    assert (
        refused.status_code == 401
        and refused.json() == _hosted(site, "POST", "/sign-in", json={"email": "nobody@t.test", "password": PASSWORD}).json()
    )
    assert (
        _call(site, "POST", "/sign-in", json={"email": "staff@t.test", "password": PASSWORD}).status_code == 200
    )  # through the site's own server it is


def test_hosted_is_decided_by_how_the_address_starts_not_by_what_it_contains():
    from types import SimpleNamespace

    from marvin.routes.app_users.deps import is_hosted

    def at(path):
        return is_hosted(SimpleNamespace(url=SimpleNamespace(path=path)))

    assert at("/api/app-users-hosted/pattern/sign-in") is True
    assert at("/api/app-users/pattern/my/app-users-hosted/x") is False
    assert at("/api/app-users/app-users-hosted/exchange") is False
    assert at("/api/app-users/pattern/exchange") is False
