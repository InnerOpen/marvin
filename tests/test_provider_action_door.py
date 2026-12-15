"""Provider actions are called in one place, so the approval rule holds for every caller (`services/integrations/invoke.py`)."""

import ast
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

import marvin
from marvin.services.integrations.invoke import ApprovalRequiredError, run_provider_action

SOURCE = Path(marvin.__file__).parent


def _provider(*actions):
    called = []
    provider = SimpleNamespace(actions=actions, run_action=lambda key, args, ctx: called.append(key) or {"ok": True})
    return provider, called


def _action(key="send", **over):
    return SimpleNamespace(**{"key": key, "requires_approval": False, "capability": "notify", **over})


@pytest.mark.parametrize("action", [_action(requires_approval=True), _action(capability="social.post")], ids=["declared", "public"])
def test_an_unapproved_gated_action_is_refused_before_the_call(action):
    provider, called = _provider(action)

    with pytest.raises(ApprovalRequiredError):
        run_provider_action(provider, "send", {}, None, approved=False)

    assert called == []
    assert run_provider_action(provider, "send", {}, None, approved=True) == {"ok": True}


def test_an_ungated_action_needs_no_approval():
    provider, called = _provider(_action())

    run_provider_action(provider, "send", {}, None, approved=False)

    assert called == ["send"]


def test_nothing_else_calls_a_provider():
    """`x.run_action(...)` on a provider appears only in invoke.py (the automation's own `run_action` step runner and the
    engine's method of that name are not provider calls)."""
    callers = set()
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run_action":
                if "provider" in ast.unparse(node.func.value).lower():
                    callers.add(path.relative_to(SOURCE).as_posix())

    assert callers == {"services/integrations/invoke.py"}


class _Route:
    integration_id = uuid.uuid4()
    action = "send"
    args: dict = {}


def test_an_alert_route_cannot_use_a_gated_action(monkeypatch):
    from marvin.services import alerting

    gated = SimpleNamespace(
        key="send",
        label="Send",
        capability="notify",
        requires_approval=True,
        input_schema={"properties": {"text": {"type": "string"}}},
    )
    provider, called = _provider(gated)
    monkeypatch.setattr("marvin.services.integrations.get_provider", lambda key: provider)
    conn = SimpleNamespace(id=_Route.integration_id, name="Chat", provider="chat", enabled=True)
    scope = SimpleNamespace(name="alerts", where="this workspace", connections=lambda session: [conn])

    assert alerting.targets(scope, None) == []
    delivery = alerting.send_route(scope, None, _Route(), SimpleNamespace(title="t", body="b"))

    assert delivery.outcome == alerting.FAILED and called == []
