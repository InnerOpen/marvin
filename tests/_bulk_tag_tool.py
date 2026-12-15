"""Fixtures and helpers that several test modules share, first written for ``test_bulk_tag_tool``."""

import uuid

from pytest import fixture

from marvin.db.models.platform import Assets, AssetTags, CollectionAssets, Collections


def _asset(db_session, gid, uid, slug, name, asset_type, ext="jpg", mime="image/jpeg"):
    aid = uuid.uuid4()
    db_session.execute(
        Assets.__table__.insert().values(
            id=aid,
            group_id=gid,
            slug=slug,
            name=name,
            original_filename=f"{slug}.{ext}",
            filename=slug,
            extension=ext,
            file_size=10,
            mime_type=mime,
            asset_type=asset_type,
            checksum=uuid.uuid4().hex,
            storage_provider="local",
            storage_key=f"k/{aid.hex}",
            uploaded_by=uid,
        )
    )
    return aid


@fixture
def ws(db_session):
    """A workspace with 2 image + 1 svg + 1 document asset."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.users.users import Users

    gid = uuid.uuid4()
    marker = gid.hex[:8]
    g = Groups(session=db_session, name=f"blk-{marker}", slug=f"blk-{marker}")
    g.id = gid
    db_session.add(g)
    db_session.flush()

    uid = uuid.uuid4()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=f"u-{marker}",
            email=f"u-{marker}@t.test",
            full_name="U",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )

    ids = {
        "img1": _asset(db_session, gid, uid, "img-1", "Photo One", "image"),
        "img2": _asset(db_session, gid, uid, "img-2", "Photo Two", "image"),
        "svg1": _asset(db_session, gid, uid, "logo", "Logo", "svg", ext="svg", mime="image/svg+xml"),
        "doc1": _asset(db_session, gid, uid, "spec", "Spec", "document", ext="pdf", mime="application/pdf"),
    }
    db_session.commit()

    yield gid, ids

    db_session.query(CollectionAssets).delete()
    db_session.query(Collections).filter(Collections.group_id == gid).delete()
    db_session.query(AssetTags).delete()
    from marvin.db.models.platform import Tags

    db_session.query(Tags).filter(Tags.group_id == gid).delete()
    db_session.execute(Assets.__table__.delete().where(Assets.group_id == gid))
    db_session.execute(Users.__table__.delete().where(Users.group_id == gid))
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


# ── big bulk writes ask first (tools/bulk_writes.py) ──────────────────────────
# 4 assets × 6 tags = 24 links: over both thresholds. 2 assets × 3 tags stays direct.
_SIX_TAGS = ["red", "blue", "green", "portrait", "landscape", "large-format"]
_ALL_ASSETS = {"entity_type": "asset", "filter": {"asset_types": ["image", "svg", "document"]}}


def _links(db_session, ids):
    return db_session.query(AssetTags).filter(AssetTags.asset_id.in_(list(ids.values()))).count()


# ── nobody to ask: MarvinMCP's direct invoke and the stateless run_agent ──────


def _invoke(db_session, gid, args):
    """POST /api/ai/tools/attach_tag/invoke as MarvinMCP does, signed in as an EDITOR of the workspace."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from marvin.app import app
    from marvin.core.dependencies import get_current_user
    from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
    from marvin.db.models.users.users import Users

    uid = db_session.query(Users.id).filter(Users.group_id == gid).scalar()
    role = WorkspaceRole.EDITOR
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uid,
        group_id=gid,
        active_group_id=gid,
        admin=False,
        is_superuser=False,
        full_name="U",
        email="u@t.test",
        platform_role=PlatformRole.NONE,
        workspace_memberships=[SimpleNamespace(group_id=gid, workspace_role=role)],
        get_workspace_role=lambda group_id: role if str(group_id) == str(gid) else None,
    )
    try:
        res = TestClient(app).post("/api/ai/tools/attach_tag/invoke", json={"args": args, "source": "mcp"})
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert res.status_code == 200, res.text
    return res.json()
