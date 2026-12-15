"""Fixtures and helpers that several test modules share, first written for ``test_entry_templates``."""

import uuid
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.platform import Entries, EntryTypes
from marvin.db.models.platform.assets import Assets
from marvin.db.models.platform.collections import Collections
from marvin.db.models.platform.entry_assets import EntryAssets
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.services.entries import templates as T

SCHEMA = {
    "fields": [
        {"key": "image", "type": "asset", "label": "Image"},
        {"key": "gallery", "type": "asset-list", "label": "Gallery"},
        {"key": "medium", "type": "text", "label": "Medium"},
        {"key": "size", "type": "text", "label": "Size"},
        {"key": "price", "type": "number", "label": "Price"},
        {"key": "series", "type": "text", "label": "Series"},
        {"key": "sell_online", "type": "boolean", "label": "Sell online"},
    ]
}
ORNAMENT = {
    "slug": "ornament",
    "name": "Ornament",
    "title": "{asset.name}",
    "summary": "Ornament {n} of the {date} batch",
    "fields": {"medium": "Acrylic and Ink on Ceramic", "size": '3"', "price": 85, "series": "Ornament", "sell_online": True},
    "tags": ["Ornaments", "hand painted"],
    "collections": ["shop"],
    "asset_role": "featured",
    "asset_field": "image",
}


class _Spy:
    """An event bus that only remembers what it was asked to send."""

    last: list = []

    def __init__(self, *a, **k):
        pass

    def dispatch(self, *, event_type, document_data=None, message="", **_):
        _Spy.last.append((event_type.name, document_data, message))


@fixture
def ws(db_session, monkeypatch):
    """A committed workspace with an artwork type carrying the Ornament template, a hand-picked 'shop' collection, the
    system collections (Inbox is a smart one), users by role and pictures. Events go to the spy."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.preferences import GroupPreferencesModel
    from marvin.db.models.users.users import Users
    from marvin.services.collections.system_collections import seed_system_workflow_collections
    from marvin.services.group.group_purge import purge_group_dependents

    monkeypatch.setattr("marvin.services.event_bus_service.event_bus_service.EventBusService", _Spy)
    _Spy.last = []
    session = db_session
    gid = uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=session, name=f"tpl-{marker}", slug=f"tpl-{marker}")
    g.id = gid
    session.add(g)
    session.flush()
    if session.query(GroupPreferencesModel).filter_by(group_id=gid).first() is None:
        session.add(GroupPreferencesModel(session=session, group_id=gid))
    users = {}
    for who in ("editor", "author", "other"):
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
    et = EntryTypes(session=session, group_id=gid, name="Artwork", slug="artwork", schema_json=SCHEMA)
    et.id = uuid.uuid4()
    et.templates_json = T.check_templates([ORNAMENT], SCHEMA)
    session.add(et)
    shop = Collections(session=session, group_id=gid, name="Shop", slug="shop")
    session.add(shop)
    session.flush()
    seed_system_workflow_collections(session, gid)
    session.commit()

    def picture(name: str, filename: str | None = None) -> Assets:
        slug = f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}"
        a = Assets(
            session=session,
            group_id=gid,
            slug=slug,
            name=name,
            original_filename=filename or f"{slug}.png",
            filename=f"{slug}.png",
            extension="png",
            file_size=1,
            mime_type="image/png",
            asset_type="image",
            checksum=slug,
            storage_provider="local",
            storage_key=f"{gid.hex}/{slug}.png",
            uploaded_by=users["editor"],
        )
        session.add(a)
        session.commit()
        return a

    def pictures(n: int) -> list:
        from datetime import UTC, datetime

        now = datetime.now(UTC).replace(tzinfo=None)
        rows = []
        for i in range(n):
            slug = f"pic-{i}-{uuid.uuid4().hex[:6]}"
            rows.append(
                {
                    "id": uuid.uuid4(),
                    "group_id": gid,
                    "slug": slug,
                    "name": f"Snowy Owl {i}",
                    "original_filename": f"IMG_{i}.png",
                    "filename": f"{slug}.png",
                    "extension": "png",
                    "file_size": 1,
                    "mime_type": "image/png",
                    "asset_type": "image",
                    "checksum": slug,
                    "storage_provider": "local",
                    "storage_key": f"{gid.hex}/{slug}.png",
                    "uploaded_by": users["editor"],
                    "created_at": now,
                    "update_at": now,
                }
            )
        session.execute(Assets.__table__.insert(), rows)
        session.commit()
        return [str(r["id"]) for r in rows]

    def entry(title: str, *, status="draft", owner="editor", **data) -> Entries:
        e = Entries(session=session, group_id=gid, entry_type_id=et.id, title=title, slug=f"{title.lower().replace(' ', '-')}-{uuid.uuid4().hex[:4]}")
        e.data_json = data
        e.status = status
        e.created_by = users[owner]
        session.add(e)
        session.commit()
        return e

    yield SimpleNamespace(gid=gid, session=session, users=users, type=et, shop=shop, picture=picture, pictures=pictures, entry=entry)
    app.dependency_overrides.pop(get_current_user, None)
    session.rollback()
    session.query(EntryAssets).filter(EntryAssets.asset_id.in_(session.query(Assets.id).filter(Assets.group_id == gid))).delete(
        synchronize_session=False
    )
    session.query(Assets).filter(Assets.group_id == gid).delete(synchronize_session=False)
    purge_group_dependents(session, gid)
    session.query(Users).filter(Users.group_id == gid).delete()
    session.query(Groups).filter(Groups.id == gid).delete()
    session.commit()


def _count(ws) -> int:
    ws.session.expire_all()
    return ws.session.query(Entries).filter(Entries.group_id == ws.gid).count()


# ── REST ───────────────────────────────────────────────────────────────────────


def _sign_in(ws, role: WorkspaceRole, who: str = "editor") -> TestClient:
    from marvin.db.models.users.roles import workspace_role_has_higher_or_equal_privilege

    def role_in(group_id):
        return role if str(group_id) == str(ws.gid) else None

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=ws.users[who],
        group_id=ws.gid,
        active_group_id=ws.gid,
        admin=False,
        is_superuser=False,
        full_name=who,
        email=f"{who}@t.test",
        platform_role=PlatformRole.NONE,
        workspace_memberships=[SimpleNamespace(group_id=ws.gid, workspace_role=role)],
        get_workspace_role=role_in,
        has_workspace_role=lambda group_id, required: role_in(group_id) is not None
        and workspace_role_has_higher_or_equal_privilege(role_in(group_id), required),
    )
    return TestClient(app)
