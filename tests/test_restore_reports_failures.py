"""A restore says what it could not restore: every row, secret and setting that failed is counted in `errors` and named in `failed`,
instead of the import reading as a clean success (audit S10-01). Over HTTP, through /api/platform/workspace/import."""

import io
import json
import uuid
import zipfile

import pytest

from marvin.db.models.groups.secrets import WorkspaceSecret
from marvin.db.models.platform import Tags
from marvin.db.models.users.roles import WorkspaceRole
from marvin.repos.seed.bundle_keys import encrypt_secret_value, generate_backup_key
from tests.signed_in import team  # noqa: F401 — fixture

URL = "/api/platform/workspace/import"


def _bundle(**sections) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("workspace-export.json", json.dumps(sections))
    return buf.getvalue()


@pytest.fixture
def owner(db_session, team):  # noqa: F811
    yield team.client(WorkspaceRole.OWNER)
    db_session.rollback()
    db_session.query(WorkspaceSecret).filter(WorkspaceSecret.group_id == team.gid).delete(synchronize_session=False)
    db_session.query(Tags).filter(Tags.group_id == team.gid).delete(synchronize_session=False)
    db_session.commit()


def _import(owner, bundle: bytes, **form):
    res = owner.post(URL, files={"file": ("backup.zip", bundle, "application/zip")}, data=form)
    assert res.status_code == 200, res.text
    return res.json()


def test_a_clean_restore_reports_no_failures(owner):
    body = _import(owner, _bundle(tags=[{"slug": f"ok-{uuid.uuid4().hex[:6]}", "name": "Ok"}]))
    assert body["imported"]["errors"] == 0
    assert body["failed"] == []


def test_a_row_that_fails_is_counted_and_named(owner):
    bundle = _bundle(
        tags=[{"slug": f"ok-{uuid.uuid4().hex[:6]}", "name": "Ok"}],
        agents=[{"slug": "broken-agent", "name": "Broken", "minRole": "not-a-number"}],
    )
    body = _import(owner, bundle)
    assert body["imported"]["tags"] == 1  # the good rows still land
    assert body["imported"]["agents"] == 0
    assert body["imported"]["errors"] == 1
    assert [(f["kind"], f["item"]) for f in body["failed"]] == [("workspace_agents", "broken-agent")]
    assert body["failed"][0]["problem"]


def test_a_secret_the_backend_refuses_is_a_failure_not_an_import(owner, monkeypatch):
    key = generate_backup_key()

    class ReadOnly:
        def set(self, *args, **kwargs):
            raise RuntimeError("the env backend is read-only")

    monkeypatch.setattr("marvin.services.secrets.get_secret_backend", lambda: ReadOnly())
    bundle = _bundle(secrets=[{"slug": "API_KEY", "name": "API key", "encryptedBackupValue": encrypt_secret_value("hunter2", key)}])
    body = _import(owner, bundle, backup_key=key)
    assert body["imported"]["secrets"] == 0
    assert body["imported"]["errors"] == 1
    assert [(f["kind"], f["item"]) for f in body["failed"]] == [("secrets", "API_KEY")]
    assert "hunter2" not in json.dumps(body)


def test_a_secret_without_a_value_is_still_an_ordinary_shell(owner):
    body = _import(owner, _bundle(secrets=[{"slug": "API_KEY", "name": "API key"}]))
    assert body["imported"]["secrets"] == 1
    assert body["imported"]["errors"] == 0 and body["failed"] == []
