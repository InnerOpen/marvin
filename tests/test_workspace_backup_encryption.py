"""A workspace encrypting its own backup bundles (services/group/backup_encryption, /api/platform/workspace/backup-encryption): who may set
the keys, what is accepted, that bundles made afterwards open only with those keys (and the platform's recovery key when included), that
a failure keeps nothing, and that an encrypted bundle imports once it is decrypted.
"""

import io
import json
import zipfile

import pyrage
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pyrage import ssh, x25519

from marvin.core.config import get_app_dirs
from marvin.db.models.groups import Groups
from marvin.db.models.platform import Tags
from marvin.db.models.users.roles import PlatformRole, WorkspaceRole
from marvin.services.group import backup_encryption
from tests.signed_in import team  # noqa: F401 — fixture

BASE = "/api/platform/workspace"
KEYS = f"{BASE}/backup-encryption"


class AgeKey:
    def __init__(self):
        self.identity = x25519.Identity.generate()
        self.public = str(self.identity.to_public())


class SshKey:
    def __init__(self):
        private = Ed25519PrivateKey.generate()
        self.public = private.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
        self.identity = ssh.Identity.from_buffer(pem)


@pytest.fixture
def ws(db_session, team):  # noqa: F811
    """The workspace; the bundles it made during the test are removed afterwards (only its own: the folder is shared)."""
    backup_dir = get_app_dirs().BACKUP_DIR
    backup_dir.mkdir(parents=True, exist_ok=True)
    slug = db_session.get(Groups, team.gid).slug
    db_session.add(Tags(session=db_session, group_id=team.gid, name="Kept", slug="kept-tag"))
    db_session.commit()
    yield team
    for path in [*backup_dir.glob(f"{slug}-backup-*.zip"), *backup_dir.glob(f"{slug}-backup-*.zip.age")]:
        path.unlink(missing_ok=True)


def _owner(ws):
    return ws.client(WorkspaceRole.OWNER)


def _put(client, *recipients, include_platform_key=True):
    return client.put(KEYS, json={"recipients": [{"key": k, "label": label} for k, label in recipients], "includePlatformKey": include_platform_key})


def _backup(client):
    made = client.post(f"{BASE}/backups")
    assert made.status_code == 200, made.text
    meta = made.json()
    downloaded = client.get(meta["download_url"])
    assert downloaded.status_code == 200, downloaded.text
    return meta, downloaded


def _zip_names(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.namelist()


# ── who may set it, and what is accepted ───────────────────────────────────


def test_a_workspace_starts_with_no_keys(ws):
    body = _owner(ws).get(KEYS).json()
    assert body["recipients"] == [] and body["encrypted"] is False and body["includePlatformKey"] is True


@pytest.mark.parametrize("role", [WorkspaceRole.VIEWER, WorkspaceRole.EDITOR, WorkspaceRole.ADMIN])
def test_only_an_owner_changes_the_keys(ws, role):
    assert _put(ws.client(role), (AgeKey().public, "x")).status_code == 403


def test_an_admin_can_see_the_keys_but_a_viewer_cannot(ws):
    assert ws.client(WorkspaceRole.ADMIN).get(KEYS).status_code == 200
    assert ws.client(WorkspaceRole.VIEWER).get(KEYS).status_code == 403


def test_a_platform_super_admin_may_set_them(ws):
    assert _put(ws.client(WorkspaceRole.VIEWER, platform_role=PlatformRole.SUPER_ADMIN), (AgeKey().public, "")).status_code == 200


def test_age_and_ssh_keys_are_accepted_with_labels_and_fingerprints(ws):
    age_key, ssh_key = AgeKey(), SshKey()
    res = _put(_owner(ws), (age_key.public, "Jared laptop"), (ssh_key.public, "  Office   key "))
    assert res.status_code == 200, res.text
    body = res.json()
    assert [(r["kind"], r["label"]) for r in body["recipients"]] == [("age", "Jared laptop"), ("ssh", "Office key")]
    assert body["recipients"][0]["fingerprint"].startswith(age_key.public[:9]) and body["recipients"][1]["fingerprint"].startswith("SHA256:")
    assert body["encrypted"] is True
    assert _owner(ws).get(KEYS).json() == body  # stored


def test_the_same_key_twice_is_one(ws):
    key = AgeKey().public
    assert len(_put(_owner(ws), (key, "a"), (key, "b")).json()["recipients"]) == 1


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ("age1notakey", "not a valid age public key"),
        ("hello world", "not a public key age can use"),
        ("ssh-ed25519 AAAAnotvalid", "not a valid SSH public key"),
    ],
)
def test_a_key_that_does_not_parse_is_refused_and_nothing_changes(ws, bad, message):
    good = AgeKey().public
    _put(_owner(ws), (good, "kept"))
    res = _put(_owner(ws), (bad, ""))
    assert res.status_code == 422 and message in res.json()["detail"]
    assert [r["key"] for r in _owner(ws).get(KEYS).json()["recipients"]] == [good]


def test_a_private_key_pasted_by_mistake_is_refused_without_echoing_it(ws):
    secret = str(x25519.Identity.generate())
    res = _put(_owner(ws), (secret, ""))
    assert res.status_code == 422 and "private key" in res.json()["detail"] and secret not in res.text
    assert secret not in json.dumps(_owner(ws).get(KEYS).json())


def test_more_than_ten_keys_are_refused(ws):
    assert _put(_owner(ws), *[(AgeKey().public, "") for _ in range(11)]).status_code == 422


def test_an_empty_list_turns_it_off(ws):
    _put(_owner(ws), (AgeKey().public, ""))
    body = _put(_owner(ws)).json()
    assert body["recipients"] == [] and body["encrypted"] is False


# ── bundles made afterwards ────────────────────────────────────────────────


def test_without_keys_a_backup_is_a_plain_zip(ws):
    meta, downloaded = _backup(_owner(ws))
    assert meta["filename"].endswith(".zip") and "age-encryption" not in downloaded.text[:30]
    assert any(name.endswith(".json") for name in _zip_names(downloaded.content))


def test_with_a_key_the_bundle_is_encrypted_and_only_that_key_opens_it(ws):
    mine, stranger = AgeKey(), AgeKey()
    _put(_owner(ws), (mine.public, "mine"))
    meta, downloaded = _backup(_owner(ws))

    assert meta["filename"].endswith(".zip.age") and downloaded.headers["content-type"].startswith("application/octet-stream")
    assert downloaded.content.startswith(backup_encryption.AGE_MAGIC) and b"kept-tag" not in downloaded.content
    assert not list(get_app_dirs().BACKUP_DIR.glob(meta["filename"].removesuffix(".age")))  # no plaintext zip left behind
    assert any(n.endswith(".json") for n in _zip_names(pyrage.decrypt(downloaded.content, [mine.identity])))
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(downloaded.content, [stranger.identity])


def test_an_ssh_key_opens_it_too(ws):
    age_key, ssh_key = AgeKey(), SshKey()
    _put(_owner(ws), (age_key.public, ""), (ssh_key.public, ""))
    _, downloaded = _backup(_owner(ws))
    for identity in (age_key.identity, ssh_key.identity):
        assert _zip_names(pyrage.decrypt(downloaded.content, [identity]))


def test_the_platform_recovery_key_is_a_recipient_unless_the_owner_leaves_it_out(ws, monkeypatch):
    mine, platform = AgeKey(), AgeKey()
    monkeypatch.setenv("BACKUP_AGE_RECIPIENTS", platform.public)
    assert _owner(ws).get(KEYS).json()["platformKeyAvailable"] is True

    _put(_owner(ws), (mine.public, ""))  # include the platform key (the default)
    _, with_platform = _backup(_owner(ws))
    assert _zip_names(pyrage.decrypt(with_platform.content, [platform.identity]))

    _put(_owner(ws), (mine.public, ""), include_platform_key=False)
    _, without = _backup(_owner(ws))
    assert _zip_names(pyrage.decrypt(without.content, [mine.identity]))
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(without.content, [platform.identity])


def test_the_owner_is_shown_which_recovery_key_it_is_without_its_text(ws, monkeypatch):
    platform = AgeKey()
    monkeypatch.setenv("BACKUP_AGE_RECIPIENTS", f"{platform.public}, age1notvalid")
    res = _owner(ws).get(KEYS)
    body = res.json()
    assert body["platformKeys"][0] == {"fingerprint": f"{platform.public[:9]}...{platform.public[-6:]}", "kind": "age"}
    assert body["platformKeys"][1]["kind"] is None and "not a valid key" in body["platformKeys"][1]["fingerprint"]
    assert platform.public not in res.text
    monkeypatch.delenv("BACKUP_AGE_RECIPIENTS")
    assert _owner(ws).get(KEYS).json()["platformKeys"] == []


def test_no_platform_key_configured_means_only_the_workspaces_keys(ws, monkeypatch):
    monkeypatch.delenv("BACKUP_AGE_RECIPIENTS", raising=False)
    mine = AgeKey()
    _put(_owner(ws), (mine.public, ""))
    assert _owner(ws).get(KEYS).json()["platformKeyAvailable"] is False
    _, downloaded = _backup(_owner(ws))
    assert _zip_names(pyrage.decrypt(downloaded.content, [mine.identity]))


def test_a_workspace_that_asked_for_encryption_never_keeps_a_plain_bundle_when_it_fails(db_session, ws, monkeypatch):
    _put(_owner(ws), (AgeKey().public, ""))
    slug = db_session.get(Groups, ws.gid).slug

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pyrage, "encrypt_file", boom)
    res = _owner(ws).post(f"{BASE}/backups")
    assert res.status_code == 500 and "no backup was kept" in res.json()["detail"]
    # Only this workspace's files: the folder is shared with tests running in other processes, so a before/after listing of all of it is not stable.
    assert list(get_app_dirs().BACKUP_DIR.glob(f"{slug}-backup-*")) == []


def test_changing_the_keys_does_not_touch_bundles_already_made(ws):
    first, second = AgeKey(), AgeKey()
    _put(_owner(ws), (first.public, ""))
    _, old = _backup(_owner(ws))
    _put(_owner(ws), (second.public, ""))
    assert _zip_names(pyrage.decrypt(old.content, [first.identity]))
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(old.content, [second.identity])


# ── listing, download rules, import ─────────────────────────────────────────


def test_encrypted_bundles_are_listed_and_only_by_their_own_workspace(ws):
    _put(_owner(ws), (AgeKey().public, ""))
    meta, _ = _backup(_owner(ws))
    assert meta["filename"] in {b["filename"] for b in _owner(ws).get(f"{BASE}/backups").json()}
    assert _owner(ws).get(f"{BASE}/backups/other-workspace-backup-2026-01-01-0123456789abcdef.zip.age").status_code == 403


def test_importing_an_encrypted_bundle_says_to_decrypt_it_first(ws):
    _put(_owner(ws), (AgeKey().public, ""))
    _, downloaded = _backup(_owner(ws))
    res = _owner(ws).post(f"{BASE}/import", files={"file": ("backup.zip.age", downloaded.content, "application/octet-stream")})
    assert res.status_code == 400 and "Decrypt it" in res.json()["detail"] and "age -d" in res.json()["detail"]


def test_a_decrypted_bundle_imports_and_restores_what_was_removed(db_session, ws):
    mine = AgeKey()
    _put(_owner(ws), (mine.public, ""))
    _, downloaded = _backup(_owner(ws))
    db_session.query(Tags).filter(Tags.group_id == ws.gid).delete(synchronize_session=False)
    db_session.commit()

    plain = pyrage.decrypt(downloaded.content, [mine.identity])
    res = _owner(ws).post(f"{BASE}/import", files={"file": ("backup.zip", plain, "application/zip")})

    assert res.status_code == 200, res.text
    db_session.expire_all()
    assert {t.slug for t in db_session.query(Tags).filter(Tags.group_id == ws.gid)} == {"kept-tag"}


def test_an_imported_bundle_can_never_set_who_opens_the_workspaces_backups():
    from marvin.repos.seed.bundle_columns import COLUMNS, import_columns

    forged = {"backupEncryptionJson": {"recipients": [{"key": "age1attacker"}]}, "backup_encryption_json": {"recipients": []}, "privateGroup": True}
    taken = import_columns(forged, "site")
    assert taken == {"private_group": True}  # a listed column is read; the backup keys are not one
    assert all("backup_encryption" not in column for columns in COLUMNS.values() for column in columns)  # and nothing exports them either
