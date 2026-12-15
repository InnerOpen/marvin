"""Unit tests for services.ai.entity_resolve.resolve_entity_id (what the controller's `_resolve_entity_id` delegates to).

Ops accept a UUID or a slug for entity_id (MCP/CLI callers work in slugs); this resolver
normalizes a UUID and resolves a slug → the entity's id for entry/asset/resource.
"""

import uuid

from marvin.services.ai.entity_resolve import resolve_entity_id
from tests._remote_mcp_oauth import ws  # noqa: F401 — the fixture


def test_none_passes_through():
    assert resolve_entity_id(None, None, "resource", None) is None


def test_uuid_is_normalized_and_returned():
    u = str(uuid.uuid4())
    result = resolve_entity_id(None, None, "resource", u)
    assert str(result) == u
    assert isinstance(result, uuid.UUID)


def test_unknown_entity_type_returns_input_unchanged():
    assert resolve_entity_id(None, None, "widget", "some-slug") == "some-slug"


def test_slug_resolves_to_entity_id(db_session, ws):  # noqa: F811 — the fixture
    from marvin.db.models.platform.resources import Resources

    owner = ws()
    res = Resources(session=db_session, group_id=owner.gid, slug="merino-wool", name="Merino wool", resource_type="material", created_by=owner.uid)
    db_session.add(res)
    db_session.commit()
    try:
        assert resolve_entity_id(db_session, owner.gid, "resource", "merino-wool") == res.id
    finally:
        db_session.query(Resources).filter(Resources.group_id == owner.gid).delete()
        db_session.commit()


def test_unresolvable_slug_returns_input(db_session, ws):  # noqa: F811 — the fixture
    # no matching row → return the input so downstream loaders 404 as before
    owner = ws()
    assert resolve_entity_id(db_session, owner.gid, "entry", "ghost-slug") == "ghost-slug"
    assert resolve_entity_id(db_session, owner.gid, "resource", "ghost-slug") == "ghost-slug"


def test_a_slug_that_parses_as_a_uuid_still_resolves(db_session, ws):  # noqa: F811 — the fixture
    """An Instagram import slugs assets by a 32-digit media id, which uuid.UUID() accepts: it isn't an id here, so the
    slug lookup must still run (every by-slug tool call failed for those assets before)."""
    from marvin.db.models.platform.assets import Assets

    owner = ws()
    slug = "17915046677254758672811514388894"
    asset = Assets(
        session=db_session, group_id=owner.gid, slug=slug, name="Post", original_filename="p.jpg", filename="p", extension="jpg",
        file_size=1, mime_type="image/jpeg", asset_type="image", checksum=uuid.uuid4().hex, storage_provider="local",
        storage_key=f"lib/{owner.gid.hex}", uploaded_by=owner.uid,
    )  # fmt: skip
    db_session.add(asset)
    db_session.commit()
    try:
        assert resolve_entity_id(db_session, owner.gid, "asset", slug) == asset.id
        assert resolve_entity_id(db_session, owner.gid, "asset", str(asset.id)) == asset.id
        unknown = uuid.uuid4()
        assert resolve_entity_id(db_session, owner.gid, "asset", str(unknown)) == unknown  # still a UUID: loaders 404 as before
        # an empty id passes through, a UUID of a type with no slug lookup is normalised, an unknown type is left alone
        assert resolve_entity_id(db_session, owner.gid, "asset", None) is None
        assert resolve_entity_id(db_session, owner.gid, "widget", str(unknown)) == unknown
        assert resolve_entity_id(db_session, owner.gid, "widget", "some-slug") == "some-slug"
    finally:
        db_session.query(Assets).filter(Assets.group_id == owner.gid).delete()
        db_session.commit()
