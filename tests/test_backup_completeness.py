"""A backup bundle records what it could not take (S10-02), and the workspace-delete check does not trust one that skipped.

* the exporter lists skipped asset binaries, unreadable secrets and entries it dropped (`incomplete`), in `meta/backup-status.json`
  inside the bundle and on the exporter;
* the scheduled bundle task reports a bundle with skips as failed (without pruning the complete bundles before it);
* deleting a workspace on the strength of a recent bundle that skipped something is refused (`backup_incomplete`) unless
  the admin explicitly deletes without a backup.
"""

import json
import os
import time
import uuid
import zipfile
from types import SimpleNamespace

import pytest

from marvin.repos.seed import bundle_status
from tests import _opaque_storage_keys
from tests._opaque_storage_keys import _upload
from tests._storage_providers import _EP, entry_points  # noqa: F401
from tests.test_workspace_deletion import backup_dir, world  # noqa: F401

platform = _opaque_storage_keys.platform
workspace = _opaque_storage_keys.workspace


def _exporter(db_session, workspace):
    from marvin.repos.all_repositories import get_repositories
    from marvin.repos.seed.workspace_exporter import WorkspaceExporter

    return WorkspaceExporter(get_repositories(db_session, group_id=workspace.gid))


def _status(zip_path) -> dict | None:
    with zipfile.ZipFile(zip_path) as zf:
        return json.loads(zf.read("meta/backup-status.json")) if "meta/backup-status.json" in zf.namelist() else None


def test_a_complete_bundle_says_so(db_session, workspace, tmp_path):
    _upload(db_session, workspace, "ok.txt", b"fine")
    exporter = _exporter(db_session, workspace)
    path = exporter.export_workspace_bundle(temp_dir=tmp_path)
    assert exporter.incomplete == []
    assert _status(path) == {"complete": True, "incomplete": []}
    assert bundle_status.incomplete_items(path) == []


def test_an_asset_binary_that_cannot_be_read_is_recorded(db_session, workspace, tmp_path):
    from marvin.services.storage.provider_factory import provider_for

    ok = _upload(db_session, workspace, "ok.txt", b"fine")
    lost = _upload(db_session, workspace, "lost.txt", b"gone")
    provider_for(lost).delete(lost.storage_key)  # the file is missing from storage
    exporter = _exporter(db_session, workspace)
    path = exporter.export_workspace_bundle(temp_dir=tmp_path)

    with zipfile.ZipFile(path) as zf:
        assert f"files/{ok.storage_key}" in zf.namelist() and f"files/{lost.storage_key}" not in zf.namelist()
    items = bundle_status.incomplete_items(path)
    assert [(i["kind"], i["ref"]) for i in items] == [("asset", lost.slug)]
    assert exporter.incomplete == items
    assert _status(path)["complete"] is False


def test_an_asset_read_error_is_recorded_too(db_session, workspace, tmp_path, monkeypatch):
    from marvin.services.storage import provider_factory

    asset = _upload(db_session, workspace, "x.txt", b"x")

    class Down:
        def get_public_url(self, key):  # AssetRead builds the public URL of each row it reads
            return f"/assets/{key}"

        def get(self, key):
            raise PermissionError("storage provider unavailable")

    monkeypatch.setattr(provider_factory, "provider_for", lambda location=None: Down())
    items = bundle_status.incomplete_items(_exporter(db_session, workspace).export_workspace_bundle(temp_dir=tmp_path))
    assert [(i["kind"], i["ref"]) for i in items] == [("asset", asset.slug)]
    assert "unavailable" in items[0]["reason"]


def test_a_secret_that_cannot_be_read_is_recorded(db_session, workspace, tmp_path, monkeypatch):
    from marvin.db.models.groups.secrets import WorkspaceSecret

    db_session.add(WorkspaceSecret(session=db_session, group_id=workspace.gid, name="Key", slug="api-key", description="", encrypted_value="x"))
    db_session.commit()

    class Broken:
        def get(self, slug, group_id):
            raise ConnectionError("vault down")

    monkeypatch.setattr("marvin.services.secrets.get_secret_backend", lambda: Broken())
    exporter = _exporter(db_session, workspace)
    secrets = exporter.export_workspace()["secrets"]
    assert secrets == [{"name": "Key", "slug": "api-key", "description": ""}]  # metadata only
    assert [(i["kind"], i["ref"]) for i in exporter.incomplete] == [("secret", "api-key")]


def _scheduled_task(db_session, tmp_path, monkeypatch, export):
    from contextlib import contextmanager

    from marvin.repos.seed import workspace_exporter
    from marvin.services.scheduled_tasks.handlers import backups

    monkeypatch.setattr("marvin.core.config.get_app_dirs", lambda: SimpleNamespace(BACKUP_DIR=tmp_path))

    @contextmanager
    def this_session():
        yield db_session

    monkeypatch.setattr("marvin.db.db_setup.session_context", this_session)
    monkeypatch.setattr(workspace_exporter.WorkspaceExporter, "export_workspace_bundle", export)
    return backups.CreateWorkspaceBundlesHandler()


def test_the_scheduled_task_fails_the_run_for_a_bundle_with_skips_and_keeps_the_older_bundles(db_session, workspace, tmp_path, monkeypatch):
    def fake_bundle(self, include_system_types=False, temp_dir=None, label=None):
        slug = self.repos.groups.get_one(self.repos.group_id).slug
        path = temp_dir / f"{slug}-backup-2026-01-01-{label}-{uuid.uuid4().hex[:16]}.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("x.json", "{}")
            zf.writestr("meta/backup-status.json", json.dumps({"complete": False, "incomplete": [{"kind": "asset", "ref": "a", "reason": "x"}]}))
        return path

    handler = _scheduled_task(db_session, tmp_path, monkeypatch, fake_bundle)
    earlier = tmp_path / f"{workspace.slug}-backup-2026-01-01-scheduled-{'0' * 16}.zip"
    earlier.write_bytes(b"PK")
    os.utime(earlier, (time.time() - 3600, time.time() - 3600))
    with pytest.raises(RuntimeError, match=rf"failed: .*{workspace.slug} \(incomplete: 1 skipped\)"):
        handler.execute(SimpleNamespace(group_id=None, task_config={"keep": 1}), None)
    assert earlier.exists()  # the older bundle is not pruned in favour of one with gaps


def _incomplete_bundle(dirs, slug, age_hours=0.0):
    path = dirs.bundle(slug, age_hours)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("x.json", "{}")
        zf.writestr("meta/backup-status.json", json.dumps({"complete": False, "incomplete": [{"kind": "asset", "ref": "a", "reason": "gone"}]}))
    return path


def test_delete_refuses_a_recent_bundle_that_skipped_something(world, db_session, backup_dir):  # noqa: F811
    from tests.test_workspace_deletion import _delete, _exists

    _incomplete_bundle(backup_dir, world.slug, age_hours=1)
    res = _delete(world)
    assert res.status_code == 409, res.text
    detail = res.json()["detail"]
    assert detail["code"] == "backup_incomplete" and detail["incomplete"][0]["ref"] == "a"
    assert _exists(db_session, world.gid)

    preview = world.client.get(f"/api/admin/groups/{world.gid}/delete-preview").json()
    assert preview["backupIsRecent"] is False and preview["lastBackupAt"]  # a bundle exists, but it is not one to rely on

    assert _delete(world, skip_backup="true").status_code == 200  # the explicit override still works


def test_a_complete_recent_bundle_beside_an_incomplete_one_is_enough(world, db_session, backup_dir):  # noqa: F811
    from tests.test_workspace_deletion import _delete

    backup_dir.bundle(world.slug, age_hours=3)  # no status member: an older or hand-made bundle, taken as complete
    _incomplete_bundle(backup_dir, world.slug, age_hours=0)
    assert _delete(world).status_code == 200
