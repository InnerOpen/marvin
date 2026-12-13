"""The four Admin → Maintenance routes over HTTP (test_admin_maintenance_db covers the report behind one of them)."""

import pytest

from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from tests.signed_in import team  # noqa: F401 — fixture

# path → a field of the answer and whether it is a size in words ("1.2 MB")
ROUTES = {
    "/api/admin/maintenance": "dataDirSize",
    "/api/admin/maintenance/storage": "backupsDirSize",
    "/api/admin/maintenance/stats": "database_size",
    "/api/admin/maintenance/database": "tables",
}


@pytest.mark.parametrize("path", ROUTES)
def test_a_super_admin_gets_the_report(team, path):  # noqa: F811
    res = team.client(WorkspaceRole.OWNER, platform_role=PlatformRole.SUPER_ADMIN).get(path)

    assert res.status_code == 200, res.text
    assert res.json()[ROUTES[path]]


def test_stats_count_rows_and_hide_the_database_password(team):  # noqa: F811
    stats = team.client(WorkspaceRole.OWNER, platform_role=PlatformRole.SUPER_ADMIN).get("/api/admin/maintenance/stats").json()

    assert stats["users_count"] >= 1 and stats["groups_count"] >= 1
    assert "database_path" in stats and ":default@" not in stats["database_path"] and ":marvin@" not in stats["database_path"]


@pytest.mark.parametrize("path", ROUTES)
def test_a_workspace_owner_with_the_legacy_admin_flag_is_refused(team, path):  # noqa: F811
    res = team.client(WorkspaceRole.OWNER, admin=True).get(path)

    assert res.status_code == 403, res.text
