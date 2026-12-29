"""/api/platform/workspace: export, backup and import over HTTP (the role gates alone are in test_workspace_settings_admin_gate)."""

import io
import json
import uuid
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from marvin.app import app
from marvin.core.config import get_app_dirs
from marvin.db.models.groups import Groups
from marvin.db.models.platform import Tags
from marvin.db.models.users.roles import WorkspaceRole
from tests.signed_in import team  # noqa: F401 — fixture

BASE = "/api/platform/workspace"


@pytest.fixture
def tagged(db_session, team):  # noqa: F811
    """The workspace with one tag; the backup zips this workspace made during the test are removed afterwards.

    Only its own (`<workspace slug>-backup-*.zip`): the backup folder is shared by every test process, and a diff against a listing taken at
    the start also removed the zips other tests were making and downloading at the same time (their download then answered 404 and an import of
    it said "not a workspace bundle").
    """
    backup_dir = get_app_dirs().BACKUP_DIR
    backup_dir.mkdir(parents=True, exist_ok=True)
    workspace_slug = db_session.get(Groups, team.gid).slug
    slug = f"kept-{uuid.uuid4().hex[:6]}"
    db_session.add(Tags(session=db_session, group_id=team.gid, name="Kept", slug=slug))
    db_session.commit()
    yield SimpleNamespace(slug=slug)
    for p in backup_dir.glob(f"{workspace_slug}-backup-*.zip"):
        p.unlink(missing_ok=True)
    db_session.rollback()
    db_session.query(Tags).filter(Tags.group_id == team.gid).delete(synchronize_session=False)
    db_session.commit()


def _tag_slugs(db_session, team) -> set[str]:  # noqa: F811
    db_session.expire_all()
    return {t.slug for t in db_session.query(Tags).filter(Tags.group_id == team.gid)}


def test_an_owner_exports_the_workspace_as_json(team, tagged):  # noqa: F811
    res = team.client(WorkspaceRole.OWNER).get(f"{BASE}/export")
    assert res.status_code == 200, res.text
    assert "attachment" in res.headers["content-disposition"]
    assert tagged.slug in {t["slug"] for t in res.json()["tags"]}


def test_a_backup_is_a_zip_that_can_be_listed_and_downloaded(team, tagged):  # noqa: F811
    owner = team.client(WorkspaceRole.OWNER)
    made = owner.post(f"{BASE}/backups")
    assert made.status_code == 200, made.text
    meta = made.json()
    assert meta["size"] > 0 and meta["download_url"] == f"{BASE}/backups/{meta['filename']}"

    downloaded = owner.get(meta["download_url"])
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as zf:
        bundle = next(n for n in zf.namelist() if n.endswith(".json") and "/" not in n)
        assert tagged.slug in {t["slug"] for t in json.loads(zf.read(bundle))["tags"]}


@pytest.mark.parametrize("role", [WorkspaceRole.VIEWER, WorkspaceRole.EDITOR])
def test_a_member_below_admin_gets_no_export_and_no_backup(team, tagged, role):  # noqa: F811
    client = team.client(role)
    assert client.get(f"{BASE}/export").status_code == 403
    assert client.post(f"{BASE}/backups").status_code == 403


def test_importing_a_backup_restores_what_was_removed(db_session, team, tagged):  # noqa: F811
    owner = team.client(WorkspaceRole.OWNER)
    meta = owner.post(f"{BASE}/backups").json()
    downloaded = owner.get(meta["download_url"])
    assert downloaded.status_code == 200, downloaded.text
    bundle = downloaded.content

    db_session.query(Tags).filter(Tags.group_id == team.gid).delete(synchronize_session=False)
    db_session.commit()
    assert _tag_slugs(db_session, team) == set()

    res = owner.post(f"{BASE}/import", files={"file": ("backup.zip", bundle, "application/zip")})
    assert res.status_code == 200, res.text
    assert res.json()["imported"]["tags"] == 1
    assert _tag_slugs(db_session, team) == {tagged.slug}


def test_an_editor_cannot_import_and_nothing_is_written(db_session, team, tagged):  # noqa: F811
    owner = team.client(WorkspaceRole.OWNER)
    downloaded = owner.get(owner.post(f"{BASE}/backups").json()["download_url"])
    assert downloaded.status_code == 200, downloaded.text
    bundle = downloaded.content
    db_session.query(Tags).filter(Tags.group_id == team.gid).delete(synchronize_session=False)
    db_session.commit()

    res = team.client(WorkspaceRole.EDITOR).post(f"{BASE}/import", files={"file": ("backup.zip", bundle, "application/zip")})
    assert res.status_code == 403
    assert _tag_slugs(db_session, team) == set()


def test_a_file_that_is_not_a_bundle_is_refused_and_changes_nothing(db_session, team, tagged):  # noqa: F811
    team.client(WorkspaceRole.OWNER)  # signs the owner in for the quiet client below
    client = TestClient(app, raise_server_exceptions=False)
    res = client.post(f"{BASE}/import", files={"file": ("backup.zip", b"this is not a zip", "application/zip")})
    assert 400 <= res.status_code < 500, res.status_code
    assert _tag_slugs(db_session, team) == {tagged.slug}
