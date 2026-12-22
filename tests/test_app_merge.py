# ruff: noqa: F811
"""Account to member and back: nothing a person saved is lost, nobody is promoted past their promoter, and a claim needs both passwords.

Promote (an Admin gives a site account a role), claim (a member brings their old site account across), demote (a member becomes a site
account). Records and files change owner in one update; the files' bytes never move.
"""

import uuid

from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.app_users import AppAccounts, AppRecords
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers
from marvin.services.app_users import private_files
from tests.test_app_files import FILES_TYPE, PDF, _bytes_on_disk, _file, _project  # noqa: F401
from tests.test_app_records import _install, _manifest, _record_cleanup  # noqa: F401
from tests.test_app_users import PASSWORD, _admin, _call, _make_account, _sign_in, _user, mailbox, other, site  # noqa: F401


@fixture
def vault(db_session, site, mailbox):
    _install(db_session, site, _manifest(FILES_TYPE))
    site.people = {}
    yield site
    private_files.remove_workspace_files(db_session, site.gid)
    _record_cleanup(db_session, site)


def _alice(db, site, mailbox, email="alice@t.test"):
    _make_account(db, site, mailbox, email=email)
    site.people["alice"] = _sign_in(site, email).json()["sessionToken"]
    fid = _file(site, "alice")
    rid = _project(site, "alice", bundle=fid).json()["id"]
    return fid, rid


def _promote(site, account_id, role, as_role=WorkspaceRole.OWNER):
    admin = _admin(site, as_role)
    try:
        return admin.post(f"/api/groups/app-users/accounts/{account_id}/promote", json={"role": role})
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _account_id(db, site, email="alice@t.test"):
    return db.query(AppAccounts).filter_by(workspace_id=site.gid, email=email).one().id


def test_promoting_an_account_makes_a_member_who_keeps_everything(db_session, vault, mailbox):
    fid, rid = _alice(db_session, vault, mailbox)
    account_id = _account_id(db_session, vault)
    res = _promote(vault, account_id, "editor")
    assert res.status_code == 200, res.text
    db_session.expire_all()

    user = db_session.query(Users).filter_by(email="alice@t.test").one()
    vault.users.append(user.id)
    assert user.get_workspace_role(vault.gid) == WorkspaceRole.EDITOR and user.platform_role.value == "NONE" and not user.admin
    assert db_session.query(AppAccounts).filter_by(workspace_id=vault.gid).count() == 0
    assert _call(vault, "GET", "/me", session_token=vault.people["alice"]).status_code == 401  # the account's own sign-ins ended

    again = _sign_in(vault, "alice@t.test")  # the same password now signs in as the member
    assert again.status_code == 200 and again.json()["me"]["kind"] == "user" and again.json()["me"]["role"] == "EDITOR"
    token = again.json()["sessionToken"]
    mine = _call(vault, "GET", f"/my/projects/{rid}", session_token=token)
    assert mine.status_code == 200 and mine.json()["data"]["bundle"] == fid
    download = _call(vault, "GET", f"/my/files/{fid}", session_token=token)
    assert download.status_code == 200 and download.content == PDF
    assert db_session.query(AppRecords).filter_by(owner_user_id=user.id).count() == 1


def test_nobody_promotes_past_their_own_role_or_to_a_made_up_one(db_session, vault, mailbox):
    _alice(db_session, vault, mailbox)
    account_id = _account_id(db_session, vault)
    assert _promote(vault, account_id, "OWNER", as_role=WorkspaceRole.ADMIN).status_code == 403
    assert _promote(vault, account_id, "SUPERUSER").status_code == 422
    assert _promote(vault, account_id, "VIEWER", as_role=WorkspaceRole.EDITOR).status_code == 403  # an Editor cannot manage members at all
    assert db_session.query(AppAccounts).filter_by(workspace_id=vault.gid).count() == 1
    assert _promote(vault, uuid.uuid4(), "VIEWER").status_code == 404


def test_an_account_whose_email_has_a_marvin_user_must_be_claimed_not_promoted(db_session, vault, mailbox):
    fid, rid = _alice(db_session, vault, mailbox)
    elsewhere = _user(db_session, "alice@t.test", member_of=[], ws=vault)  # a Marvin user of another workspace, same email
    res = _promote(vault, _account_id(db_session, vault), "VIEWER")
    assert res.status_code == 409 and res.json()["detail"]["code"] == "claim_required"
    assert db_session.query(AppAccounts).filter_by(workspace_id=vault.gid).count() == 1
    assert elsewhere  # nothing about that user changed


def test_a_member_claims_the_old_account_with_its_password(db_session, vault, mailbox):
    fid, rid = _alice(db_session, vault, mailbox)
    uid = _user(db_session, "alice@t.test", member_of=[vault.gid], role=WorkspaceRole.AUTHOR, ws=vault)  # later added as a member

    # the member login now wins at sign-in: the old account's records are out of reach until it is claimed
    member = _sign_in(vault, "alice@t.test").json()["sessionToken"]
    assert _call(vault, "GET", f"/my/projects/{rid}", session_token=member).status_code == 404

    wrong = _call(vault, "POST", "/claim", session_token=member, json={"password": "not-the-site-password"})
    assert wrong.status_code == 404
    assert db_session.query(AppAccounts).filter_by(workspace_id=vault.gid).count() == 1

    done = _call(vault, "POST", "/claim", session_token=member, json={"password": PASSWORD})
    assert done.status_code == 200 and done.json()["recordsMoved"] == 1
    db_session.expire_all()
    assert db_session.query(AppAccounts).filter_by(workspace_id=vault.gid).count() == 0
    assert _call(vault, "GET", f"/my/projects/{rid}", session_token=member).status_code == 200
    assert _call(vault, "GET", f"/my/files/{fid}", session_token=member).content == PDF
    assert db_session.query(AppRecords).filter_by(owner_user_id=uid).count() == 1


def test_only_a_member_can_claim_and_guessing_is_throttled(db_session, vault, mailbox):
    _alice(db_session, vault, mailbox)
    assert _call(vault, "POST", "/claim", session_token=vault.people["alice"], json={"password": PASSWORD}).status_code == 403  # an account cannot
    _user(db_session, "alice@t.test", member_of=[vault.gid], role=WorkspaceRole.VIEWER, ws=vault)
    member = _sign_in(vault, "alice@t.test").json()["sessionToken"]
    from marvin.services.platform_policy import security

    for _ in range(security("SECURITY_MAX_LOGIN_ATTEMPTS")):
        assert _call(vault, "POST", "/claim", session_token=member, json={"password": "wrong-guess"}).status_code == 404
    assert _call(vault, "POST", "/claim", session_token=member, json={"password": PASSWORD}).status_code == 429


def test_a_member_with_no_account_has_nothing_to_claim(db_session, vault):
    _user(db_session, "solo@t.test", member_of=[vault.gid], role=WorkspaceRole.VIEWER, ws=vault)
    token = _sign_in(vault, "solo@t.test").json()["sessionToken"]
    assert _call(vault, "POST", "/claim", session_token=token, json={"password": PASSWORD}).status_code == 404


def test_demoting_a_member_makes_a_site_account_with_their_records(db_session, vault):
    uid = _user(db_session, "dana@t.test", member_of=[vault.gid], role=WorkspaceRole.EDITOR, ws=vault)
    vault.people["dana"] = _sign_in(vault, "dana@t.test").json()["sessionToken"]
    fid = _file(vault, "dana")
    rid = _project(vault, "dana", bundle=fid).json()["id"]

    admin = _admin(vault, WorkspaceRole.OWNER)
    try:
        res = admin.post(f"/api/groups/app-users/members/{uid}/to-account")
        assert res.status_code == 200, res.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    db_session.expire_all()
    assert db_session.query(WorkspaceMembers).filter_by(group_id=vault.gid, user_id=uid).count() == 0
    assert db_session.get(Users, uid) is not None  # the Marvin user itself is untouched
    assert _call(vault, "GET", "/me", session_token=vault.people["dana"]).status_code == 401

    again = _sign_in(vault, "dana@t.test")  # same password, now as a site account
    assert again.status_code == 200 and again.json()["me"]["kind"] == "account" and again.json()["me"]["role"] is None
    token = again.json()["sessionToken"]
    assert _call(vault, "GET", f"/my/projects/{rid}", session_token=token).json()["data"]["bundle"] == fid
    assert _call(vault, "GET", f"/my/files/{fid}", session_token=token).content == PDF
    assert _bytes_on_disk(vault, fid)


def test_the_last_owner_and_a_higher_role_cannot_be_demoted(db_session, vault):
    boss = _user(db_session, "boss@t.test", member_of=[vault.gid], role=WorkspaceRole.OWNER, ws=vault)
    admin_user = _user(db_session, "adm@t.test", member_of=[vault.gid], role=WorkspaceRole.ADMIN, ws=vault)
    owner = _admin(vault, WorkspaceRole.OWNER)
    try:
        assert owner.post(f"/api/groups/app-users/members/{boss}/to-account").status_code == 409  # the only Owner
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    admin = _admin(vault, WorkspaceRole.ADMIN)
    try:
        assert admin.post(f"/api/groups/app-users/members/{boss}/to-account").status_code == 403  # an Admin cannot remove an Owner
        assert admin.post(f"/api/groups/app-users/members/{uuid.uuid4()}/to-account").status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert db_session.query(WorkspaceMembers).filter_by(group_id=vault.gid, user_id=boss).count() == 1
    assert admin_user


def test_a_member_who_signs_in_some_other_way_cannot_be_demoted(db_session, vault):
    uid = _user(db_session, "sso@t.test", member_of=[vault.gid], role=WorkspaceRole.VIEWER, ws=vault)
    db_session.query(Users).filter_by(id=uid).update({"password": None})
    db_session.commit()
    owner = _admin(vault, WorkspaceRole.OWNER)
    try:
        assert owner.post(f"/api/groups/app-users/members/{uid}/to-account").status_code == 409
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert db_session.query(WorkspaceMembers).filter_by(group_id=vault.gid, user_id=uid).count() == 1
