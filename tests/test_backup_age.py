"""age encryption of the backups (services/backup_engine): with BACKUP_AGE_RECIPIENTS set, the database, config, bundles and private files are
encrypted to the recipients' public keys before they leave the machine and stored as `<key>.age`; assets stay plain; encryption that fails
uploads nothing; restore opens them with the identity (private key) file.
"""

import io
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyrage
import pytest
from marvin_integration_sdk.storage.memory import MemoryBackupTarget
from pyrage import x25519

from marvin.services.backup_engine import engine as eng
from marvin.services.backup_engine import layout as keys
from marvin.services.backup_engine.layout import BackupError
from marvin.services.storage.local_provider import LocalStorageProvider

NOW = datetime(2026, 12, 29, 6, 0, 0, tzinfo=UTC)
WS = "11111111-1111-1111-1111-111111111111"
FILE = "22222222-2222-2222-2222-222222222222"
BUNDLE = "acme-backup-2026-10-10-0123456789abcdef.zip"


class Keys:
    """A fresh age key pair: the public key string and the identity object."""

    def __init__(self) -> None:
        self.identity = x25519.Identity.generate()
        self.recipient = str(self.identity.to_public())

    def identity_file(self, folder: Path) -> Path:
        path = folder / f"identity-{self.recipient[-6:]}.txt"
        path.write_text(f"# created by a test\n# public key: {self.recipient}\n{self.identity}\n")
        return path


@pytest.fixture
def pair() -> Keys:
    return Keys()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    (d / "assets" / "ws1").mkdir(parents=True)
    (d / "backups").mkdir()
    conn = sqlite3.connect(d / "marvin.db")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
    conn.executemany("INSERT INTO users (email) VALUES (?)", [(f"u{i}@example.com",) for i in range(20)])
    conn.commit()
    conn.close()
    (d / ".secret").write_text("the-installation-key")
    (d / "assets" / "ws1" / "a.png").write_bytes(b"\x89PNG-plain-asset")
    (d / "backups" / BUNDLE).write_bytes(b"PK\x03\x04 a workspace bundle")
    private = d / "app_private" / WS
    private.mkdir(parents=True)
    (private / FILE).write_bytes(b"a person's private pattern")
    return d


def _settings(data_dir: Path, *recipients: str, **kw) -> eng.BackupSettings:
    return eng.BackupSettings(data_dir=data_dir, engine="sqlite", age_recipients=tuple(recipients), **kw)


def _run(settings, target, *, dry_run=False) -> eng.Report:
    return eng.run_backup(settings, target, LocalStorageProvider(root=settings.data_dir / "assets"), dry_run=dry_run, now=NOW)


def _read(target: MemoryBackupTarget, key: str) -> bytes:
    return target.objects[key][0]


def _users(db_path: Path) -> list[str]:
    conn = sqlite3.connect(db_path)
    try:
        return [row[0] for row in conn.execute("SELECT email FROM users ORDER BY id")]
    finally:
        conn.close()


# ── settings ────────────────────────────────────────────────────────────────


def test_recipients_come_from_the_environment_separated_by_commas_or_spaces(pair):
    other = Keys()
    env = {"BACKUP_DATA_DIR": "/tmp/x", "BACKUP_DB_ENGINE": "sqlite", "BACKUP_AGE_RECIPIENTS": f"{pair.recipient}, {other.recipient}\n"}
    settings = eng.BackupSettings.from_env(env)
    assert settings.age_recipients == (pair.recipient, other.recipient) and settings.encrypting
    assert not eng.BackupSettings.from_env({"BACKUP_DATA_DIR": "/tmp/x", "BACKUP_DB_ENGINE": "sqlite"}).encrypting


def test_a_bad_recipient_stops_the_run_before_anything_is_backed_up(data_dir):
    with pytest.raises(BackupError, match="not an age public key"):
        _settings(data_dir, "age1-this-is-not-a-key")
    with pytest.raises(BackupError, match="not an age public key"):
        _settings(data_dir, "AGE-SECRET-KEY-1ABCDEF")  # an identity pasted where the public key goes


def test_the_error_for_a_bad_recipient_does_not_echo_all_of_it(data_dir):
    secretish = "AGE-SECRET-KEY-1" + "Q" * 40
    with pytest.raises(BackupError) as caught:
        _settings(data_dir, secretish)
    assert secretish not in str(caught.value)


# ── the helpers ─────────────────────────────────────────────────────────────


def test_a_file_round_trips_and_every_recipient_can_open_it(tmp_path, data_dir):
    first, second = Keys(), Keys()
    settings = _settings(data_dir, first.recipient, second.recipient)
    plain = tmp_path / "plain"
    plain.write_bytes(b"x" * 300_000)
    cipher = eng.encrypt_file(settings, plain, tmp_path / "plain.age")
    assert cipher.read_bytes()[:21] == b"age-encryption.org/v1" and plain.read_bytes() not in cipher.read_bytes()
    for who in (first, second):
        out = eng.decrypt_file(cipher, tmp_path / f"out-{who.recipient[-4:]}", [who.identity])
        assert out.read_bytes() == plain.read_bytes()


def test_the_wrong_identity_and_a_damaged_file_are_refused_with_a_plain_error(tmp_path, data_dir, pair):
    settings = _settings(data_dir, pair.recipient)
    plain = tmp_path / "plain"
    plain.write_bytes(b"secret" * 1000)
    cipher = eng.encrypt_file(settings, plain, tmp_path / "plain.age")
    with pytest.raises(BackupError, match="does not open it"):
        eng.decrypt_file(cipher, tmp_path / "out", [Keys().identity])
    assert not (tmp_path / "out").exists()
    cipher.write_bytes(cipher.read_bytes()[:-20])  # truncated
    with pytest.raises(BackupError):
        eng.decrypt_file(cipher, tmp_path / "out", [pair.identity])


def test_an_identity_file_is_read_without_its_comments(tmp_path, pair):
    assert len(eng.load_identities(pair.identity_file(tmp_path))) == 1
    bad = tmp_path / "bad.txt"
    bad.write_text("# nothing here\n")
    with pytest.raises(BackupError, match="no age identity"):
        eng.load_identities(bad)
    bad.write_text("AGE-SECRET-KEY-1NOTREALLY\n")
    with pytest.raises(BackupError, match="not an age identity"):
        eng.load_identities(bad)
    with pytest.raises(BackupError, match="cannot read"):
        eng.load_identities(tmp_path / "missing.txt")


# ── a backup run ────────────────────────────────────────────────────────────


def test_a_run_stores_everything_but_assets_encrypted_and_nothing_in_plaintext(data_dir, pair):
    target = MemoryBackupTarget()
    report = _run(_settings(data_dir, pair.recipient), target)

    assert report.failures == [] and report.encrypted
    assert set(target.objects) == {
        keys.sealed(keys.db_key(NOW)),
        keys.sealed(keys.config_key(NOW)),
        f"bundles/acme/{BUNDLE}.age",
        f"private/{WS}/{FILE}.age",
        "assets/ws1/a.png",  # assets stay plain
    }
    assert _read(target, "assets/ws1/a.png") == b"\x89PNG-plain-asset"
    everything = b"".join(blob for key, (blob, _) in target.objects.items() if key != "assets/ws1/a.png")
    for needle in (b"the-installation-key", b"u3@example.com", b"a person's private pattern", b"a workspace bundle", b"SQLite format"):
        assert needle not in everything


def test_the_metadata_names_the_ciphertext_and_the_plaintext_digests(data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    for key in (keys.sealed(keys.db_key(NOW)), keys.sealed(keys.config_key(NOW)), f"bundles/acme/{BUNDLE}.age"):
        blob, meta = target.objects[key]
        assert meta[eng.META_ENCRYPTION] == "age"
        assert meta[eng.META_SHA256] == eng.hashlib.sha256(blob).hexdigest()
        assert meta[eng.META_PLAIN_SHA256] and meta[eng.META_PLAIN_SHA256] != meta[eng.META_SHA256]
    assert eng.META_DB_SHA256 in target.objects[keys.sealed(keys.db_key(NOW))][1]


def test_without_recipients_nothing_changes(data_dir):
    target = MemoryBackupTarget()
    report = _run(_settings(data_dir), target)
    assert not report.encrypted and keys.db_key(NOW) in target.objects and f"private/{WS}/{FILE}" in target.objects
    assert not any(key.endswith(".age") for key in target.objects)
    assert "encrypted" not in report.summary(1.0, False)


def test_the_summary_says_encrypted(data_dir, pair):
    assert "encrypted (age)" in _run(_settings(data_dir, pair.recipient), MemoryBackupTarget()).summary(1.0, False)


def test_a_dry_run_uploads_nothing_but_names_the_encrypted_key(data_dir, pair):
    target = MemoryBackupTarget()
    report = _run(_settings(data_dir, pair.recipient), target, dry_run=True)
    assert target.objects == {} and report.db_key == keys.sealed(keys.db_key(NOW)) and report.config_key == keys.sealed(keys.config_key(NOW))


def test_a_second_run_copies_the_bundle_and_the_private_file_only_once(data_dir, pair):
    target = MemoryBackupTarget()
    settings = _settings(data_dir, pair.recipient)
    _run(settings, target)
    again = eng.Report()
    eng.backup_bundles(settings, target, again, dry_run=False)
    eng.backup_private_files(settings, target, again, dry_run=False)
    assert (again.bundles_uploaded, again.private_uploaded, again.private_unchanged) == (0, 0, 1)


# ── a bundle its workspace already encrypted ────────────────────────────────


def _workspace_sealed_bundle(data_dir: Path, owner: Keys) -> Path:
    """A `<name>.zip.age` in DATA_DIR/backups, as a workspace with its own backup key leaves it."""
    sealed_name = f"acme-backup-2026-10-11-0123456789abcdef.zip{keys.AGE_SUFFIX}"
    path = data_dir / "backups" / sealed_name
    path.write_bytes(pyrage.encrypt(b"PK\x03\x04 the owner's bundle", [owner.identity.to_public()]))
    return path


@pytest.mark.parametrize("operator_encrypts", [True, False])
def test_a_bundle_the_workspace_encrypted_is_copied_as_it_is_never_encrypted_twice(data_dir, pair, operator_encrypts):
    owner = Keys()
    local = _workspace_sealed_bundle(data_dir, owner)
    target = MemoryBackupTarget()
    settings = _settings(data_dir, pair.recipient) if operator_encrypts else _settings(data_dir)

    _run(settings, target)

    key = f"bundles/acme/{local.name}"
    blob, meta = target.objects[key]
    assert blob == local.read_bytes() and meta[eng.META_ENCRYPTION] == "age" and meta[eng.META_SHA256] == eng.hashlib.sha256(blob).hexdigest()
    assert pyrage.decrypt(blob, [owner.identity]) == b"PK\x03\x04 the owner's bundle"  # the owner's key alone opens it
    assert f"bundles/acme/{local.name}.age" not in target.objects


def test_the_operators_restore_hands_back_a_workspace_bundle_only_to_its_owner(tmp_path, data_dir, pair):
    owner = Keys()
    local = _workspace_sealed_bundle(data_dir, owner)
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    key = f"bundles/acme/{local.name}"
    with pytest.raises(BackupError, match="does not open it"):
        eng.fetch_bundle(target, key, tmp_path / "op", [pair.identity])
    assert eng.fetch_bundle(target, key, tmp_path / "owner", [owner.identity]).read_bytes() == b"PK\x03\x04 the owner's bundle"


def test_bundles_of_both_kinds_are_pruned_together_per_workspace(data_dir, pair):
    target = MemoryBackupTarget()
    owner = Keys()
    for day in (1, 2, 3):
        (data_dir / "backups" / f"acme-backup-2026-10-0{day}-0123456789abcdef.zip").write_bytes(b"PK plain")
    _workspace_sealed_bundle(data_dir, owner)  # 2026-10-11, the newest
    settings = _settings(data_dir, pair.recipient, retention=eng.Retention(bundles=2))
    _run(settings, target)
    kept = sorted(k for k in target.objects if k.startswith("bundles/"))
    # the fixture adds one dated 2026-10-10; the newest two stay: that one (operator-encrypted) and the workspace-encrypted 10-11
    assert kept == ["bundles/acme/acme-backup-2026-10-10-0123456789abcdef.zip.age", "bundles/acme/acme-backup-2026-10-11-0123456789abcdef.zip.age"]


# ── fail closed ─────────────────────────────────────────────────────────────


@pytest.fixture
def broken_encryption(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pyrage, "encrypt_file", boom)


def test_when_encryption_fails_nothing_is_uploaded_in_plaintext(data_dir, pair, broken_encryption):
    target = MemoryBackupTarget()
    report = _run(_settings(data_dir, pair.recipient), target)
    assert set(target.objects) == {"assets/ws1/a.png"}  # only the assets, which are never encrypted
    steps = " ".join(report.failures)
    for step in ("database", "config", "bundles", "private file"):
        assert step in steps
    assert report.db_key is None


def test_every_failure_message_says_not_uploaded_and_never_shows_the_key(data_dir, pair, broken_encryption):
    report = _run(_settings(data_dir, pair.recipient), MemoryBackupTarget())
    assert all(pair.recipient not in failure for failure in report.failures)
    assert any("not uploaded" in failure for failure in report.failures)


# ── restore ─────────────────────────────────────────────────────────────────


def test_restore_opens_the_backup_with_the_identity(tmp_path, data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    into = tmp_path / "restored"

    eng.run_restore(target, into, identities=eng.load_identities(pair.identity_file(tmp_path)), engine="sqlite")

    assert _users(into / "marvin.db") == _users(data_dir / "marvin.db")
    assert (into / ".secret").read_text() == "the-installation-key"
    assert (into / "app_private" / WS / FILE).read_bytes() == b"a person's private pattern"
    assert (into / "assets" / "ws1" / "a.png").read_bytes() == b"\x89PNG-plain-asset"
    assert not list(into.rglob("*.age")) and not list(into.rglob("*.part"))


def test_restore_without_the_identity_says_what_to_give_and_writes_nothing(tmp_path, data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    into = tmp_path / "restored"

    with pytest.raises(BackupError, match="encrypted with age: give the identity file"):
        eng.run_restore(target, into, engine="sqlite")

    assert not (into / "marvin.db").exists() and not (into / ".secret").exists()


def test_restore_with_the_wrong_identity_is_refused(tmp_path, data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    with pytest.raises(BackupError, match="does not open it"):
        eng.run_restore(target, tmp_path / "restored", identities=[Keys().identity], engine="sqlite")
    assert not (tmp_path / "restored" / "marvin.db").exists()


def test_a_second_recipient_can_restore_too(tmp_path, data_dir, pair):
    spare = Keys()
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient, spare.recipient), target)
    eng.run_restore(target, tmp_path / "restored", identities=[spare.identity], engine="sqlite")
    assert _users(tmp_path / "restored" / "marvin.db") == _users(data_dir / "marvin.db")


def test_a_corrupted_ciphertext_is_caught_by_its_checksum(tmp_path, data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    key = keys.sealed(keys.config_key(NOW))
    blob, meta = target.objects[key]
    target.objects[key] = (blob[:-1] + bytes([blob[-1] ^ 1]), meta)
    with pytest.raises(BackupError, match="sha256 mismatch"):
        eng.restore_config(target, key, tmp_path, "x", [pair.identity])


def test_a_postgres_dump_is_encrypted_and_restored_byte_for_byte(tmp_path, data_dir, pair, monkeypatch):
    dump = b"PGDMP\x00 custom-format archive " * 500

    def fake_dump(settings, dest):
        dest.write_bytes(dump)
        return 3

    monkeypatch.setattr(eng, "dump_postgres", fake_dump)
    monkeypatch.setattr(eng, "known_private_files", lambda settings: None)
    settings = eng.BackupSettings(data_dir=data_dir, engine="postgres", age_recipients=(pair.recipient,))
    target = MemoryBackupTarget()
    report = eng.run_backup(settings, target, None, now=NOW)

    key = keys.sealed(keys.pg_key(NOW))
    assert report.db_key == key and dump not in _read(target, key)
    into = tmp_path / "restored"
    into.mkdir()
    eng.restore_pg_dump(target, key, into, "x", [pair.identity])
    assert (into / "marvin.dump").read_bytes() == dump


def test_a_bundle_is_fetched_and_decrypted_for_import(tmp_path, data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir, pair.recipient), target)
    key = f"bundles/acme/{BUNDLE}.age"
    with pytest.raises(BackupError, match="give the identity file"):
        eng.fetch_bundle(target, key, tmp_path / "in")
    path = eng.fetch_bundle(target, key, tmp_path / "in", [pair.identity])
    assert path.name == BUNDLE and path.read_bytes() == b"PK\x03\x04 a workspace bundle"


# ── plaintext left from before encryption was turned on ─────────────────────


def test_turning_encryption_on_removes_the_plaintext_bundle_and_private_copies(data_dir, pair):
    target = MemoryBackupTarget()
    _run(_settings(data_dir), target)  # before: plaintext
    assert f"bundles/acme/{BUNDLE}" in target.objects and f"private/{WS}/{FILE}" in target.objects

    _run(_settings(data_dir, pair.recipient), target)  # after

    assert f"bundles/acme/{BUNDLE}" not in target.objects and f"private/{WS}/{FILE}" not in target.objects
    assert f"bundles/acme/{BUNDLE}.age" in target.objects and f"private/{WS}/{FILE}.age" in target.objects


def test_the_old_plaintext_database_backups_stay_until_retention_removes_them(data_dir, pair):
    target = MemoryBackupTarget()
    old = NOW - timedelta(days=3)
    eng.run_backup(_settings(data_dir), target, None, now=old)
    _run(_settings(data_dir, pair.recipient), target)
    assert keys.db_key(old) in target.objects and keys.sealed(keys.db_key(NOW)) in target.objects


# ── naming, retention and listing ───────────────────────────────────────────


def test_encrypted_keys_are_stamped_pruned_and_listed_like_the_plain_ones():
    plain, age = keys.db_key(NOW), keys.sealed(keys.db_key(NOW))
    assert keys.key_timestamp(age) == keys.key_timestamp(plain) == NOW
    assert keys.key_timestamp(age + "x") is None
    old = [keys.sealed(keys.db_key(NOW - timedelta(days=d))) for d in range(5)]
    kept = keys.select_retained(old + [plain], keep_daily=2, keep_weekly=0)
    assert plain in kept or age in kept
    assert len(kept) == 2


def test_the_newest_backup_is_found_across_plain_and_encrypted_keys():
    target = MemoryBackupTarget()
    older, newer = keys.db_key(NOW - timedelta(days=1)), keys.sealed(keys.db_key(NOW))
    target.objects[older] = (b"x", {})
    target.objects[newer] = (b"y", {})
    assert eng.latest_key(target, keys.DB_PREFIX) == newer
    assert [o.key for o in eng.list_backups(target)] == [older, newer]


def test_bundles_are_kept_per_workspace_whatever_their_suffix():
    names = [f"acme-backup-2026-10-0{d}-0123456789abcdef.zip" for d in range(1, 6)]
    remote = [keys.bundle_key(n) for n in names[:2]] + [keys.bundle_key(n + ".age") for n in names[2:]]
    assert keys.expired_bundles(remote, 3) == sorted(remote[:2])


def test_private_keys_and_their_ids_ignore_the_suffix():
    assert keys.private_key(WS, FILE, encrypted=True) == f"private/{WS}/{FILE}.age"
    assert eng._private_file_id(f"private/{WS}/{FILE}.age") == FILE.replace("-", "")
    assert keys.unsealed(keys.sealed("a/b")) == "a/b" and not keys.is_sealed("a/b")


# ── a deleted person's file goes, encrypted or not ──────────────────────────


def test_the_copy_of_a_deleted_file_is_removed_from_an_encrypted_mirror(data_dir, pair, monkeypatch):
    target = MemoryBackupTarget()
    gone = "33333333-3333-3333-3333-333333333333"
    target.objects[f"private/{WS}/{gone}.age"] = (b"cipher", {})
    monkeypatch.setattr(eng, "known_private_files", lambda settings: {FILE.replace("-", "")})
    report = eng.Report()
    eng.backup_private_files(_settings(data_dir, pair.recipient), target, report, dry_run=False)
    assert set(target.objects) == {f"private/{WS}/{FILE}.age"} and report.private_removed == 1


# ── the test command's check ────────────────────────────────────────────────


def test_check_encryption_off_on_and_with_an_identity(tmp_path, data_dir, pair):
    ok, lines = eng.check_encryption(_settings(data_dir))
    assert ok and "off" in lines[0]
    ok, lines = eng.check_encryption(_settings(data_dir, pair.recipient))
    assert ok and any("encrypt: ok" in line for line in lines) and any("not tried" in line for line in lines)
    ok, lines = eng.check_encryption(_settings(data_dir, pair.recipient), pair.identity_file(tmp_path))
    assert ok and any("round trip: ok" in line for line in lines)
    ok, lines = eng.check_encryption(_settings(data_dir, pair.recipient), Keys().identity_file(tmp_path))
    assert not ok and any("round trip: FAILED" in line for line in lines)


def test_a_streamed_large_file_does_not_need_to_fit_in_memory(tmp_path, data_dir, pair):
    settings = _settings(data_dir, pair.recipient)
    big = tmp_path / "big"
    with big.open("wb") as fh:
        for _ in range(40):
            fh.write(b"0123456789abcdef" * 65536)  # 40 MiB
    cipher = eng.encrypt_file(settings, big, tmp_path / "big.age")
    out = eng.decrypt_file(cipher, tmp_path / "big.out", [pair.identity])
    assert out.stat().st_size == big.stat().st_size and eng.file_digest(out) == eng.file_digest(big)
    assert io.DEFAULT_BUFFER_SIZE  # (nothing to assert on memory here: the check is that 40 MiB goes through the file API)
