"""Fixtures and helpers that several test modules share, first written for ``test_trash``."""

import uuid
from types import SimpleNamespace

from pytest import fixture

from marvin.db.models.platform import Entries, EntryTypes
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services.ai.tools.base import ToolContext
from marvin.services.entries import EntryService


class _SpyBus:
    events: list = []

    def __init__(self, *a, **k):
        pass

    def dispatch(self, *, event_type, entity_id=None, **_):
        _SpyBus.events.append((event_type.name, str(entity_id)))


class _User:
    def __init__(self, uid, gid, role: WorkspaceRole | None):
        self.id, self.admin, self.platform_role = uid, False, "NONE"
        self.workspace_memberships = [SimpleNamespace(group_id=gid, workspace_role=role)] if role else []

    def get_workspace_role(self, group_id):
        return next((m.workspace_role for m in self.workspace_memberships if str(m.group_id) == str(group_id)), None)


def _make_workspace(session, prefix: str):
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.preferences import GroupPreferencesModel
    from marvin.db.models.users.users import Users

    gid = uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=session, name=f"{prefix}-{marker}", slug=f"{prefix}-{marker}")
    g.id = gid
    session.add(g)
    session.flush()
    if session.query(GroupPreferencesModel).filter_by(group_id=gid).first() is None:
        session.add(GroupPreferencesModel(session=session, group_id=gid))
    users = {}
    for who in ("editor", "author"):
        uid = uuid.uuid4()
        session.execute(
            Users.__table__.insert().values(
                id=uid,
                group_id=gid,
                username=f"{who}-{marker}",
                email=f"{who}-{marker}@t.test",
                full_name=who,
                password="x",
                is_superuser=False,
                platform_role="NONE",
                auth_method="MARVIN",
            )
        )
        users[who] = uid
    et = EntryTypes(session=session, group_id=gid, name="Note", slug=f"note-{marker}", schema_json={})
    et.id = uuid.uuid4()
    session.add(et)
    session.flush()

    def entry(slug, status="draft", owner="editor", **fields):
        e = Entries(session=session, group_id=gid, entry_type_id=et.id, title=slug.replace("-", " ").title(), slug=f"{slug}-{marker}", **fields)
        e.status = status
        e.created_by = users[owner]
        session.add(e)
        session.flush()
        return e.id

    return SimpleNamespace(gid=gid, users=users, entry_type=et, entry=entry, session=session)


@fixture
def ws(db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr("marvin.services.event_bus_service.event_bus_service.EventBusService", _SpyBus)
    _SpyBus.events = []
    yield _make_workspace(db_session, "trash")
    db_session.rollback()


def _svc(ws, who="editor"):
    return EntryService(ws.session, ws.gid, actor_id=ws.users[who])


def _row(ws, eid) -> Entries:
    ws.session.expire_all()
    return ws.session.get(Entries, eid)


# ── AI: trash_entries ─────────────────────────────────────────────────────────


def _ctx(ws, role=WorkspaceRole.EDITOR, who="editor") -> ToolContext:
    return ToolContext(session=ws.session, group_id=ws.gid, user=_User(ws.users[who], ws.gid, role))
