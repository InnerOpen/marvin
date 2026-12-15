"""Fixtures and helpers that several test modules share, first written for ``test_publishing_expand``."""

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from marvin.app import app
from marvin.core.dependencies import get_publishing_context
from marvin.core.permissions import PermissionChecker, Permissions
from marvin.db.db_setup import engine
from marvin.db.models.groups import Groups
from marvin.db.models.platform import (
    Assets,
    AssetTags,
    Collections,
    Entries,
    EntryAssets,
    EntryCollections,
    EntryResources,
    EntryTags,
    EntryTypes,
    Resources,
    ResourceTags,
    Tags,
)
from marvin.db.models.users.users import Users

SITE_TOKEN = {Permissions.READ_PUBLISHED_ENTRIES: True, Permissions.READ_COLLECTIONS: True}


@contextmanager
def count_queries() -> Iterator[list[str]]:
    """Every SQL statement the engine runs inside the block."""
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def _insert(db_session, model, **values):
    values.setdefault("id", uuid.uuid4())
    db_session.execute(model.__table__.insert().values(**values))
    return values["id"]


@pytest.fixture
def make_workspace(db_session) -> Iterator[Callable[[int], SimpleNamespace]]:
    """Build a workspace whose ``projects`` collection holds ``n`` published entries, each with a
    hero and a gallery asset (tagged), a pending AI-suggested asset, a tagged resource, an entry tag,
    a media link and a membership in a private collection. Plus a draft and an entry of a
    non-publishable type, both in ``projects``."""
    created: list = []

    def build(n: int) -> SimpleNamespace:
        gid = uuid.uuid4()
        marker = gid.hex[:8]
        created.append(gid)
        group = Groups(session=db_session, name=f"pub-exp-{marker}", slug=f"pub-exp-{marker}")
        group.id = gid
        db_session.add(group)
        db_session.flush()

        uid = _insert(
            db_session,
            Users,
            group_id=gid,
            username=f"u-{marker}",
            email=f"u-{marker}@t.test",
            full_name="U",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )

        project = _insert(
            db_session,
            EntryTypes,
            group_id=gid,
            name="Project",
            slug="project",
            schema_json={"fields": [{"key": "video", "type": "embed"}]},
        )
        private_type = _insert(
            db_session,
            EntryTypes,
            group_id=gid,
            name="Inquiry",
            slug="inquiry",
            schema_json={},
            capabilities_json={"publishable": False},
        )
        projects = _insert(db_session, Collections, group_id=gid, name="Projects", slug="projects", is_public=True, sort_order=0)
        hidden = _insert(db_session, Collections, group_id=gid, name="Hidden", slug="hidden", is_public=False, sort_order=1)
        tag = _insert(db_session, Tags, group_id=gid, name="Leather", slug="leather")

        def asset(slug: str) -> uuid.UUID:
            aid = _insert(
                db_session,
                Assets,
                group_id=gid,
                slug=slug,
                name=slug.title(),
                original_filename=f"{slug}.jpg",
                filename=slug,
                extension="jpg",
                file_size=10,
                mime_type="image/jpeg",
                asset_type="image",
                checksum=uuid.uuid4().hex,
                storage_provider="local",
                storage_key=f"k/{uuid.uuid4().hex}",
                uploaded_by=uid,
            )
            _insert(db_session, AssetTags, asset_id=aid, tag_id=tag)
            return aid

        material = _insert(
            db_session,
            Resources,
            group_id=gid,
            slug="waxed-canvas",
            name="Waxed Canvas",
            resource_type="material",
            created_by=uid,
        )
        _insert(db_session, ResourceTags, resource_id=material, tag_id=tag)

        base = datetime(2026, 1, 1, tzinfo=UTC)
        slugs = []
        for i in range(n):
            slug = f"p{i}-{marker}"
            slugs.append(slug)
            eid = _insert(
                db_session,
                Entries,
                group_id=gid,
                entry_type_id=project,
                title=f"Project {i}",
                slug=slug,
                status="published",
                published_at=base + timedelta(days=i),
                summary="s",
                data_json={"video": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "n": i},
                metadata_json={"featured": i == 0},
            )
            _insert(db_session, EntryCollections, entry_id=eid, collection_id=projects, sort_order=n - i, role="item")
            _insert(db_session, EntryCollections, entry_id=eid, collection_id=hidden, sort_order=0)
            _insert(db_session, EntryAssets, entry_id=eid, asset_id=asset(f"hero-{i}"), position=0, role="hero")
            _insert(db_session, EntryAssets, entry_id=eid, asset_id=asset(f"gallery-{i}"), position=1, role="gallery")
            _insert(
                db_session,
                EntryAssets,
                entry_id=eid,
                asset_id=asset(f"suggested-{i}"),
                position=2,
                metadata_json={"suggested": True},
            )
            _insert(db_session, EntryResources, entry_id=eid, resource_id=material, position=0, role="primary-material")
            _insert(db_session, EntryTags, entry_id=eid, tag_id=tag)

        draft = _insert(db_session, Entries, group_id=gid, entry_type_id=project, title="Draft", slug=f"draft-{marker}", status="draft")
        _insert(db_session, EntryCollections, entry_id=draft, collection_id=projects, sort_order=99)
        _insert(db_session, EntryResources, entry_id=draft, resource_id=material, position=0)
        inquiry = _insert(
            db_session,
            Entries,
            group_id=gid,
            entry_type_id=private_type,
            title="Inquiry",
            slug=f"inquiry-{marker}",
            status="published",
            published_at=base,
        )
        _insert(db_session, EntryCollections, entry_id=inquiry, collection_id=projects, sort_order=98)
        db_session.commit()

        return SimpleNamespace(group=SimpleNamespace(id=gid, slug=group.slug), slugs=slugs, draft=f"draft-{marker}", inquiry=f"inquiry-{marker}")

    yield build

    for gid in created:
        entry_ids = [e.id for e in db_session.query(Entries.id).filter(Entries.group_id == gid)]
        for junction in (EntryAssets, EntryResources, EntryCollections, EntryTags):
            db_session.execute(junction.__table__.delete().where(junction.entry_id.in_(entry_ids)))
        asset_ids = [a.id for a in db_session.query(Assets.id).filter(Assets.group_id == gid)]
        db_session.execute(AssetTags.__table__.delete().where(AssetTags.asset_id.in_(asset_ids)))
        resource_ids = [r.id for r in db_session.query(Resources.id).filter(Resources.group_id == gid)]
        db_session.execute(ResourceTags.__table__.delete().where(ResourceTags.resource_id.in_(resource_ids)))
        for model in (Entries, Assets, Resources, Tags, Collections, EntryTypes, Users):
            db_session.execute(model.__table__.delete().where(model.group_id == gid))
        db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


@pytest.fixture
def site(client: TestClient) -> Iterator[Callable[..., TestClient]]:
    """A client whose requests carry a site token of the given workspace and permissions.

    Token validation and the workspace match live in ``get_publishing_context`` and don't depend
    on ``expand``; overriding it pins the permissions each test needs."""

    def as_token(ws: SimpleNamespace, permissions: dict | None = None) -> TestClient:
        checker = PermissionChecker(SITE_TOKEN if permissions is None else permissions)
        app.dependency_overrides[get_publishing_context] = lambda: (None, ws.group, checker)
        return client

    yield as_token
    app.dependency_overrides.pop(get_publishing_context, None)
