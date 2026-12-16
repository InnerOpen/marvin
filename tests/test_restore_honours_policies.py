"""A restore applies the same save-time policies the API does, item by item: a refusal is a recorded failure (`errors` and
`failed`), never a silent success, and never stops the rest of the restore (audit S10-03). Over HTTP, through
/api/platform/workspace/import."""

import io
import json
import uuid
import zipfile

import pytest

from marvin.core.config import get_app_settings
from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
from marvin.db.models.platform import Assets, Tags
from marvin.db.models.users.roles import WorkspaceRole
from tests.signed_in import team  # noqa: F401 — fixture

URL = "/api/platform/workspace/import"


def _bundle(files: dict[str, bytes] | None = None, **sections) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("workspace-export.json", json.dumps(sections))
        for name, data in (files or {}).items():
            zf.writestr(f"files/{name}", data)
    return buf.getvalue()


@pytest.fixture
def owner(db_session, team):  # noqa: F811
    yield team.client(WorkspaceRole.OWNER)
    db_session.rollback()
    db_session.query(WorkspaceAISettingsModel).filter_by(group_id=team.gid).delete(synchronize_session=False)
    db_session.query(Assets).filter(Assets.group_id == team.gid).delete(synchronize_session=False)
    db_session.query(Tags).filter(Tags.group_id == team.gid).delete(synchronize_session=False)
    db_session.commit()


def _import(owner, bundle: bytes):
    res = owner.post(URL, files={"file": ("backup.zip", bundle, "application/zip")})
    assert res.status_code == 200, res.text
    return res.json()


def _settings(db_session, team):  # noqa: F811
    db_session.expire_all()
    return db_session.query(WorkspaceAISettingsModel).filter_by(group_id=team.gid).first()


def _failed(body) -> dict[str, str | None]:
    return {f["item"]: f["problem"] for f in body["failed"]}


def _asset(slug: str, name: str, mime: str, size: int) -> dict:
    return {
        "slug": slug,
        "name": slug,
        "originalFilename": name,
        "storageKey": f"k/{name}",
        "extension": name.rsplit(".", 1)[1],
        "mimeType": mime,
        "fileSize": size,
        "assetType": "other",
    }


# ---- AI settings ----


def test_workspace_credentials_are_refused_when_the_platform_bars_them(owner, db_session, team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_app_settings(), "AI_ALLOW_WORKSPACE_CREDENTIALS", False)
    ai = {"credentialMode": "workspace", "secretRef": "MY_KEY", "enabled": True, "model": "some-model"}
    body = _import(owner, _bundle(ai_settings=ai))
    row = _settings(db_session, team)
    assert row.credential_mode == "platform" and row.secret_ref is None
    assert row.model == "some-model"  # the rest of the settings still land
    assert body["imported"]["ai_settings"] == 1
    assert body["imported"]["errors"] == 1
    assert list(_failed(body)) == ["credentialMode"] and {f["kind"] for f in body["failed"]} == {"ai_settings"}


def test_workspace_credentials_are_kept_when_the_platform_allows_them(owner, db_session, team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_app_settings(), "AI_ALLOW_WORKSPACE_CREDENTIALS", True)
    body = _import(owner, _bundle(ai_settings={"credentialMode": "workspace", "secretRef": "MY_KEY", "approvalMode": "allow-draft-update"}))
    row = _settings(db_session, team)
    assert (row.credential_mode, row.secret_ref, row.approval_mode) == ("workspace", "MY_KEY", "allow-draft-update")
    assert body["imported"]["errors"] == 0 and body["failed"] == []


def test_an_unknown_approval_mode_is_refused(owner, db_session, team):  # noqa: F811
    body = _import(owner, _bundle(ai_settings={"approvalMode": "do-anything", "model": "m"}))
    row = _settings(db_session, team)
    assert row.approval_mode == "suggest-only" and row.model == "m"
    assert list(_failed(body)) == ["approvalMode"]
    assert body["imported"]["errors"] == 1


def test_a_provider_not_installed_here_is_kept(owner, db_session, team):  # noqa: F811
    """A backup restored before its provider plugin is installed keeps the provider, as a save keeps a stored one that has gone."""
    body = _import(owner, _bundle(ai_settings={"provider": "not-installed-yet", "model": "m"}))
    assert _settings(db_session, team).provider == "not-installed-yet"
    assert body["imported"]["errors"] == 0 and body["failed"] == []


# ---- assets ----


def test_an_asset_over_the_upload_limit_is_refused_and_the_rest_restore(owner, db_session, team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_app_settings(), "ASSET_MAX_FILE_SIZE", 32)
    big, small = f"big-{uuid.uuid4().hex[:6]}", f"small-{uuid.uuid4().hex[:6]}"
    bundle = _bundle(
        files={"k/big.txt": b"x" * 64, "k/small.txt": b"tiny"},
        assets=[_asset(big, "big.txt", "text/plain", 64), _asset(small, "small.txt", "text/plain", 4)],
        tags=[{"slug": f"ok-{uuid.uuid4().hex[:6]}", "name": "Ok"}],
    )
    body = _import(owner, bundle)
    db_session.expire_all()
    slugs = {a.slug for a in db_session.query(Assets).filter(Assets.group_id == team.gid)}
    assert slugs == {small}
    assert body["imported"]["assets"] == 1 and body["imported"]["tags"] == 1
    assert body["imported"]["errors"] == 1
    assert list(_failed(body)) == [big] and {f["kind"] for f in body["failed"]} == {"assets"}


def test_an_asset_of_a_type_the_platform_leaves_out_is_refused(owner, db_session, team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_app_settings(), "ASSET_ALLOWED_MIME_TYPES", ["image/*"])
    slug = f"page-{uuid.uuid4().hex[:6]}"
    body = _import(owner, _bundle(files={"k/p.html": b"<script>1</script>"}, assets=[_asset(slug, "p.html", "text/html", 18)]))
    db_session.expire_all()
    assert db_session.query(Assets).filter(Assets.group_id == team.gid).count() == 0
    assert body["imported"]["assets"] == 0 and body["imported"]["errors"] == 1
    assert list(_failed(body)) == [slug]


def test_an_ordinary_asset_still_restores(owner, db_session, team):  # noqa: F811
    slug = f"note-{uuid.uuid4().hex[:6]}"
    body = _import(owner, _bundle(files={"k/n.txt": b"hello"}, assets=[_asset(slug, "n.txt", "text/plain", 5)]))
    db_session.expire_all()
    assert [a.slug for a in db_session.query(Assets).filter(Assets.group_id == team.gid)] == [slug]
    assert body["imported"]["errors"] == 0 and body["failed"] == []
