"""Fixtures and helpers that several test modules share, first written for ``test_tool_gateway``."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests import _content_role_gates as gates

workspace = gates.workspace  # fixture: a workspace with a signed-in user


def _user(ws, role):
    admin = role == "admin"
    member = None if admin else role
    return SimpleNamespace(
        id=ws.uid,
        group_id=ws.gid,
        active_group_id=ws.gid,
        admin=admin,
        is_superuser=admin,
        full_name="GATE",
        email=f"{ws.slug}@t.test",
        platform_role=gates.PlatformRole.NONE,
        workspace_memberships=[SimpleNamespace(group_id=ws.gid, workspace_role=member)] if member else [],
        get_workspace_role=lambda group_id: member if str(group_id) == str(ws.gid) else None,
    )


def _echo(ctx, args):
    return json.dumps({"ran": True, "args": args, "provider": ctx.provider is not None, "gid": str(ctx.group_id)})


@pytest.fixture
def echo_tools(monkeypatch):
    """Every registry handler swapped for an echo, so a call shows only what the gates decided."""
    from marvin.services.ai.tools import TOOL_REGISTRY

    for name, spec in list(TOOL_REGISTRY.items()):
        monkeypatch.setitem(TOOL_REGISTRY, name, replace(spec, handler=_echo))
    return sorted(TOOL_REGISTRY)
