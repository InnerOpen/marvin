"""Fixtures and helpers that several test modules share, first written for ``test_workflow_library_api``."""

import uuid
from types import SimpleNamespace

from pytest import fixture

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole

LIBRARY = "/api/automations/library"


def _configure(recipe_id: str) -> str:
    return f"{LIBRARY}/{recipe_id}/configure"


@fixture
def ws(db_session):
    """A workspace with a campaign entry type (two UTM fields), a newsletter type and a Featured collection; no
    integrations and AI off until a test adds them. The caller is signed in as a workspace ADMIN."""
    from marvin.db.models.groups import Groups
    from marvin.db.models.platform import EntryTypes
    from marvin.db.models.platform.collections import Collections

    gid = uuid.uuid4()
    slug = f"library-api-{gid.hex[:8]}"
    group = Groups(session=db_session, name=slug, slug=slug)
    group.id = gid
    db_session.add(group)
    db_session.flush()
    for type_slug, fields in (("campaign", ["utm_source", "utm_medium"]), ("newsletter-issue", ["body", "preview"])):
        schema = {"fields": [{"key": key, "label": key, "type": "text"} for key in fields]}
        db_session.add(EntryTypes(session=db_session, group_id=gid, name=type_slug.title(), slug=type_slug, schema_json=schema))
    db_session.add(Collections(session=db_session, group_id=gid, name="Featured", slug="featured"))
    db_session.commit()
    _sign_in(gid, WorkspaceRole.ADMIN)
    yield SimpleNamespace(gid=gid, session=db_session)

    from marvin.db.models.groups.automations import WorkspaceAutomationModel
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.services.group.group_purge import purge_group_dependents

    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    db_session.query(WorkspaceAutomationModel).filter(WorkspaceAutomationModel.group_id == gid).delete()
    db_session.query(IntegrationModel).filter(IntegrationModel.group_id == gid).delete()
    purge_group_dependents(db_session, gid)
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def _sign_in(gid, role: WorkspaceRole | None) -> None:
    members = [SimpleNamespace(group_id=gid, workspace_role=role)] if role else []
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid.uuid4(),
        group_id=gid,
        active_group_id=gid,
        admin=False,
        is_superuser=False,
        platform_role=PlatformRole.NONE,
        workspace_memberships=members,
        get_workspace_role=lambda group_id: role if str(group_id) == str(gid) else None,
    )
