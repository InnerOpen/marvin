"""A throwaway workspace with real rows, and the one way to take it down again.

Each test module keeps its own fixture and seeds its own domain rows; the shell around them (the group, a user, the
teardown) is here:

    with throwaway_workspace(db_session, "gate") as ws:
        yield ws
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import or_

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups import Groups
from marvin.db.models.users.users import Users
from marvin.services.group.group_purge import purge_group_dependents


def sign_in(user) -> TestClient:
    """A client the app takes to be signed in as `user` (the conftest puts the dependency override back after each test)."""
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def add_user(db_session, gid, user_id, username: str) -> None:
    """A plain user whose home is the workspace: no platform role, no usable password, no memberships."""
    db_session.execute(
        Users.__table__.insert().values(
            id=user_id,
            group_id=gid,
            username=username,
            email=f"{username}@t.test",
            full_name="Test User",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )


@contextmanager
def throwaway_workspace(db_session, prefix: str, *, others: int = 0, not_purged: tuple = ()) -> Iterator[SimpleNamespace]:
    """A committed workspace with a user (`uid`) and `others` more (`others`), removed afterwards.

    `not_purged` are the models whose rows for this workspace `purge_group_dependents` leaves behind."""
    gid, uid = uuid.uuid4(), uuid.uuid4()
    slug = f"{prefix}-{gid.hex[:8]}"
    group = Groups(session=db_session, name=slug, slug=slug)
    group.id = gid
    db_session.add(group)
    db_session.flush()
    add_user(db_session, gid, uid, slug)
    more = [uuid.uuid4() for _ in range(others)]
    for n, user_id in enumerate(more):
        add_user(db_session, gid, user_id, f"{slug}-{n}")
    db_session.commit()
    try:
        yield SimpleNamespace(gid=gid, uid=uid, others=more, slug=slug, group=group)
    finally:
        db_session.rollback()
        for model in not_purged:
            db_session.query(model).filter(model.group_id == gid).delete(synchronize_session=False)
        purge_group_dependents(db_session, gid)
        db_session.query(Users).filter(or_(Users.group_id == gid, Users.id.in_([uid, *more]))).delete(synchronize_session=False)
        db_session.query(Groups).filter(Groups.id == gid).delete(synchronize_session=False)
        db_session.commit()
