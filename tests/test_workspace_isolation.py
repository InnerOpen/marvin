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
    EntryTags,
    EntryTypes,
    Resources,
    Tags,
)
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from marvin.services.group.group_purge import purge_group_dependents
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
    for junction in (EntryAssets, EntryResources, EntryCollections, EntryTags):
        session.query(junction).filter(junction.entry_id.in_(entry_ids)).delete()
    purge_group_dependents(session, ws.gid)  # what writing through the API leaves behind (events, versions)
    for model in (Entries, Assets, Resources, Collections, Tags, EntryTypes):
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


# ── Assets and resources in AI prompts and on drafts ────────────────────────


def test_the_ai_context_never_loads_another_workspaces_assets_or_resources(two):
    from marvin.services.ai.context import ContextBuilder

    def context(entry_id):
        builder = ContextBuilder(two.session, two.a.gid)
        return builder.with_entry(entry_id).with_assets(entry_id).with_resources(entry_id).build()

    foreign = context(two.b.entry_id)
    assert (foreign.entry, foreign.assets, foreign.resources) == (None, [], [])

    own = context(two.a.entry_id)
    assert [a["id"] for a in own.assets] == [str(two.a.asset_id)]
    assert [r["id"] for r in own.resources] == [str(two.a.resource_id)]


def _links(two, entry_id):
    two.session.expire_all()
    return (
        {row.asset_id for row in two.session.query(EntryAssets).filter_by(entry_id=entry_id)},
        {row.resource_id for row in two.session.query(EntryResources).filter_by(entry_id=entry_id)},
    )


FOREIGN_LINKS = {
    "assetIds": lambda b: [str(b.asset_id)],
    "assetAttachments": lambda b: [{"asset_id": str(b.asset_id), "role": "hero"}],
    "resourceIds": lambda b: [str(b.resource_id)],
    "resourceAttachments": lambda b: [{"resource_id": str(b.resource_id)}],
}


@pytest.mark.parametrize("field", FOREIGN_LINKS)
def test_an_entry_cannot_be_updated_to_link_another_workspaces_rows(two, field):
    before = _links(two, two.a.entry_id)

    res = _editor_of(two.a).patch(f"/api/platform/entries/{two.a.entry_id}", json={"title": "New", field: FOREIGN_LINKS[field](two.b)})

    assert res.status_code == 400, res.text
    assert _links(two, two.a.entry_id) == before
    assert two.session.get(Entries, two.a.entry_id).title == "mine entry"  # refused before anything is written


@pytest.mark.parametrize("field", FOREIGN_LINKS)
def test_an_entry_cannot_be_created_linking_another_workspaces_rows(two, field):
    body = {"entryTypeId": str(two.a.entry_type_id), "title": "Borrowed", field: FOREIGN_LINKS[field](two.b)}

    res = _editor_of(two.a).post("/api/platform/entries", json=body)

    assert res.status_code == 400, res.text
    assert two.session.query(Entries).filter_by(group_id=two.a.gid, title="Borrowed").count() == 0


def test_an_entry_cannot_be_placed_in_another_workspaces_collection(two):
    def placed():
        two.session.expire_all()
        return {row.entry_id for row in two.session.query(EntryCollections).filter_by(collection_id=two.b.collection_id)}

    client = _editor_of(two.a)
    bodies = [{"collectionIds": [str(two.b.collection_id)]}, {"collectionAttachments": [{"collection_id": str(two.b.collection_id)}]}]
    for body in bodies:
        res = client.patch(f"/api/platform/entries/{two.a.entry_id}", json=body)
        assert res.status_code == 400, res.text
        res = client.post("/api/platform/entries", json={"entryTypeId": str(two.a.entry_type_id), "title": "Placed", **body})
        assert res.status_code == 400, res.text

    assert placed() == {two.b.entry_id}


def test_a_collection_cannot_take_another_workspaces_entry(two):
    def held_by_others():
        two.session.expire_all()
        return two.session.query(EntryCollections).filter(EntryCollections.entry_id == two.b.entry_id).count()

    client = _editor_of(two.a)
    body = {"entryIds": [str(two.b.entry_id)]}

    res = client.patch(f"/api/platform/collections/{two.a.collection_id}", json=body)
    assert res.status_code == 400, res.text
    res = client.post("/api/platform/collections", json={"name": "Borrowed", **body})
    assert res.status_code == 400, res.text

    assert held_by_others() == 1  # its own workspace's collection only
    assert two.session.query(Collections).filter_by(group_id=two.a.gid, name="Borrowed").count() == 0
    assert client.patch(f"/api/platform/collections/{two.a.collection_id}", json={"entryIds": [str(two.a.entry_id)]}).status_code == 200


def test_an_entry_cannot_take_another_workspaces_tag(two):
    tag = Tags(session=two.session, group_id=two.b.gid, name="Theirs", slug="theirs")
    two.session.add(tag)
    two.session.commit()
    tag_id = tag.id

    res = _editor_of(two.a).patch(f"/api/platform/entries/{two.a.entry_id}", json={"tagIds": [str(tag_id)]})

    two.session.expire_all()
    assert res.status_code == 400, res.text
    assert two.session.query(EntryTags).filter_by(tag_id=tag_id).count() == 0


def test_an_entry_still_links_its_own_workspaces_rows(two):
    body = {"assetIds": [str(two.a.asset_id)], "resourceIds": [str(two.a.resource_id)]}

    res = _editor_of(two.a).patch(f"/api/platform/entries/{two.a.entry_id}", json=body)

    assert res.status_code == 200, res.text
    assert _links(two, two.a.entry_id) == ({two.a.asset_id}, {two.a.resource_id})
