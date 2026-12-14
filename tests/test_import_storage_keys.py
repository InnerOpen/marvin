"""An import bundle cannot point an asset at a file that is not its own, and local storage never leaves its root."""

import io
import uuid
import zipfile

import pytest

from marvin.db.models.platform import Assets
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.services.storage.local_provider import LocalStorageProvider
from tests.test_opaque_storage_keys import _upload, member, other_workspace, platform, workspace  # noqa: F401  (fixtures)
from tests.test_storage_providers import entry_points  # noqa: F401  (fixture)


def _import_without_binary(db_session, workspace, storage_key: str) -> tuple[int, str]:  # noqa: F811
    """Import one asset that a bundle lists but does not carry the file of."""
    slug = f"listed-{uuid.uuid4().hex[:8]}"
    meta = {"slug": slug, "name": "Listed", "originalFilename": "x.txt", "extension": "txt", "fileSize": 1, "mimeType": "text/plain"}
    meta |= {"assetType": "document", "storageProvider": "local", "storageKey": storage_key}
    buf = io.BytesIO()
    zipfile.ZipFile(buf, "w").close()
    with zipfile.ZipFile(buf) as zf:
        loader = WorkspaceSeedLoader(get_repositories(db_session, group_id=workspace.gid))
        loader._seed_user_id = workspace.uid
        loader._overwrite = False
        count = loader._import_assets([meta], zf)
    db_session.commit()
    return count, slug


@pytest.mark.parametrize("key", ["/etc/hostname", "../.secret", "abc/../../.secret", "..\\.secret", "_platform/2026/01/a.png", ""])
def test_import_with_a_key_outside_the_workspace_files_creates_no_asset(db_session, workspace, key):  # noqa: F811
    count, slug = _import_without_binary(db_session, workspace, key)

    assert count == 0
    assert db_session.query(Assets).filter(Assets.group_id == workspace.gid, Assets.slug == slug).first() is None


def test_import_with_another_workspaces_key_creates_no_asset(db_session, workspace, other_workspace):  # noqa: F811
    theirs = _upload(db_session, other_workspace)

    count, _ = _import_without_binary(db_session, workspace, theirs.storage_key)

    assert count == 0


def test_import_with_a_legacy_relative_key_keeps_the_row(db_session, workspace):  # noqa: F811
    count, slug = _import_without_binary(db_session, workspace, f"{workspace.slug}/assets/2025/01/{uuid.uuid4()}-old.txt")

    assert count == 1
    assert db_session.query(Assets).filter(Assets.group_id == workspace.gid, Assets.slug == slug).one()


@pytest.mark.parametrize("key", ["/etc/hostname", "../outside.txt", "a/../../outside.txt", ""])
def test_local_storage_with_a_key_leaving_the_root_reads_and_deletes_nothing(tmp_path, key):
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me")
    provider = LocalStorageProvider(root=tmp_path / "root")

    assert provider.exists(key) is False
    assert provider.delete(key) is False
    with pytest.raises(FileNotFoundError):
        provider.get(key)
    with pytest.raises(FileNotFoundError):
        provider.put(key, io.BytesIO(b"overwrite"), "text/plain")
    assert outside.read_text() == "keep me"


def test_asset_file_route_with_a_stored_key_leaving_the_root_returns_404(db_session, workspace, platform, member):  # noqa: F811
    asset = _upload(db_session, workspace)
    (platform.root.parent / "outside.txt").write_text("not an asset")
    db_session.get(Assets, asset.id).storage_key = "../outside.txt"
    db_session.commit()

    res = member.get(f"/api/platform/assets/{asset.id}/file", follow_redirects=False)

    assert res.status_code == 404
