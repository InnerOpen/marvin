"""Fixtures and helpers that several test modules share, first written for ``test_playbook_roles``."""

from marvin.db.models.users.roles import WorkspaceRole
from tests import _content_role_gates as gates

workspace = gates.workspace  # fixture: a workspace with a signed-in user
ED, AD = WorkspaceRole.EDITOR, WorkspaceRole.ADMIN


# ── Agents: tools ────────────────────────────────────────────────────────────


def _invoke(workspace, name, args, role=AD) -> dict:
    res = gates._sign_in(workspace, role).post(f"/api/ai/tools/{name}/invoke", json={"args": args})
    assert res.status_code == 200, res.text
    return res.json()
