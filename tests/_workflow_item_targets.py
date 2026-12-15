# ruff: noqa: E501, F811 — parametrised definitions read best on one line; `ws` is a fixture, not a redefinition
"""Fixtures and helpers that several test modules share, first written for ``test_workflow_item_targets``."""

import uuid
from datetime import UTC, datetime

from tests._workflow_authoring import ws  # noqa: F401


def _asset(ws, name, *, asset_type="image", mime="image/png", trashed=False, created=None, **extra):
    from marvin.db.models.platform import Assets

    slug = f"{name}-{uuid.uuid4().hex[:6]}"
    row = Assets(
        session=ws.session, group_id=ws.gid, slug=slug, name=name, original_filename=f"{name}.bin", filename=f"{name}.bin", extension="bin",
        file_size=3, mime_type=mime, asset_type=asset_type, checksum=uuid.uuid4().hex, storage_provider="local", storage_key=f"it/{slug}",
        uploaded_by=ws.uid, trashed_at=datetime.now(UTC) if trashed else None, **extra,
    )  # fmt: skip
    ws.session.add(row)
    ws.session.flush()
    if created:
        row.created_at = created
    return row


def _resource(ws, name, *, resource_type="supplier", trashed=False, **extra):
    from marvin.db.models.platform import Resources

    row = Resources(
        session=ws.session, group_id=ws.gid, slug=f"{name}-{uuid.uuid4().hex[:6]}", name=name, resource_type=resource_type,
        created_by=ws.uid, trashed_at=datetime.now(UTC) if trashed else None, **extra,
    )  # fmt: skip
    ws.session.add(row)
    ws.session.flush()
    return row
