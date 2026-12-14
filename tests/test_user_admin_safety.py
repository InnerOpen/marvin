"""Administering accounts: unlocking one, and who a super admin may delete."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.security import create_access_token
from marvin.db.models.groups import Groups
from marvin.db.models.users.users import Users


@pytest.fixture
def world(db_session):
    """A super admin, and a locked member of a workspace (so the account read carries its workspace fields)."""
    from marvin.db.models.users.workspace_members import WorkspaceMembers
    from marvin.services.group.group_purge import purge_group_dependents

    marker = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"uas-{marker}", slug=f"uas-{marker}")
    db_session.add(group)
    db_session.flush()
    ids = {}
    for name, platform_role, locked in (("admin", "SUPER_ADMIN", None), ("member", "NONE", datetime.now(UTC))):
        ids[name] = uuid.uuid4()
        db_session.execute(
            Users.__table__.insert().values(
                id=ids[name],
                group_id=group.id,
                username=f"uas-{name}-{marker}",
                email=f"uas-{name}-{marker}@t.test",
                full_name=name,
                password="x",
                is_superuser=platform_role == "SUPER_ADMIN",
                platform_role=platform_role,
                auth_method="MARVIN",
                locked_at=locked,
                login_attemps=5 if locked else 0,
            )
        )
    db_session.add(WorkspaceMembers(session=db_session, user_id=ids["member"], group_id=group.id, workspace_role="EDITOR"))
    db_session.commit()
    client = TestClient(app, headers={"Authorization": f"Bearer {create_access_token({'sub': str(ids['admin'])})}"})
    yield SimpleNamespace(client=client, admin=ids["admin"], member=ids["member"])
    db_session.rollback()
    purge_group_dependents(db_session, group.id)
    db_session.query(Users).filter(Users.id.in_(list(ids.values()))).delete()
    db_session.query(Groups).filter(Groups.id == group.id).delete()
    db_session.commit()


def test_unlocking_a_locked_account_saves(world, db_session):
    from marvin.repos.all_repositories import get_repositories
    from marvin.services.user.user_service import UserService

    repos = get_repositories(db_session, group_id=None)

    UserService(repos).unlock_user(repos.users.get_one(world.member))

    db_session.expire_all()
    member = db_session.get(Users, world.member)
    assert member.locked_at is None and member.login_attemps == 0


def test_a_super_admin_cannot_delete_themselves(world, db_session):
    res = world.client.delete(f"/api/admin/users/{world.admin}")

    assert res.status_code == 403, res.text
    db_session.expire_all()
    assert db_session.get(Users, world.admin) is not None


def test_a_duplicate_user_error_does_not_echo_the_statement(world, db_session):
    email = db_session.get(Users, world.member).email

    res = world.client.post("/api/admin/users", json={"email": email, "username": "other-name", "fullName": "D", "password": "A-long-passw0rd!"})

    assert res.status_code == 400, res.text
    assert "INSERT" not in res.text and "$2" not in res.text and email not in res.text
