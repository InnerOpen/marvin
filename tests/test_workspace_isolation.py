"""One workspace never reads or writes another's rows through an id it was handed: workspace A is the caller,
workspace B owns the ids."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups import Groups
from marvin.db.models.platform import (
    Assets,
    Collections,
    Entries,
    EntryAssets,
    EntryCollections,
    EntryResources,
    EntryTypes,
    Resources,
)
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from tests._users import member_of

RECIPE = {"assets": {"roles": [{"role": "hero", "derive": ["grade:warm"]}]}}


def _workspace(session, name: str) -> SimpleNamespace:
    """A workspace holding one entry, with one image asset and one resource linked to it, in one collection."""
    gid = uuid.uuid4()
    marker = gid.hex[:8]
    group = Groups(session=session, name=f"{name}-{marker}", slug=f"{name}-{marker}")
    group.id = gid
    session.add(group)
    session.flush()
    uid = uuid.uuid4()
    session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=gid, username=f"{name}-{marker}", email=f"{name}-{marker}@t.test", full_name=name, password="x",
            is_superuser=False, platform_role="NONE", auth_method="MARVIN",
        )
    )  # fmt: skip
    kind = EntryTypes(session=session, group_id=gid, name="Note", slug="note", schema_json={}, recipe_json=RECIPE)
    asset = Assets(
        session=session, group_id=gid, slug=f"{name}-photo", name=f"{name} photo", original_filename="p.png", filename="p.png",
        extension="png", file_size=1, mime_type="image/png", asset_type="image", checksum=marker, storage_provider="local",
        storage_key=f"{gid}/p.png", alt_text=f"{name} alt text", uploaded_by=uid,
    )  # fmt: skip
    resource = Resources(session=session, group_id=gid, slug=f"{name}-supplier", name=f"{name} supplier", resource_type="supplier", created_by=uid)
    collection = Collections(session=session, group_id=gid, name="Shelf", slug="shelf")
    session.add_all([kind, asset, resource, collection])
    session.flush()
    entry = Entries(session=session, group_id=gid, entry_type_id=kind.id, title=f"{name} entry", slug=f"{name}-entry", status="draft")
    session.add(entry)
    session.flush()
    session.add_all(
        [
            EntryAssets(entry_id=entry.id, asset_id=asset.id, role="hero", position=0),
            EntryResources(entry_id=entry.id, resource_id=resource.id, position=0),
            EntryCollections(entry_id=entry.id, collection_id=collection.id, sort_order=0, role="own-role"),
        ]
    )
    session.commit()
    return SimpleNamespace(
        gid=gid, uid=uid, entry_type_id=kind.id, entry_id=entry.id,
        asset_id=asset.id, resource_id=resource.id, collection_id=collection.id,
    )  # fmt: skip


def _remove(session, ws) -> None:
    entry_ids = [row.id for row in session.query(Entries.id).filter(Entries.group_id == ws.gid)]
    for junction in (EntryAssets, EntryResources, EntryCollections):
        session.query(junction).filter(junction.entry_id.in_(entry_ids)).delete()
    for model in (Entries, Assets, Resources, Collections, EntryTypes):
        session.query(model).filter(model.group_id == ws.gid).delete()
    session.query(Users).filter(Users.id == ws.uid).delete()
    session.query(Groups).filter(Groups.id == ws.gid).delete()
    session.commit()


@pytest.fixture
def two(db_session):
    a, b = _workspace(db_session, "mine"), _workspace(db_session, "theirs")
    yield SimpleNamespace(session=db_session, a=a, b=b)
    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    for ws in (a, b):
        _remove(db_session, ws)


def _editor_of(ws) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=ws.uid,
        group_id=ws.gid,
        active_group_id=ws.gid,
        admin=False,
        is_superuser=False,
        full_name="Editor",
        email="editor@t.test",
        **member_of(ws.gid, WorkspaceRole.EDITOR),
    )
    return TestClient(app)


# ── An entry's place in a collection ────────────────────────────────────────


def _placement(two, ws):
    two.session.expire_all()
    return two.session.query(EntryCollections).filter_by(collection_id=ws.collection_id, entry_id=ws.entry_id).one()


def test_another_workspaces_collection_placement_cannot_be_changed(two):
    res = _editor_of(two.a).patch(
        f"/api/platform/collections/{two.b.collection_id}/entries/{two.b.entry_id}", json={"role": "changed", "metadataJson": {"x": 1}}
    )

    assert res.status_code == 404, res.text
    row = _placement(two, two.b)
    assert (row.role, row.metadata_json) == ("own-role", None)


def test_a_workspaces_own_collection_placement_can_be_changed(two):
    res = _editor_of(two.a).patch(f"/api/platform/collections/{two.a.collection_id}/entries/{two.a.entry_id}", json={"role": "cover"})

    assert res.status_code == 200, res.text
    assert _placement(two, two.a).role == "cover"


# ── Media enrichment ────────────────────────────────────────────────────────


def test_media_enrichment_ignores_another_workspaces_entry(two, monkeypatch):
    from marvin.repos.repository_factory import AllRepositories
    from marvin.services.ai.media.enrichment import MediaEnrichmentService
    from marvin.services.assets import AssetStorageService

    made = []

    def create_derivative(**kwargs):
        made.append(kwargs["source"].id)
        raise RuntimeError("stop here")

    monkeypatch.setattr(AssetStorageService, "for_workspace", classmethod(lambda cls, repos: SimpleNamespace(create_derivative=create_derivative)))
    monkeypatch.setattr(MediaEnrichmentService, "_produce", lambda self, token, src, assets_svc: b"derived")

    def run(entry_id):
        repos = AllRepositories(two.session, group_id=two.a.gid)
        return MediaEnrichmentService(two.session, repos, two.a.gid).run_for_entry(entry_id)

    assert run(two.b.entry_id) == []
    assert made == []

    run(two.a.entry_id)  # its own entry is still worked on
    assert made == [two.a.asset_id]
