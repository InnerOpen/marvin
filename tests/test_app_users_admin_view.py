# ruff: noqa: F811
"""The Site users screen's data: who signed up, who is locked, who is waiting, what is stored and where. Counts and dates, never contents,
and only for the caller's own workspace and only for Admins and Owners."""

import pytest

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppInvites
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.app_users import service
from marvin.services.platform_policy import security
from tests.test_app_files import FILES_TYPE, PDF, _file, _project, vault  # noqa: F401
from tests.test_app_records import MARKER, _install, _manifest, _record_cleanup  # noqa: F401
from tests.test_app_users import PASSWORD, _admin, _call, _make_account, _sign_in, _user, mailbox, other, site  # noqa: F401

BASE = "/api/groups/app-users"


def _as(site, role):
    return _admin(site, role)


def _get(site, path, role=WorkspaceRole.ADMIN, method="GET", **kw):
    client = _as(site, role)
    try:
        return client.request(method, f"{BASE}{path}", **kw)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_the_overview_tells_the_switch_the_people_and_where_the_files_are(db_session, vault):
    _project(vault, "alice", bundle=_file(vault, "alice"))
    _user(db_session, "owner@t.test", member_of=[vault.gid], role=WorkspaceRole.OWNER, ws=vault)
    _sign_in(vault, "owner@t.test")
    res = _get(vault, "/overview")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["signinEnabled"] is True and body["siteUrl"] == "https://site.test" and body["registrationMode"] == "invite"
    assert body["clientsWithSignin"] == ["site"]  # the site's client holds app:signin
    people = body["people"]
    assert people["accounts"] == 2 and people["active"] == 2 and people["disabled"] == 0 and people["locked"] == 0
    assert people["signedUpLast7Days"] == 2 and people["lastSignUpAt"] and people["lastSignInAt"]
    assert people["membersUsingSite"] == 1 and people["lastMemberSignInAt"] and people["openSignIns"] >= 3
    storage = body["storage"]
    assert storage["files"] == 1 and storage["fileBytes"] == len(PDF) and storage["records"] == 1
    assert str(vault.gid) in storage["filesLocation"]
    assert storage["inMarvinBackups"] == {"accountsAndRecords": True, "privateFiles": False} and "NOT in Marvin's backups" in storage["note"]
    assert [(t["slug"], t["route"], t["records"]) for t in body["recordTypes"]] == [("project", "projects", 1)]
    assert vault.token not in res.text and MARKER not in res.text  # no credentials and no contents


def test_the_overview_says_private_files_are_backed_up_once_a_backup_target_is_set_up(db_session, vault, monkeypatch):
    from marvin.core.config import get_app_settings

    _user(db_session, "owner@t.test", member_of=[vault.gid], role=WorkspaceRole.OWNER, ws=vault)
    _sign_in(vault, "owner@t.test")
    monkeypatch.setattr(get_app_settings(), "BACKUP_TARGETS", "r2, nas:local")

    storage = _get(vault, "/overview").json()["storage"]

    assert storage["inMarvinBackups"] == {"accountsAndRecords": True, "privateFiles": True}
    assert "NOT in Marvin's backups" not in storage["note"] and "copied to the backup target" in storage["note"]


def test_the_overview_of_a_site_that_is_off_and_has_no_capable_client(db_session, site):
    service.save_settings(db_session, site.gid, signin_enabled=False)
    from marvin.db.models.platform.api_clients import APIClients

    db_session.query(APIClients).filter_by(group_id=site.gid).update({"permissions": {"read:published_entries": True}})
    db_session.commit()
    body = _get(site, "/overview").json()
    assert body["signinEnabled"] is False and body["clientsWithSignin"] == [] and body["people"]["accounts"] == 0
    assert body["people"]["lastSignUpAt"] is None and body["people"]["lastSignInAt"] is None


def test_the_people_list_has_signed_up_last_sign_in_status_and_what_each_holds(db_session, vault):
    _project(vault, "alice", bundle=_file(vault, "alice"))
    people = {p["email"]: p for p in _get(vault, "/people").json()["items"]}
    alice, bob = people["alice@t.test"], people["bob@t.test"]
    assert alice["status"] == "active" and alice["createdAt"] and alice["lastSignInAt"] and alice["emailVerifiedAt"]
    assert alice["records"] == 1 and alice["files"] == 1 and alice["bytes"] > len(PDF) and alice["openSignIns"] >= 1 and alice["lockedUntil"] is None
    assert bob["records"] == 0 and bob["files"] == 0
    assert "passwordHash" not in str(people) and MARKER not in str(people)


def test_who_is_locked_is_listed_and_can_be_unlocked(db_session, vault):
    limit = security("SECURITY_MAX_LOGIN_ATTEMPTS")
    for _ in range(limit):
        _call(vault, "POST", "/sign-in", json={"email": "alice@t.test", "password": "wrong-wrong-wrong"})
    for _ in range(limit):
        _call(vault, "POST", "/sign-in", json={"email": "stranger@t.test", "password": "wrong-wrong-wrong"})
    locked = {row["email"]: row for row in _get(vault, "/locked").json()}
    assert locked["alice@t.test"]["hasAccount"] is True and locked["stranger@t.test"]["hasAccount"] is False
    people = {p["email"]: p for p in _get(vault, "/people").json()["items"]}
    assert people["alice@t.test"]["lockedUntil"] and people["bob@t.test"]["lockedUntil"] is None
    assert _get(vault, "/overview").json()["people"]["locked"] == 2
    assert _call(vault, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).status_code == 429

    assert _get(vault, "/unlock?email=alice@t.test", method="POST").status_code == 200
    assert [r["email"] for r in _get(vault, "/locked").json()] == ["stranger@t.test"]
    assert _call(vault, "POST", "/sign-in", json={"email": "alice@t.test", "password": PASSWORD}).status_code == 200


def test_pending_invitations_can_be_listed_resent_and_withdrawn(db_session, site, mailbox):
    admin = _as(site, WorkspaceRole.OWNER)
    try:
        assert admin.post(f"{BASE}/invites", json={"email": "new@t.test"}).status_code == 201
        listed = admin.get(f"{BASE}/invites").json()
        assert [i["email"] for i in listed] == ["new@t.test"] and listed[0]["expiresAt"] and "token" not in str(listed)
        first_link = mailbox[-1].link
        assert admin.post(f"{BASE}/invites", json={"email": "new@t.test"}).status_code == 201  # resend: one live link per email
        assert len(admin.get(f"{BASE}/invites").json()) == 1 and mailbox[-1].link != first_link
        assert admin.get(f"{BASE}/overview").json()["people"]["pendingInvites"] == 1
        current = admin.get(f"{BASE}/invites").json()[0]["id"]
        assert current != listed[0]["id"]  # the first link was replaced, so it can no longer be withdrawn by its old id
        assert admin.delete(f"{BASE}/invites/{current}").status_code == 200
        assert admin.get(f"{BASE}/invites").json() == []
        assert admin.delete(f"{BASE}/invites/{current}").status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_sign_out_everywhere_ends_every_sign_in_of_one_account(db_session, vault):
    token = vault.people["alice"]
    again = _sign_in(vault, "alice@t.test").json()["sessionToken"]
    from marvin.db.models.app_users import AppAccounts

    account_id = db_session.query(AppAccounts).filter_by(workspace_id=vault.gid, email="alice@t.test").one().id
    res = _get(vault, f"/accounts/{account_id}/sessions", method="DELETE")
    assert res.status_code == 200 and "2 places" in res.json()["message"]
    assert _call(vault, "GET", "/me", session_token=token).status_code == 401
    assert _call(vault, "GET", "/me", session_token=again).status_code == 401
    assert _call(vault, "GET", "/me", session_token=vault.people["bob"]).status_code == 200  # another account is untouched


def test_members_who_use_the_site_are_listed_with_their_role(db_session, vault):
    _user(db_session, "eddie@t.test", member_of=[vault.gid], role=WorkspaceRole.EDITOR, ws=vault)
    assert _get(vault, "/members-on-site").json() == []
    _sign_in(vault, "eddie@t.test")
    rows = _get(vault, "/members-on-site").json()
    assert [(r["email"], r["role"], r["openSignIns"]) for r in rows] == [("eddie@t.test", "EDITOR", 1)]


@pytest.mark.parametrize("role", [WorkspaceRole.VIEWER, WorkspaceRole.AUTHOR, WorkspaceRole.EDITOR])
def test_only_admins_and_owners_see_any_of_it(db_session, site, role):
    for method, path in (
        ("GET", "/overview"),
        ("GET", "/people"),
        ("GET", "/members-on-site"),
        ("GET", "/locked"),
        ("POST", "/unlock?email=a@t.test"),
        ("GET", "/invites"),
        ("DELETE", f"/invites/{'0' * 8}-0000-4000-8000-{'0' * 12}"),
        ("DELETE", f"/accounts/{'0' * 8}-0000-4000-8000-{'0' * 12}/sessions"),
    ):
        assert _get(site, path, role=role, method=method).status_code == 403, (method, path)


def test_one_workspace_never_sees_anothers_people_locks_or_invitations(db_session, site, other, mailbox):
    _make_account(db_session, other, mailbox, email="theirs@t.test")
    service.invite(db_session, db_session.get(type(other.group), other.gid), "pending@t.test", None)
    for _ in range(security("SECURITY_MAX_LOGIN_ATTEMPTS")):
        _call(other, "POST", "/sign-in", json={"email": "theirs@t.test", "password": "wrong-wrong-wrong"})
    invite_id = db_session.query(AppInvites).filter_by(workspace_id=other.gid).one().id
    mine = [
        _get(site, "/people").json(),
        _get(site, "/locked").json(),
        _get(site, "/invites").json(),
        _get(site, "/members-on-site").json(),
    ]
    assert mine == [{"items": [], "total": 0}, [], [], []]
    assert _get(site, "/overview").json()["people"]["accounts"] == 0
    assert _get(site, f"/invites/{invite_id}", method="DELETE").status_code == 404
    assert db_session.query(AppInvites).filter_by(workspace_id=other.gid).count() == 1
    _get(site, "/unlock?email=theirs@t.test", method="POST")  # a lock of the other workspace is not this one's to lift
    assert _call(other, "POST", "/sign-in", json={"email": "theirs@t.test", "password": PASSWORD}).status_code == 429


# --- what each package lets people own: how many, how much space, and the names a package allows ---------------------------------

NAMED = copy_of = None


def _named_type():
    import copy

    bp = copy.deepcopy(FILES_TYPE)
    bp["payload"]["ownership"]["adminLabel"] = "name"
    return bp


def test_a_package_may_name_a_text_field_as_the_display_name_admins_see(db_session):
    import copy

    from marvin.services.blueprints import packages

    for bad in ("nope", "bundle"):  # not a field; not a text field
        broken = copy.deepcopy(_named_type())
        broken["payload"]["ownership"]["adminLabel"] = bad
        with pytest.raises(packages.PackageError):
            packages.parse_manifest(_manifest(broken))
    packages.parse_manifest(_manifest(_named_type()))


@pytest.fixture
def named(db_session, site, mailbox):
    _install(db_session, site, _manifest(_named_type()))
    site.people = {}
    for who in ("alice", "bob"):
        _make_account(db_session, site, mailbox, email=f"{who}@t.test")
        site.people[who] = _sign_in(site, f"{who}@t.test").json()["sessionToken"]
    yield site
    from marvin.services.app_users import private_files

    private_files.remove_workspace_files(db_session, site.gid)
    _record_cleanup(db_session, site)


def test_the_overview_counts_each_kind_with_its_space_and_people(db_session, named):
    _project(named, "alice", name="Alice tote", bundle=_file(named, "alice"))
    _project(named, "alice", name="Alice jacket")
    _project(named, "bob", name="Bob shirt")
    line = _get(named, "/overview").json()["recordTypes"][0]
    assert (line["slug"], line["route"], line["records"], line["people"], line["files"]) == ("project", "projects", 3, 2, 1)
    assert line["recordBytes"] > 0 and line["fileBytes"] == len(PDF)
    assert line["adminCanSee"] == ["display name"] and line["acceptsFiles"] is True
    assert line["limits"]["maxStorageMbPerAccount"] == 2


def test_an_admin_sees_a_persons_records_by_display_name_and_nothing_else_inside(db_session, named):
    from marvin.db.models.app_users import AppAccounts

    _project(named, "alice", name="Alice tote", bundle=_file(named, "alice"))
    _project(named, "alice", name="Alice jacket")
    alice = db_session.query(AppAccounts).filter_by(workspace_id=named.gid, email="alice@t.test").one().id
    res = _get(named, f"/accounts/{alice}/records")
    assert res.status_code == 200, res.text
    kind = res.json()[0]
    assert kind["slug"] == "project" and kind["count"] == 2 and kind["adminCanSee"] == ["display name"]
    assert {i["label"] for i in kind["items"]} == {"Alice tote", "Alice jacket"}
    tote = next(i for i in kind["items"] if i["label"] == "Alice tote")
    assert tote["files"] == 1 and tote["fileBytes"] == len(PDF) and tote["bytes"] > 0 and tote["updatedAt"]
    assert "bundle" not in str(res.json()) and "pattern.pdf" not in res.text  # field values and file names stay closed
    assert _get(named, f"/accounts/{alice}/records", role=WorkspaceRole.EDITOR).status_code == 403


def test_without_a_display_name_an_admin_sees_counts_and_dates_only(db_session, vault):
    from marvin.db.models.app_users import AppAccounts

    _project(vault, "alice", name=f"Secret project name {MARKER}")
    alice = db_session.query(AppAccounts).filter_by(workspace_id=vault.gid, email="alice@t.test").one().id
    kind = _get(vault, f"/accounts/{alice}/records").json()[0]
    assert kind["adminCanSee"] == [] and kind["count"] == 1 and kind["items"][0]["label"] is None
    assert "Secret project name" not in str(kind) and MARKER not in str(kind)


def test_one_workspaces_admin_cannot_look_at_anothers_person(db_session, named, other):
    from marvin.db.models.app_users import AppAccounts

    _project(named, "alice", name="Alice tote")
    alice = db_session.query(AppAccounts).filter_by(workspace_id=named.gid, email="alice@t.test").one().id
    assert _get(other, f"/accounts/{alice}/records").status_code == 404
    assert _get(other, f"/members/{alice}/records").json() == []


def test_a_person_can_see_what_the_administrators_can_see(db_session, named):
    line = _call(named, "GET", "/my/privacy", session_token=named.people["alice"]).json()[0]
    assert line["type"] == "project" and line["workspaceAdminsCanSee"] == ["display name"]
    assert "They cannot open them on their screens, and they cannot read your files." in line["note"]
    assert "A workflow an Administrator or Owner has written can read and change a record's fields" in line["note"]  # the record step
    assert "kept in that workflow's run history" in line["note"]


def _accounts(db, site, mailbox, *emails, names=None):
    """Make an account per email (named from `names` when given, else Alice) and hand back the rows by email."""
    from marvin.db.models.app_users import AppAccounts

    for email in emails:
        _make_account(db, site, mailbox, email=email)
    rows = {a.email: a for a in db.query(AppAccounts).filter_by(workspace_id=site.gid)}
    for email, name in (names or {}).items():
        rows[email].full_name = name
    db.commit()
    return rows


def _emails(vault, query=""):
    body = _get(vault, f"/people{query}").json()
    return [p["email"] for p in body["items"]], body["total"]


def test_the_people_list_is_searched_by_name_or_email_and_wildcards_are_plain_text(db_session, site, mailbox):
    _accounts(
        db_session,
        site,
        mailbox,
        "anna@t.test",
        "ben@t.test",
        "c_d@t.test",
        "cxd@t.test",
        names={"anna@t.test": "Anna Lee", "ben@t.test": "Ben Ray", "c_d@t.test": None, "cxd@t.test": None},
    )
    assert _emails(site, "?q=ANNA") == (["anna@t.test"], 1)  # case-insensitive, by name
    assert _emails(site, "?q=ben@") == (["ben@t.test"], 1)  # by email
    assert _emails(site, "?q=c_d") == (["c_d@t.test"], 1)  # an underscore is not "any one character"
    assert _emails(site, "?q=%25") == ([], 0)  # nor is a percent sign "anything"
    assert _emails(site, "?q=nobody") == ([], 0)
    assert _emails(site, "?q=%20%20")[1] == 4  # blank search is no search


def test_the_people_list_sorts_filters_and_pages_with_a_total_of_every_match(db_session, site, mailbox):
    from datetime import UTC, datetime

    accounts = _accounts(db_session, site, mailbox, "cy@t.test", "al@t.test", "bo@t.test", "di@t.test")
    for i, email in enumerate(["cy@t.test", "al@t.test", "bo@t.test", "di@t.test"]):
        accounts[email].created_at = datetime(2026, 1, 1 + i, tzinfo=UTC)
    accounts["cy@t.test"].last_sign_in_at = datetime(2026, 2, 1, tzinfo=UTC)
    accounts["al@t.test"].last_sign_in_at = datetime(2026, 3, 1, tzinfo=UTC)
    accounts["bo@t.test"].last_sign_in_at = None
    accounts["di@t.test"].last_sign_in_at = None
    accounts["di@t.test"].status = "disabled"
    db_session.commit()

    assert _emails(site)[0] == ["di@t.test", "bo@t.test", "al@t.test", "cy@t.test"]  # newest first by default
    assert _emails(site, "?sort=oldest")[0] == ["cy@t.test", "al@t.test", "bo@t.test", "di@t.test"]
    assert _emails(site, "?sort=name")[0] == ["al@t.test", "bo@t.test", "cy@t.test", "di@t.test"]
    assert _emails(site, "?sort=signin")[0][:2] == ["al@t.test", "cy@t.test"]  # latest first; those who never signed in come last
    assert _emails(site, "?status=disabled") == (["di@t.test"], 1)
    assert sorted(_emails(site, "?status=active")[0]) == ["al@t.test", "bo@t.test", "cy@t.test"]
    assert sorted(_emails(site, "?status=never")[0]) == ["bo@t.test", "di@t.test"]
    # a page is a slice, but total counts every match
    assert _emails(site, "?sort=name&limit=2") == (["al@t.test", "bo@t.test"], 4)
    assert _emails(site, "?sort=name&limit=2&offset=2") == (["cy@t.test", "di@t.test"], 4)
    assert _emails(site, "?sort=name&limit=2&offset=4") == ([], 4)
    assert _get(site, "/people?sort=bogus").status_code == 422 and _get(site, "/people?limit=0").status_code == 422


def test_the_locked_filter_lists_only_those_locked_right_now(db_session, vault):
    for _ in range(security("SECURITY_MAX_LOGIN_ATTEMPTS")):
        _call(vault, "POST", "/sign-in", json={"email": "alice@t.test", "password": "wrong-wrong-wrong"})
    assert _emails(vault, "?status=locked") == (["alice@t.test"], 1)
    assert _emails(vault, "?status=active") == (["bob@t.test"], 1)  # locked is not "active" while it lasts


def test_with_a_package_installed_the_person_sees_what_can_be_kept_and_how_much_of_it_is_theirs(db_session, vault):
    _project(vault, "alice", bundle=_file(vault, "alice"))
    mine = {line["type"]: line for line in _call(vault, "GET", "/my/privacy", session_token=vault.people["alice"]).json()}
    theirs = {line["type"]: line for line in _call(vault, "GET", "/my/privacy", session_token=vault.people["bob"]).json()}
    assert mine["project"]["count"] == 1 and theirs["project"]["count"] == 0  # a count of their own, never someone else's
    exported = _call(vault, "GET", "/my/export", session_token=vault.people["alice"]).json()
    assert exported["account"]["email"] == "alice@t.test" and len(exported["records"]) == 1


def test_the_dashboard_summary_is_cheap_and_counts_only_this_workspaces_people(db_session, vault):
    body = _get(vault, "/summary").json()
    assert body["platformEnabled"] is True and body["signinEnabled"] is True
    assert body["accounts"] == 2 and body["active"] == 2 and body["signedUpLast7Days"] == 2
    assert body["lastSignInAt"] and body["pendingInvites"] == 0 and body["locked"] == 0
    assert body["aiRunsThisMonth"] == 0 and body["aiCostThisMonthUsd"] == 0.0
    assert "email" not in str(body)  # numbers only


def test_the_dashboard_summary_says_when_marvin_has_site_sign_in_off_and_is_for_admins(db_session, vault, monkeypatch):
    from marvin.core.config import get_app_settings
    from marvin.services import platform_policy as pp

    monkeypatch.setattr(get_app_settings(), "SITE_USERS_ENABLED", False)
    pp.clear_cache()
    assert _get(vault, "/summary").json()["platformEnabled"] is False
    assert _get(vault, "/summary", role=WorkspaceRole.AUTHOR).status_code == 403
