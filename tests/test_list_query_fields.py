"""A caller filters and orders a list only by the listed rows' own fields that the response shows."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups.invite_tokens import GroupInviteToken
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.repos.all_repositories import get_repositories
from tests.signed_in import team  # noqa: F401 — fixture

INVITATIONS = "/api/groups/invitations"
WEBHOOKS = "/api/groups/webhooks"
USERS = "/api/admin/users"
GROUPS = "/api/admin/groups"


@pytest.fixture
def clients(db_session, team):  # noqa: F811
    """A workspace ADMIN, and a platform super admin for the admin lists."""
    db_session.add(GroupInviteToken(session=db_session, group_id=team.gid, token=f"t-{uuid.uuid4().hex}", uses_left=1, workspace_role="EDITOR"))
    db_session.commit()

    def client(path: str) -> TestClient:
        if path in (USERS, GROUPS):
            app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
                id=team.uid, group_id=team.gid, platform_role=PlatformRole.SUPER_ADMIN, workspace_memberships=[]
            )
            return TestClient(app)
        return team.client(WorkspaceRole.ADMIN)

    yield client
    db_session.rollback()
    db_session.query(GroupInviteToken).filter(GroupInviteToken.group_id == team.gid).delete()
    db_session.commit()


@pytest.mark.parametrize(
    ("path", "name"),
    [
        (INVITATIONS, "group.name"),  # through a relationship
        (INVITATIONS, "group.users.id"),
        (INVITATIONS, "group"),  # a relationship itself
        (INVITATIONS, "token"),  # shown only for the roles the caller may see
        (INVITATIONS, "group_id"),  # a column the response leaves out
        (INVITATIONS, "no_such_field"),
        (WEBHOOKS, "group.name"),
        (WEBHOOKS, "event_subscriptions.event_type"),
        (USERS, "password"),
        (USERS, "group.name"),
        (USERS, "group_slug"),  # not a column
        (GROUPS, "users.id"),
        (GROUPS, "backup_key_encrypted"),
    ],
)
def test_other_names_are_refused(clients, path, name):
    client = clients(path)

    for params in ({"queryFilter": f"{name} = x"}, {"queryFilter": f"id IS NOT NULL OR {name} = x"}, {"orderBy": f"{name}:asc"}):
        res = client.get(path, params=params)
        assert res.status_code == 400, (params, res.text)


@pytest.mark.parametrize(
    ("path", "params"),
    [
        (INVITATIONS, {"queryFilter": "usesLeft = 1", "orderBy": "workspace_role:asc,id"}),
        (WEBHOOKS, {"queryFilter": "enabled = true", "orderBy": "name"}),
        (USERS, {"queryFilter": 'username LIKE "a"', "orderBy": "full_name:desc"}),
        (GROUPS, {"queryFilter": "name != x", "orderBy": "slug"}),
        (GROUPS, {"orderBy": "random", "paginationSeed": "s"}),
    ],
)
def test_the_lists_own_fields_work(clients, path, params):
    res = clients(path).get(path, params=params)

    assert res.status_code == 200, res.text


@pytest.mark.parametrize("unreadable", ['name = "open', "name = a AND", "name", "(id = x"])
def test_a_filter_that_cannot_be_read_returns_no_rows(clients, unreadable):
    res = clients(WEBHOOKS).get(WEBHOOKS, params={"queryFilter": unreadable})

    assert res.status_code == 400, res.text


def test_a_quoted_value_filters(clients):
    client = clients(WEBHOOKS)

    assert client.get(INVITATIONS, params={"queryFilter": 'usesLeft = "1"'}).json()["total"] == 1
    assert client.get(INVITATIONS, params={"queryFilter": 'usesLeft = "7"'}).json()["total"] == 0


def test_marvins_own_ordering_is_not_limited_to_response_fields(db_session):
    get_repositories(db_session, group_id=None).groups.get_all(order_by="created_at", limit=1)
