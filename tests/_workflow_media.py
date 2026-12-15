# ruff: noqa: F811 — `ws` is a fixture, not a redefinition
"""Fixtures and helpers that several test modules share, first written for ``test_workflow_media``."""

import hashlib
import io
import uuid

import pytest
from PIL import Image

from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.services.automation.context import event_context
from marvin.services.automation.engine import run_automations_for_event
from marvin.services.automation.recorder import ExecutionRecorder
from tests._workflow_authoring import ws  # noqa: F401


def _png(size=(400, 300), color=(200, 40, 40), mode="RGB", fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, format=fmt)
    return out.getvalue()


def _open(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


# ── The step, through the engine ──────────────────────────────────────────────
@pytest.fixture
def media(ws, tmp_path, monkeypatch):
    """`ws` with its storage in a temporary folder and the events the engine sends recorded instead of dispatched."""
    from marvin.services.event_bus_service.event_bus_service import EventBusService
    from marvin.services.storage import provider_factory
    from marvin.services.storage.local_provider import LocalStorageProvider

    store = LocalStorageProvider(root=tmp_path / "store", public_base_url="/assets")
    monkeypatch.setattr(provider_factory, "get_storage_provider", lambda *a, **k: store)
    monkeypatch.setattr(provider_factory, "provider_for", lambda slug: store)
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(EventBusService, "dispatch", lambda self, **kw: sent.append((kw["event_type"].name, kw.get("document_data"))))
    ws.store, ws.sent = store, sent
    return ws


def _stored(ws, name: str, data: bytes, mime: str = "image/png"):
    """An asset whose bytes are really in the workspace's storage."""
    from marvin.db.models.platform.assets import Assets

    slug = f"{name}-{uuid.uuid4().hex[:6]}"
    key = f"test/{slug}"
    ws.store.put(storage_key=key, file_data=io.BytesIO(data), content_type=mime)
    w, h = _open(data).size if mime.startswith("image/") else (None, None)
    row = Assets(
        session=ws.session, group_id=ws.gid, slug=slug, name=name, original_filename=f"{name}.png", filename=name, extension="png",
        file_size=len(data), mime_type=mime, asset_type="image" if mime.startswith("image/") else "document",
        checksum=hashlib.sha256(data).hexdigest(), width=w, height=h, storage_provider="local", storage_key=key, uploaded_by=ws.uid,
    )  # fmt: skip
    ws.session.add(row)
    ws.session.commit()
    return row


def _workflow(ws, definition: dict, slug: str = "media-wf"):
    row = WorkspaceAutomationModel(
        session=ws.session, group_id=ws.gid, name=slug.replace("-", " ").title(), slug=slug, enabled=True, definition=definition, created_by=ws.uid
    )
    ws.session.add(row)
    ws.session.commit()
    return row


def _fire(ws, event_type: str, document: dict, *, entity=None, entity_type=None, correlation_id="corr-1"):
    ctx = event_context(event_type, document, entity_id=entity, entity_type=entity_type, user_id=ws.uid, correlation_id=correlation_id)
    run_automations_for_event(ws.session, ws.gid, ctx, recorder=ExecutionRecorder(ws.session, ws.gid))
    ws.session.expire_all()


def _derivatives(ws, source):
    from marvin.db.models.platform.assets import Assets

    rows = ws.session.query(Assets).filter(Assets.group_id == ws.gid).all()
    return [a for a in rows if (a.metadata_json or {}).get("derived_from") == str(source.id)]


def _last_run(ws, slug="media-wf"):
    from marvin.db.models.groups.automation_executions import AutomationExecutionModel

    return (
        ws.session.query(AutomationExecutionModel)
        .filter_by(group_id=ws.gid, automation_slug=slug)
        .order_by(AutomationExecutionModel.started_at.desc())
        .first()
    )


def _entry(ws, title="Harbour"):
    from marvin.db.models.platform.entries import Entries

    entry = Entries(
        session=ws.session, group_id=ws.gid, entry_type_id=uuid.UUID(ws.et["id"]), title=title,
        slug=f"{title.lower()}-{uuid.uuid4().hex[:6]}", status="draft", data_json={}, metadata_json={},
    )  # fmt: skip
    ws.session.add(entry)
    ws.session.commit()
    return entry


def _link(ws, entry, asset, role):
    from marvin.db.models.platform.entry_assets import EntryAssets

    ws.session.add(EntryAssets(entry_id=entry.id, asset_id=asset.id, role=role, position=0))
    ws.session.commit()
