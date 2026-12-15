"""Fixtures and helpers that several test modules share, first written for ``test_invoke_follows_matrix``."""

from dataclasses import replace

import pytest

from tests import _content_role_gates as gates

workspace = gates.workspace  # fixture: a workspace with a signed-in user


@pytest.fixture
def calls(monkeypatch):
    """Swap tool handlers for recorders: `calls.track(name)`; `calls.ran` lists the tools that ran."""
    from types import SimpleNamespace

    from marvin.services.ai.tools import TOOL_REGISTRY

    ran: list[str] = []

    def track(name: str) -> None:
        spec = TOOL_REGISTRY[name]
        monkeypatch.setitem(TOOL_REGISTRY, name, replace(spec, handler=lambda _ctx, _args, n=name: ran.append(n) or '{"ok": true}'))

    return SimpleNamespace(track=track, ran=ran)


def _invoke(workspace, role, tool: str, args: dict | None = None) -> dict:
    res = gates._sign_in(workspace, role).post(f"/api/ai/tools/{tool}/invoke", json={"args": args or {}, "source": "mcp"})
    assert res.status_code == 200, res.text
    return res.json()
