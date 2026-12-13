"""A throwaway workspace and a way to call the API as one of its members, for route behaviour tests.

`from tests.signed_in import team` makes the fixture available to a test module.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups import Groups
from marvin.db.models.groups.ai_embeddings import AIEmbeddingModel
from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.db.models.groups.ai_providers import AIModelModel, AIProviderModel
from marvin.db.models.groups.mcp_servers import WorkspaceMcpServerModel
from marvin.db.models.platform import Entries, EntryTypes
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole, workspace_role_has_higher_or_equal_privilege
from marvin.db.models.users.users import Users
from marvin.services.group.group_purge import purge_group_dependents


@pytest.fixture
def team(db_session):
    """`team.client(role)` calls the API as a member of the workspace holding that role."""
    gid, uid = uuid.uuid4(), uuid.uuid4()
    tag = gid.hex[:8]
    group = Groups(session=db_session, name=f"team-{tag}", slug=f"team-{tag}")
    group.id = gid
    db_session.add(group)
    db_session.flush()
    db_session.execute(
        Users.__table__.insert().values(
            id=uid,
            group_id=gid,
            username=f"team-{tag}",
            email=f"team-{tag}@example.com",
            full_name="Team Member",
            password="x",
            is_superuser=False,
            platform_role="NONE",
            auth_method="MARVIN",
        )
    )
    db_session.commit()

    def client(role: WorkspaceRole, *, platform_role: PlatformRole = PlatformRole.NONE, admin: bool = False) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=uid,
            group_id=gid,
            active_group_id=gid,
            admin=admin,
            is_superuser=False,
            username=f"team-{tag}",
            full_name="Team Member",
            email=f"team-{tag}@example.com",
            platform_role=platform_role,
            workspace_memberships=[SimpleNamespace(group_id=gid, workspace_role=role)],
            get_workspace_role=lambda group_id: role if str(group_id) == str(gid) else None,
            has_workspace_role=lambda group_id, required: str(group_id) == str(gid) and workspace_role_has_higher_or_equal_privilege(role, required),
        )
        return TestClient(app)

    yield SimpleNamespace(gid=gid, uid=uid, client=client)

    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    purge_group_dependents(db_session, gid)
    for model in (AIEmbeddingModel, AIExecutionModel, AIModelModel, AIProviderModel, WorkspaceMcpServerModel, Entries, EntryTypes, Users):
        db_session.query(model).filter(model.group_id == gid).delete(synchronize_session=False)
    db_session.query(Groups).filter(Groups.id == gid).delete(synchronize_session=False)
    db_session.commit()
