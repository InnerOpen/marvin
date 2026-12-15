"""Fixtures and helpers that several test modules share, first written for ``test_trash_assets_resources``."""

import io
import uuid
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.platform import Assets, EntryAssets, EntryResources, Resources
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from tests._trash import _make_workspace, _SpyBus


@fixture
def storage(tmp_path, monkeypatch):
    """Local storage under tmp_path, standing in for the configured provider everywhere."""
    from marvin.services.storage import provider_factory
    from marvin.services.storage.local_provider import LocalStorageProvider

    store = LocalStorageProvider(root=tmp_path / "store", public_base_url="/assets")
    monkeypatch.setattr(provider_factory, "get_storage_provider", lambda *a, **k: store)
    return store


def _add_items(session, w, store):
    """An asset (with a file in ``store``) and a resource maker for workspace ``w``."""

    def asset(slug: str):
        key = f"{w.gid.hex[:8]}/2026/10/{uuid.uuid4().hex}.png"
        store.put(key, io.BytesIO(b"\x89PNG fake"), "image/png")
        a = Assets(
            session=session,
            group_id=w.gid,
            slug=f"{slug}-{w.gid.hex[:6]}",
            name=slug.title(),
            original_filename=f"{slug}.png",
            filename=f"{slug}.png",
            extension="png",
            file_size=9,
            mime_type="image/png",
            asset_type="image",
            checksum=uuid.uuid4().hex,
            storage_provider="local",
            storage_key=key,
            uploaded_by=w.users["editor"],
        )
        session.add(a)
        session.flush()
        return a.id

    def resource(slug: str):
        r = Resources(
            session=session, group_id=w.gid, slug=f"{slug}-{w.gid.hex[:6]}", name=slug.title(), resource_type="material", created_by=w.users["editor"]
        )
        session.add(r)
        session.flush()
        return r.id

    return asset, resource


@fixture
def ws(db_session, monkeypatch, storage):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr("marvin.services.event_bus_service.event_bus_service.EventBusService", _SpyBus)
    _SpyBus.events = []
    w = _make_workspace(db_session, "trash2")
    w.asset, w.resource = _add_items(db_session, w, storage)
    w.store = storage
    yield w
    db_session.rollback()


# ── HTTP ──────────────────────────────────────────────────────────────────────


@fixture
def http(db_session, storage):
    """A committed workspace for the app's own sessions; sign the editor in with any role."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users
    from marvin.services.collections.system_collections import seed_system_workflow_collections
    from marvin.services.group.group_purge import purge_group_dependents

    w = _make_workspace(db_session, "trash2-http")
    seed_system_workflow_collections(db_session, w.gid)
    asset, resource = _add_items(db_session, w, storage)
    db_session.commit()

    def sign_in(role: WorkspaceRole, *, admin: bool = False) -> TestClient:
        from marvin.db.models.users.roles import workspace_role_has_higher_or_equal_privilege

        def role_in(group_id):
            return role if str(group_id) == str(w.gid) else None

        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=w.users["editor"],
            group_id=w.gid,
            active_group_id=w.gid,
            admin=admin,
            is_superuser=admin,
            full_name="editor",
            email="editor@t.test",
            platform_role=PlatformRole.SUPER_ADMIN if admin else PlatformRole.NONE,
            workspace_memberships=[SimpleNamespace(group_id=w.gid, workspace_role=role)],
            get_workspace_role=role_in,
            has_workspace_role=lambda group_id, required: role_in(group_id) is not None
            and workspace_role_has_higher_or_equal_privilege(role_in(group_id), required),
        )
        return TestClient(app)

    def committed(make):
        def made(*a, **k):
            item_id = make(*a, **k)
            db_session.commit()
            return item_id

        return made

    def key_of(asset_id):
        db_session.expire_all()
        return db_session.get(Assets, asset_id).storage_key

    yield SimpleNamespace(
        gid=w.gid, sign_in=sign_in, asset=committed(asset), resource=committed(resource), entry=committed(w.entry), store=storage, key_of=key_of
    )
    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    entry_ids = [row[0] for row in db_session.execute(EntryAssets.__table__.select().with_only_columns(EntryAssets.entry_id))]
    for junction in (EntryAssets, EntryResources):
        db_session.execute(junction.__table__.delete().where(junction.entry_id.in_(entry_ids)))
    for model in (Assets, Resources):
        db_session.execute(model.__table__.delete().where(model.group_id == w.gid))
    purge_group_dependents(db_session, w.gid)
    db_session.query(Users).filter(Users.group_id == w.gid).delete()
    db_session.query(Groups).filter(Groups.id == w.gid).delete()
    db_session.commit()
