"""
Tests for publishing API endpoints.

Verifies that publishing endpoints work correctly and handle errors properly.
"""

from fastapi.testclient import TestClient


class TestPublishingAPI:
    """Tests for publishing API endpoints."""

    def test_workspace_info_requires_authentication(self, client: TestClient):
        """Test that workspace info endpoint requires authentication."""
        response = client.get("/api/publish/test-workspace")

        assert response.status_code == 401

    def test_entries_list_requires_authentication(self, client: TestClient):
        """Test that entries list endpoint requires authentication."""
        response = client.get("/api/publish/test-workspace/entries")

        assert response.status_code == 401

    def test_entry_detail_requires_authentication(self, client: TestClient):
        """Test that entry detail endpoint requires authentication."""
        response = client.get("/api/publish/test-workspace/entries/test-entry")

        assert response.status_code == 401

    def test_collections_list_requires_authentication(self, client: TestClient):
        """Test that collections list endpoint requires authentication."""
        response = client.get("/api/publish/test-workspace/collections")

        assert response.status_code == 401

    def test_collection_detail_requires_authentication(self, client: TestClient):
        """Test that collection detail endpoint requires authentication."""
        response = client.get("/api/publish/test-workspace/collections/test-collection")

        assert response.status_code == 401

    def test_assets_and_resources_lists_are_gone(self, client: TestClient):
        """Entries carry their assets and resources, so the publishing API has no list endpoints for them."""
        assert client.get("/api/publish/test-workspace/assets").status_code == 404
        assert client.get("/api/publish/test-workspace/resources").status_code == 404

    def test_invalid_workspace_slug_returns_error(self, client: TestClient):
        """Test that invalid workspace slugs return appropriate errors."""
        # Use a clearly invalid workspace slug
        response = client.get(
            "/api/publish/nonexistent-workspace-12345/entries",
            headers={"Authorization": "Bearer invalid-token"},
        )

        assert response.status_code == 401


class TestPublishedEntryDataNormalization:
    """`PublishedEntryRead.data` must always be an object, even when the entry stores no custom
    data (``data_json`` is SQL NULL). Regression: a NULL ``data_json`` used to fail response
    validation and 500 the published-entry endpoint."""

    def _read(self, **overrides):
        from marvin.schemas.publishing import PublishedEntryRead

        base = {"slug": "x", "title": "X", "entry_type": "page"}
        base.update(overrides)
        return PublishedEntryRead(**base)

    def test_null_data_normalizes_to_empty_dict(self):
        assert self._read(data=None).data == {}

    def test_missing_data_defaults_to_empty_dict(self):
        assert self._read().data == {}

    def test_dict_data_is_preserved(self):
        assert self._read(data={"body": "hello"}).data == {"body": "hello"}


class TestPublishedEntryListItemCarriesData:
    """List items carry the entry's schema fields so a site can render a collection from one
    request. Without this, clients re-fetch every entry (N+1); on a 280-entry collection that
    timed out and dropped entries. ``data`` follows the same never-null contract as the detail."""

    def _item(self, **overrides):
        from marvin.schemas.publishing import PublishedEntryListItem

        base = {"slug": "x", "title": "X", "entry_type": "artwork", "status": "published"}
        base.update(overrides)
        return PublishedEntryListItem(**base)

    def test_list_item_data_is_preserved(self):
        assert self._item(data={"medium": "Acrylic on canvas", "size": "20 × 20 in"}).data == {
            "medium": "Acrylic on canvas",
            "size": "20 × 20 in",
        }

    def test_list_item_null_data_normalizes_to_empty_dict(self):
        assert self._item(data=None).data == {}

    def test_list_item_missing_data_defaults_to_empty_dict(self):
        assert self._item().data == {}

    def test_list_item_serializes_data_and_description(self):
        dumped = self._item(data={"body": "hi"}, description="A lede").model_dump(by_alias=True)
        assert dumped["data"] == {"body": "hi"}
        assert dumped["description"] == "A lede"

    def test_entry_to_list_item_copies_data_json_and_description(self):
        from types import SimpleNamespace

        from marvin.routes.publish.publishing_controller import _entry_to_list_item

        entry = SimpleNamespace(
            slug="weightless-hour",
            title="Weightless Hour",
            entry_type=SimpleNamespace(slug="artwork", rendering_json=None, capabilities_json=None),
            summary="Acrylic on canvas",
            description="Sold. 20 × 20 in.",
            data_json={"medium": "Acrylic on canvas", "status": "sold"},
            metadata_json=None,
            published_at=None,
            status="published",
            entry_collections=[],
            entry_assets=[],
            entry_resources=[],
            tag_names=[],
        )

        item = _entry_to_list_item(entry)

        assert item.data == {"medium": "Acrylic on canvas", "status": "sold"}
        assert item.description == "Sold. 20 × 20 in."


class TestNonPublishableTypesStayPrivate:
    """Entries of a type with `publishable: false` (submissions) are never served by the publishing
    API, even when a workflow moves them to `published` as a lifecycle status."""

    def test_non_publishable_ids_picks_only_explicit_false(self):
        from types import SimpleNamespace

        from marvin.services.publish_visibility import non_publishable_type_ids

        types = [
            SimpleNamespace(id="newsletter", capabilities_json={"publishable": False, "submittable": True}),
            SimpleNamespace(id="artwork", capabilities_json={"publishable": True}),
            SimpleNamespace(id="page", capabilities_json=None),
            SimpleNamespace(id="legacy", capabilities_json={}),
        ]
        assert non_publishable_type_ids(types) == ["newsletter"]


class TestOnlyPublishableTypes:
    """`_only_publishable_types` keeps entries of non-publishable types out of a publishing query, whatever their status.

    Run against real rows: a submittable type's entries can be moved to `published` as a workflow status, and that must never make them public.
    """

    @staticmethod
    def _workspace(db_session):
        from contextlib import ExitStack

        from tests._workspaces import throwaway_workspace

        stack = ExitStack()
        return stack, stack.enter_context(throwaway_workspace(db_session, "pubtypes"))

    @staticmethod
    def _entry(db_session, ws, entry_type, slug):
        from marvin.db.models.platform.entries import Entries

        row = Entries(session=db_session, group_id=ws.gid, entry_type_id=entry_type.id, title=slug, slug=slug, status="published", data_json={})
        db_session.add(row)
        db_session.flush()
        return row

    @staticmethod
    def _type(db_session, ws, slug, capabilities):
        from marvin.db.models.platform.entry_types import EntryTypes

        row = EntryTypes(session=db_session, group_id=ws.gid, slug=slug, name=slug, schema_json={"fields": []}, capabilities_json=capabilities)
        db_session.add(row)
        db_session.flush()
        return row

    def _kept(self, db_session, ws):
        from marvin.db.models.platform.entries import Entries
        from marvin.routes.publish.publishing_controller import _only_publishable_types

        query = db_session.query(Entries).filter(Entries.group_id == ws.gid)
        return {e.slug for e in _only_publishable_types(db_session, ws.gid, query).all()}

    def test_a_published_entry_of_a_non_publishable_type_is_left_out(self, db_session):
        stack, ws = self._workspace(db_session)
        with stack:
            private = self._type(db_session, ws, "newsletter", {"publishable": False, "submittable": True})
            public = self._type(db_session, ws, "artwork", {"publishable": True})
            unset = self._type(db_session, ws, "page", None)
            self._entry(db_session, ws, private, "a-private-one")
            self._entry(db_session, ws, public, "a-public-one")
            self._entry(db_session, ws, unset, "an-unset-one")
            db_session.commit()
            assert self._kept(db_session, ws) == {"a-public-one", "an-unset-one"}

    def test_a_workspace_with_only_publishable_types_loses_nothing(self, db_session):
        stack, ws = self._workspace(db_session)
        with stack:
            public = self._type(db_session, ws, "artwork", {"publishable": True})
            self._entry(db_session, ws, public, "one")
            self._entry(db_session, ws, public, "two")
            db_session.commit()
            assert self._kept(db_session, ws) == {"one", "two"}

    def test_another_workspaces_private_type_does_not_hide_this_ones_entries(self, db_session):
        from tests._workspaces import throwaway_workspace

        stack, ws = self._workspace(db_session)
        with stack, throwaway_workspace(db_session, "pubtypes-other") as other:
            self._type(db_session, other, "secret", {"publishable": False})
            mine = self._type(db_session, ws, "secret", {"publishable": True})
            self._entry(db_session, ws, mine, "mine")
            db_session.commit()
            assert self._kept(db_session, ws) == {"mine"}
