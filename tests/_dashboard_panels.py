# ruff: noqa: F811 — `ws` / `workspace` are fixtures, not redefinitions
"""Fixtures and helpers that several test modules share, first written for ``test_dashboard_panels``."""

import uuid

from marvin.db.models.groups.automation_executions import AutomationExecutionModel
from marvin.db.models.groups.automations import WorkspaceAutomationModel
from marvin.db.models.platform.entries import Entries
from tests._workflow_authoring import ws  # noqa: F401


def _entry(ws, title, status="draft", **cols):
    entry = Entries(
        session=ws.session, group_id=ws.gid, entry_type_id=uuid.UUID(ws.et["id"]), title=title,
        slug=f"{title.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}", status=status, data_json={}, metadata_json={}, **cols,
    )  # fmt: skip
    ws.session.add(entry)
    return entry


def _workflow(ws, name="Nightly digest"):
    row = WorkspaceAutomationModel(
        session=ws.session, group_id=ws.gid, name=name, slug=f"wf-{uuid.uuid4().hex[:6]}", enabled=True,
        definition={"trigger": {"type": "manual"}, "actions": [{"kind": "entry", "op": "publish"}]},
    )  # fmt: skip
    ws.session.add(row)
    ws.session.flush()
    return row


def _run(ws, automation, status, started_at):
    row = AutomationExecutionModel(
        session=ws.session, group_id=ws.gid, automation_id=automation.id, automation_slug=automation.slug,
        trigger_type="manual", status=status, started_at=started_at,
    )  # fmt: skip
    ws.session.add(row)
    return row
