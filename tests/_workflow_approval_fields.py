"""Fixtures and helpers that several test modules share, first written for ``test_workflow_approval_fields``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")


# Spaces and line breaks at either end are part of the text: the box holds exactly what the step after it sends.
PROMPT = "  A knife chopping “${entry.title}”, close up.\n"
APPROVED = {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}
SEND = {
    "kind": "integration",
    "integration": "signoff",
    "action": "send_contract",
    "args": {"to": "${steps.ok.output.fields.prompt}"},
    "when": APPROVED,
}
ASK = {"kind": "approval", "id": "ok", "message": "Make “${entry.title}”?", "fields": [{"name": "prompt", "label": "Prompt", "value": PROMPT}]}


def _flow(*steps, trigger="entry_published") -> dict:
    return {"trigger": {"type": "event", "event": trigger}, "actions": list(steps)}
