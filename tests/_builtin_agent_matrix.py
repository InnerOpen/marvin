"""Fixtures and helpers that several test modules share, first written for ``test_builtin_agent_matrix``."""

import pytest

from marvin.db.models.users.roles import WorkspaceRole
from tests import _content_role_gates as gates

A, E, AD = WorkspaceRole.AUTHOR, WorkspaceRole.EDITOR, WorkspaceRole.ADMIN


workspace = gates.workspace  # fixture: a workspace with a signed-in user


@pytest.fixture(autouse=True)
def _drop_ai_settings(request, db_session):
    """Remove the AI settings row a test's overrides create (SQLite doesn't cascade it with the workspace)."""
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel

    w = request.getfixturevalue("workspace") if "workspace" in request.fixturenames else None
    yield
    if w is not None:
        db_session.rollback()
        db_session.query(WorkspaceAISettingsModel).filter_by(group_id=w.gid).delete()
        db_session.commit()


def _patch(workspace, slug: str, body: dict, role=AD):
    return gates._sign_in(workspace, role).patch(f"/api/ai/agents/{slug}", json=body)


def _set(workspace, slug: str, policy: dict | None) -> dict:
    res = _patch(workspace, slug, {"toolPolicy": policy})
    assert res.status_code == 200, res.text
    return res.json()
