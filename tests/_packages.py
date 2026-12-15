"""Fixtures and helpers that several test modules share, first written for ``test_packages``."""

import uuid
from types import SimpleNamespace

from pytest import fixture

from marvin.db.models.groups.groups import Groups

WORKFLOW_DEFINITION = {
    "trigger": {"type": "event", "event": "entry_published"},
    "conditions": [],
    "actions": [{"kind": "entry", "op": "set_data", "data": {"status": "sold"}}],
}


def _manifest(slug="story-kit", **changes) -> dict:
    data = {
        "format": 1,
        "slug": slug,
        "name": "Story kit",
        "description": "Types and workflows for stories",
        "version": "2",
        "blueprints": [
            {
                "kind": "entry_type",
                "slug": "beat",
                "name": "Beat",
                "payload": {"name": "Beat", "schema_json": {"fields": [{"key": "text", "label": "Text", "type": "text"}]}},
            },
            {
                "kind": "workflow",
                "slug": "kit-mark-sold",
                "name": "Kit: mark sold",
                "payload": {"name": "Kit: mark sold", "definition": WORKFLOW_DEFINITION},
            },
            {"kind": "workflow", "slug": "kit-other", "name": "Kit: other", "payload": {"name": "Kit: other", "definition": WORKFLOW_DEFINITION}},
        ],
    }
    data.update(changes)
    return data


@fixture
def workspace(db_session):
    from marvin.db.models.users.users import Users

    gid, uid = uuid.uuid4(), uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=db_session, name=f"pk-{marker}", slug=f"pk-{marker}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=f"u-{marker}",
            email=f"u-{marker}@t.test",
            full_name="U",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )  # fmt: skip
    )
    db_session.commit()
    yield SimpleNamespace(id=gid, user_id=uid)

    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    purge_group_dependents(db_session, gid)
    db_session.query(Users).filter(Users.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()
