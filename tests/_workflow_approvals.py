"""Fixtures and helpers that several test modules share, first written for ``test_workflow_approvals``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

import uuid  # noqa: E402

from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction  # noqa: E402

from marvin.services.automation import approvals  # noqa: E402
from marvin.services.automation.authoring import draft_issues  # noqa: E402
from marvin.services.automation.authz import ROLE_EDITOR  # noqa: E402
from tests._workflow_library import _entry, ws  # noqa: F401, E402

APPROVED = {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}
DEFINITION = {
    "trigger": {"type": "event", "event": "entry_published"},
    "actions": [
        {"kind": "approval", "id": "ok", "message": "Feature “${entry.title}” on the home page?"},
        {"kind": "entry", "op": "set_metadata", "metadata": {"featured": True}, "when": APPROVED},
        {"kind": "entry", "op": "set_metadata", "metadata": {"not_featured": "${steps.ok.output.decision}"}, "when": {"not": APPROVED}},
    ],
}


class _SignOff(IntegrationProvider):
    """An integration whose action needs a person's approval (like Instagram's private reply)."""

    slug = "signoff"
    name = "Sign-off (fake)"
    actions = (ProviderAction(key="send_contract", label="Send contract", requires_approval=True),)

    def __init__(self):
        self.calls = []

    def run_action(self, key, args, ctx):
        self.calls.append((key, dict(args)))
        return {"sent": True}


def _install(ws, definition=DEFINITION):  # noqa: F811
    from marvin.db.models.groups.automations import WorkspaceAutomationModel

    assert draft_issues(ws.session, ws.gid, definition) == []
    row = WorkspaceAutomationModel(
        session=ws.session,
        group_id=ws.gid,
        name="Feature with sign-off",
        slug=f"sign-off-{uuid.uuid4().hex[:6]}",
        enabled=True,
        definition=definition,
    )
    ws.session.add(row)
    ws.session.commit()
    return row


def _runs(ws, row):  # noqa: F811
    from marvin.db.models.groups.automation_executions import AutomationExecutionModel

    rows = ws.session.query(AutomationExecutionModel).filter_by(group_id=ws.gid, automation_id=row.id).all()
    # Two runs can start in the same tick: the one resumed from another (retry_of) comes after it.
    return sorted(rows, key=lambda r: (r.started_at, r.retry_of_id is not None))


def _published(ws, title="Engraving brass"):  # noqa: F811
    article = _entry(ws, "article", title, status="published", data={"body": "x"})
    return article


def _waiting(ws):  # noqa: F811
    (row,) = approvals.pending(ws.session, ws.gid, ROLE_EDITOR)
    return row


# ── an action that needs approval ────────────────────────────────────────────


@pytest.fixture
def signoff(ws, monkeypatch):  # noqa: F811
    from marvin.db.models.groups.integrations import IntegrationModel

    provider = _SignOff()
    monkeypatch.setitem(INTEGRATION_REGISTRY, "signoff", provider)
    ws.session.add(
        IntegrationModel(session=ws.session, group_id=ws.gid, provider="signoff", name="Sign-off", slug="signoff", enabled=True, config={})
    )
    ws.session.commit()
    return provider
