"""Fixtures and helpers that several test modules share, first written for ``test_no_workspace``."""

import uuid

from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.security import create_access_token
from marvin.db.models.groups import Groups
from marvin.db.models.users.users import Users
from marvin.db.models.users.workspace_members import WorkspaceMembers

# ── fixtures ────────────────────────────────────────────────────────────────


def _group(db_session, name: str) -> Groups:
    group = Groups(session=db_session, name=name, slug=name.lower())
    db_session.add(group)
    db_session.flush()
    return group


def _user(db_session, marker: str, *, super_admin: bool = False, home=None, active=None) -> Users:
    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=home,
            active_group_id=active,
            username=f"nw-{marker}",
            email=f"nw-{marker}@t.test",
            full_name=f"NW {marker}",
            password="x",
            is_superuser=super_admin,
            platform_role="SUPER_ADMIN" if super_admin else "NONE",
            auth_method="MARVIN",
        )
    )
    db_session.flush()
    return db_session.get(Users, uid)


def _join(db_session, user: Users, group: Groups, role: str = "EDITOR") -> None:
    db_session.add(WorkspaceMembers(session=db_session, user_id=user.id, group_id=group.id, workspace_role=role))
    db_session.flush()
    db_session.refresh(user)


def _client(user: Users) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"})
