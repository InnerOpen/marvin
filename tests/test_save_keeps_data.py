"""A normal save keeps what it did not mention, through the real routes.

Covers saving an entry (collection position, role and metadata; pending AI-suggested assets) and updating an
outgoing webhook (subscriptions, payload and headers).
"""

import uuid
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups import Groups
from marvin.db.models.platform import Assets, Collections, Entries, EntryAssets, EntryCollections, EntryTypes
from marvin.db.models.users.roles import WorkspaceRole
from marvin.db.models.users.users import Users
from tests._users import member_of


@fixture
def workspace(db_session):
    gid, uid = uuid.uuid4(), uuid.uuid4()
    slug = f"keep-{gid.hex[:8]}"
    group = Groups(session=db_session, name=slug, slug=slug)
    group.id = gid
    db_session.add(group)
    db_session.flush()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid, group_id=gid, username=slug, email=f"{slug}@t.test", full_name="Keep", password="x",
            is_superuser=False, platform_role="NONE", auth_method="MARVIN",
        )
    )  # fmt: skip
    etype = EntryTypes(session=db_session, group_id=gid, name="Note", slug="note", schema_json={})
    etype.id = uuid.uuid4()
    db_session.add(etype)
    db_session.commit()

    def sign_in(role=WorkspaceRole.ADMIN) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=uid, group_id=gid, active_group_id=gid, admin=False, is_superuser=False,
            full_name="Keep", username=slug, email=f"{slug}@t.test", **member_of(gid, role),
        )  # fmt: skip
        return TestClient(app)

    yield SimpleNamespace(gid=gid, uid=uid, type_id=etype.id, client=sign_in)

    app.dependency_overrides.pop(get_current_user, None)
    from marvin.services.group.group_purge import purge_group_dependents

    db_session.rollback()
    db_session.query(Assets).filter(Assets.group_id == gid).delete()
    purge_group_dependents(db_session, gid)
    db_session.query(Users).filter(Users.id == uid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def _entry(db_session, ws, name: str = "one") -> uuid.UUID:
    entry = Entries(session=db_session, group_id=ws.gid, entry_type_id=ws.type_id, title=name, slug=name)
    db_session.add(entry)
    db_session.commit()
    return entry.id


def _collection(db_session, ws, slug: str) -> uuid.UUID:
    coll = Collections(session=db_session, group_id=ws.gid, name=slug, slug=slug)
    db_session.add(coll)
    db_session.commit()
    return coll.id


def _join(db_session, entry_id, coll_id, sort_order, role=None, metadata=None) -> None:
    db_session.add(EntryCollections(entry_id=entry_id, collection_id=coll_id, sort_order=sort_order, role=role, metadata_json=metadata))
    db_session.commit()


def _membership(db_session, entry_id, coll_id):
    db_session.expire_all()
    return db_session.query(EntryCollections).filter(EntryCollections.entry_id == entry_id, EntryCollections.collection_id == coll_id).one_or_none()


def _asset(db_session, ws, slug: str) -> uuid.UUID:
    aid = uuid.uuid4()
    db_session.execute(
        Assets.__table__.insert().values(
            id=aid, group_id=ws.gid, slug=slug, name=slug, original_filename=f"{slug}.jpg", filename=slug, extension="jpg",
            file_size=1, mime_type="image/jpeg", asset_type="image", checksum=aid.hex, storage_provider="local",
            storage_key=f"k/{aid.hex}.jpg", uploaded_by=ws.uid,
        )
    )  # fmt: skip
    db_session.commit()
    return aid


def _links(db_session, entry_id) -> dict:
    db_session.expire_all()
    return {str(r.asset_id): r for r in db_session.query(EntryAssets).filter(EntryAssets.entry_id == entry_id).all()}


# ── F3-01: the entry editor's Save keeps the entry's place in its collections ──


def test_saving_an_entry_keeps_its_position_in_each_collection(db_session, workspace):
    entry_id = _entry(db_session, workspace)
    first, second = _collection(db_session, workspace, "first"), _collection(db_session, workspace, "second")
    _join(db_session, entry_id, first, 6)
    _join(db_session, entry_id, second, 3)

    # What the editor posts: every membership with its role and metadata, and no position.
    res = workspace.client().patch(
        f"/api/platform/entries/{entry_id}",
        json={"title": "typo fixed", "collection_attachments": [{"collection_id": str(first), "role": "featured", "metadata": {"a": 1}},
                                                               {"collection_id": str(second), "role": None, "metadata": None}]},
    )  # fmt: skip

    assert res.status_code == 200, res.text
    assert _membership(db_session, entry_id, first).sort_order == 6
    assert _membership(db_session, entry_id, second).sort_order == 3
    assert (_membership(db_session, entry_id, first).role, _membership(db_session, entry_id, first).metadata_json) == ("featured", {"a": 1})


def test_an_attachment_added_by_save_goes_last_and_a_removed_one_leaves(db_session, workspace):
    entry_id, other = _entry(db_session, workspace), _entry(db_session, workspace, "other")
    stays, joins, leaves = (_collection(db_session, workspace, s) for s in ("stays", "joins", "leaves"))
    _join(db_session, entry_id, stays, 2)
    _join(db_session, entry_id, leaves, 0)
    _join(db_session, other, joins, 4)

    res = workspace.client().patch(
        f"/api/platform/entries/{entry_id}",
        json={"collection_attachments": [{"collection_id": str(joins)}, {"collection_id": str(stays)}]},
    )

    assert res.status_code == 200, res.text
    assert _membership(db_session, entry_id, stays).sort_order == 2
    assert _membership(db_session, entry_id, joins).sort_order == 5
    assert _membership(db_session, entry_id, leaves) is None


# ── F3-03: replacing the list of collection ids keeps the memberships that stay ──


def test_setting_collection_ids_keeps_role_metadata_and_position_of_the_rest(db_session, workspace):
    entry_id = _entry(db_session, workspace)
    featured, added = _collection(db_session, workspace, "featured"), _collection(db_session, workspace, "added")
    _join(db_session, entry_id, featured, 3, role="featured", metadata={"badge": "new"})

    res = workspace.client().patch(f"/api/platform/entries/{entry_id}", json={"collection_ids": [str(featured), str(added)]})

    assert res.status_code == 200, res.text
    row = _membership(db_session, entry_id, featured)
    assert (row.sort_order, row.role, row.metadata_json) == (3, "featured", {"badge": "new"})
    assert _membership(db_session, entry_id, added) is not None


# ── F3-02: a save leaves pending AI-suggested assets waiting for approval ──


def _suggest(db_session, entry_id, asset_id) -> None:
    db_session.add(EntryAssets(entry_id=entry_id, asset_id=asset_id, role="hero", position=900, metadata_json={"suggested": True, "prompt": "p"}))
    db_session.commit()


def test_saving_an_entry_keeps_its_suggested_assets(db_session, workspace):
    entry_id = _entry(db_session, workspace)
    confirmed, suggested = _asset(db_session, workspace, "confirmed"), _asset(db_session, workspace, "suggested")
    db_session.add(EntryAssets(entry_id=entry_id, asset_id=confirmed, position=0))
    db_session.commit()
    _suggest(db_session, entry_id, suggested)
    client = workspace.client()

    # The editor sends the confirmed assets only, and [] when there are none.
    for attachments in ([{"asset_id": str(confirmed)}], []):
        res = client.patch(f"/api/platform/entries/{entry_id}", json={"asset_attachments": attachments})
        assert res.status_code == 200, res.text
        link = _links(db_session, entry_id)[str(suggested)]
        assert link.metadata_json == {"suggested": True, "prompt": "p"}
    assert str(confirmed) not in _links(db_session, entry_id)

    assert client.patch(f"/api/platform/entries/{entry_id}", json={"asset_ids": []}).status_code == 200
    assert str(suggested) in _links(db_session, entry_id)


def test_attaching_a_suggested_asset_by_save_confirms_it_once(db_session, workspace):
    entry_id = _entry(db_session, workspace)
    suggested = _asset(db_session, workspace, "suggested")
    _suggest(db_session, entry_id, suggested)

    res = workspace.client().patch(f"/api/platform/entries/{entry_id}", json={"asset_attachments": [{"asset_id": str(suggested), "role": "hero"}]})

    assert res.status_code == 200, res.text
    db_session.expire_all()
    rows = db_session.query(EntryAssets).filter(EntryAssets.entry_id == entry_id).all()
    assert [(str(r.asset_id), r.metadata_json) for r in rows] == [(str(suggested), None)]


# ── F6-01 / F6-07: updating a webhook ──

HOOK = {
    "name": "Deploy",
    "url": "https://hooks.example.test/in",
    "webhookType": "event_driven",
    "headers": {"Authorization": "Bearer keep-me"},
    "subscribedEvents": ["webhook_triggered"],
    "customPayload": {"ref": "main"},
}


def _stored_hook(db_session, hook_id):
    from marvin.db.models.groups.webhooks import GroupWebhooksModel

    db_session.expire_all()
    return db_session.get(GroupWebhooksModel, uuid.UUID(hook_id))


def _make_hook(client) -> str:
    res = client.post("/api/groups/webhooks", json=HOOK)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_updating_a_webhook_keeps_the_fields_the_caller_left_out(db_session, workspace):
    client = workspace.client()
    hook_id = _make_hook(client)

    # What the list page's Enable/Disable switch sends.
    res = client.put(
        f"/api/groups/webhooks/{hook_id}",
        json={"name": "Deploy", "url": HOOK["url"], "method": "POST", "webhook_type": "event_driven", "scheduled_time": None, "enabled": False},
    )

    assert res.status_code == 200, res.text
    hook = _stored_hook(db_session, hook_id)
    assert hook.enabled is False
    assert hook.subscribed_events == ["webhook_triggered"]
    assert hook.custom_payload == {"ref": "main"}
    assert hook.headers_json == {"Authorization": "Bearer keep-me"}


def test_an_explicit_null_clears_a_webhooks_headers_payload_and_subscriptions(db_session, workspace):
    client = workspace.client()
    hook_id = _make_hook(client)
    body = {"name": "Deploy", "url": HOOK["url"], "webhookType": "event_driven"}

    res = client.put(f"/api/groups/webhooks/{hook_id}", json={**body, "headers": None, "customPayload": None, "subscribedEvents": None})

    assert res.status_code == 200, res.text
    hook = _stored_hook(db_session, hook_id)
    assert (hook.headers_json, hook.custom_payload, hook.subscribed_events) == (None, None, [])


def test_a_webhook_read_sent_back_keeps_its_headers(db_session, workspace):
    """The events page connects a webhook by sending back what it read, with the subscriptions changed."""
    client = workspace.client()
    hook_id = _make_hook(client)
    read = client.get(f"/api/groups/webhooks/{hook_id}").json()

    res = client.put(f"/api/groups/webhooks/{hook_id}", json={**read, "subscribedEvents": []})

    assert res.status_code == 200, res.text
    hook = _stored_hook(db_session, hook_id)
    assert hook.headers_json == {"Authorization": "Bearer keep-me"}
    assert hook.subscribed_events == []


# ── F3-11: emptying a role or placement metadata box clears it ──


def test_updating_a_placement_clears_what_is_sent_as_null_and_keeps_what_is_left_out(db_session, workspace):
    entry_id, coll_id = _entry(db_session, workspace), _collection(db_session, workspace, "featured")
    _join(db_session, entry_id, coll_id, 0, role="featured", metadata={"badge": "new"})
    client = workspace.client()
    url = f"/api/platform/collections/{coll_id}/entries/{entry_id}"

    assert client.patch(url, json={"role": "hero"}).status_code == 200
    row = _membership(db_session, entry_id, coll_id)
    assert (row.role, row.metadata_json) == ("hero", {"badge": "new"})

    assert client.patch(url, json={"role": None, "metadataJson": None}).status_code == 200
    row = _membership(db_session, entry_id, coll_id)
    assert (row.role, row.metadata_json) == (None, None)


# ── F3-04: metadata sent under the key the pages use is stored ──


def test_asset_metadata_sent_as_metadata_json_is_stored(db_session, workspace):
    asset_id = _asset(db_session, workspace, "pic")

    res = workspace.client().patch(f"/api/platform/assets/{asset_id}", json={"metadataJson": {"credit": "A"}})

    assert res.status_code == 200, res.text
    db_session.expire_all()
    assert db_session.get(Assets, asset_id).metadata_json == {"credit": "A"}


def test_resource_metadata_sent_as_metadata_json_is_stored_on_create_and_update(db_session, workspace):
    from marvin.db.models.platform import Resources

    client = workspace.client()
    res = client.post("/api/platform/resources", json={"name": "Tool", "slug": "tool", "resource_type": "tool", "metadataJson": {"a": 1}})
    assert res.status_code == 201, res.text
    resource_id = uuid.UUID(res.json()["id"])
    try:
        assert db_session.get(Resources, resource_id).metadata_json == {"a": 1}
        assert client.patch(f"/api/platform/resources/{resource_id}", json={"metadataJson": {"a": 2}}).status_code == 200
        db_session.expire_all()
        assert db_session.get(Resources, resource_id).metadata_json == {"a": 2}
    finally:
        db_session.query(Resources).filter(Resources.id == resource_id).delete()
        db_session.commit()
