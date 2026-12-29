"""The backup job and a site person's private files (DATA_DIR/app_private): they are mirrored to the backup target under
``private/<workspace>/<file>`` (never to the public asset storage), a file whose row is gone is removed from the target, and a
restore brings them back.
"""

import sqlite3
import uuid
from pathlib import Path

import pytest
from marvin_integration_sdk.storage.memory import MemoryBackupTarget

from marvin.services.backup_engine import engine as eng
from marvin.services.backup_engine.layout import BackupError
from marvin.services.backup_engine.local_target import LocalBackupTarget

WS = str(uuid.uuid4())
OTHER_WS = str(uuid.uuid4())


def _file_id() -> str:
    return str(uuid.uuid4())


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def _put(data_dir: Path, workspace: str, file_id: str, content: bytes) -> Path:
    path = data_dir / "app_private" / workspace / file_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _database(data_dir: Path, ids: list[str] | None, *, dashes: bool = True) -> None:
    """The SQLite file with an `app_files` table holding `ids` (None: no such table, as before site users)."""
    conn = sqlite3.connect(data_dir / "marvin.db")
    conn.execute("CREATE TABLE other (id INTEGER)")
    if ids is not None:
        conn.execute("CREATE TABLE app_files (id TEXT PRIMARY KEY)")
        conn.executemany("INSERT INTO app_files VALUES (?)", [(i if dashes else i.replace("-", ""),) for i in ids])
    conn.commit()
    conn.close()


def _settings(data_dir: Path, **kw) -> eng.BackupSettings:
    return eng.BackupSettings(data_dir=data_dir, engine="sqlite", **kw)


def _run(settings, target, *, dry_run=False) -> eng.Report:
    report = eng.Report()
    eng.backup_private_files(settings, target, report, dry_run)
    return report


def _keys(target) -> set[str]:
    return set(target.list("private/"))


def test_every_finished_file_is_mirrored_under_its_workspace_and_id(data_dir):
    a, b = _file_id(), _file_id()
    _put(data_dir, WS, a, b"first")
    _put(data_dir, OTHER_WS, b, b"second!")
    _put(data_dir, WS, _file_id() + ".part", b"still arriving")  # an upload in progress is not a file yet
    (data_dir / "app_private" / "stray.txt").write_bytes(b"not in a workspace folder")
    target = MemoryBackupTarget()

    report = _run(_settings(data_dir), target)

    assert _keys(target) == {f"private/{WS}/{a}", f"private/{OTHER_WS}/{b}"}
    assert target.objects[f"private/{WS}/{a}"][0] == b"first"
    assert (report.private_uploaded, report.private_uploaded_bytes, report.private_unchanged, report.failures) == (2, 12, 0, [])


def test_a_second_run_copies_nothing_again(data_dir):
    _put(data_dir, WS, _file_id(), b"x")
    target = MemoryBackupTarget()
    _run(_settings(data_dir), target)

    again = _run(_settings(data_dir), target)

    assert (again.private_uploaded, again.private_unchanged) == (0, 1)


def test_a_target_that_checks_size_copies_a_file_whose_size_changed(data_dir, tmp_path):
    file_id = _file_id()
    path = _put(data_dir, WS, file_id, b"short")
    (tmp_path / "offsite").mkdir()
    target = LocalBackupTarget(tmp_path / "offsite")  # the local target: size is checked
    _run(_settings(data_dir), target)
    path.write_bytes(b"a longer content")

    again = _run(_settings(data_dir), target)

    assert (again.private_uploaded, again.private_unchanged) == (1, 0)
    got = tmp_path / "got"
    target.get(f"private/{WS}/{file_id}", got)
    assert got.read_bytes() == b"a longer content"


def test_a_remote_target_trusts_the_key_because_a_file_is_written_once(data_dir):
    file_id = _file_id()
    path = _put(data_dir, WS, file_id, b"short")
    target = MemoryBackupTarget()  # not "local": presence is enough
    _run(_settings(data_dir), target)
    path.write_bytes(b"a longer content")

    assert _run(_settings(data_dir), target).private_unchanged == 1
    assert target.objects[f"private/{WS}/{file_id}"][0] == b"short"


def test_a_dry_run_counts_and_uploads_nothing(data_dir):
    _put(data_dir, WS, _file_id(), b"abc")
    target = MemoryBackupTarget()

    report = _run(_settings(data_dir), target, dry_run=True)

    assert report.private_uploaded == 1 and _keys(target) == set()


def test_it_can_be_turned_off(data_dir):
    _put(data_dir, WS, _file_id(), b"abc")
    target = MemoryBackupTarget()

    report = _run(_settings(data_dir, private_files=False), target)

    assert report.private_uploaded == 0 and _keys(target) == set()


@pytest.mark.parametrize("value, expected", [(None, True), ("", True), ("true", True), ("0", False), ("false", False), ("No", False), ("off", False)])
def test_the_environment_switch(value, expected):
    env = {"BACKUP_DATA_DIR": "/tmp/x", "BACKUP_DB_ENGINE": "sqlite"} | ({} if value is None else {"BACKUP_PRIVATE_FILES": value})
    assert eng.BackupSettings.from_env(env).private_files is expected


def test_no_private_folder_is_not_an_error(data_dir):
    report = _run(_settings(data_dir), MemoryBackupTarget())
    assert (report.private_uploaded, report.private_unchanged, report.failures) == (0, 0, [])


@pytest.mark.parametrize("dashes", [True, False])
def test_a_copy_whose_row_is_gone_is_removed_and_the_others_stay(data_dir, dashes):
    kept, gone = _file_id(), _file_id()
    _put(data_dir, WS, kept, b"keep")
    target = MemoryBackupTarget()
    target.objects[f"private/{WS}/{gone}"] = (b"deleted by its owner", {})  # mirrored earlier, its file and row are gone since
    target.objects["private/loose-key"] = (b"not a file key", {})  # not the shape, never touched
    target.objects["assets/ws/a.png"] = (b"an asset", {})
    _database(data_dir, [kept], dashes=dashes)

    report = _run(_settings(data_dir), target)

    assert _keys(target) == {f"private/{WS}/{kept}", "private/loose-key"}
    assert "assets/ws/a.png" in target.objects
    assert report.private_removed == 1


def test_a_file_the_database_knows_is_kept_even_when_its_bytes_are_missing_here(data_dir):
    file_id = _file_id()
    target = MemoryBackupTarget()
    target.objects[f"private/{WS}/{file_id}"] = (b"the only copy", {})
    _database(data_dir, [file_id])  # the folder was lost; the target's copy is how it comes back

    assert _run(_settings(data_dir), target).private_removed == 0
    assert _keys(target) == {f"private/{WS}/{file_id}"}


def test_a_dry_run_removes_nothing(data_dir):
    gone = _file_id()
    target = MemoryBackupTarget()
    target.objects[f"private/{WS}/{gone}"] = (b"x", {})
    _database(data_dir, [])

    report = _run(_settings(data_dir), target, dry_run=True)

    assert report.private_removed == 1 and _keys(target) == {f"private/{WS}/{gone}"}


def test_an_unreadable_database_thins_nothing(data_dir):
    target = MemoryBackupTarget()
    target.objects[f"private/{WS}/{_file_id()}"] = (b"x", {})
    _database(data_dir, None)  # an older schema: there is no app_files table

    report = _run(_settings(data_dir), target)

    assert report.private_removed == 0 and len(_keys(target)) == 1 and report.failures == []


def test_postgres_asks_psql_for_the_ids(data_dir, monkeypatch):
    kept, gone = _file_id(), _file_id()
    _put(data_dir, WS, kept, b"keep")
    target = MemoryBackupTarget()
    target.objects[f"private/{WS}/{gone}"] = (b"x", {})
    asked = []

    class _Result:
        stdout = f"{kept.upper()}\n\n"

    monkeypatch.setattr(eng, "_run_pg", lambda args, settings, what: asked.append(args) or _Result())

    report = _run(eng.BackupSettings(data_dir=data_dir, engine="postgres"), target)

    assert asked and asked[0][0] == "psql" and "app_files" in asked[0][-1]
    assert _keys(target) == {f"private/{WS}/{kept}"} and report.private_removed == 1


def test_one_unreadable_file_is_a_failure_and_the_rest_are_copied(data_dir):
    good, bad = _file_id(), _file_id()
    _put(data_dir, WS, good, b"ok")
    _put(data_dir, WS, bad, b"boom")

    class _Flaky(MemoryBackupTarget):
        def put_file(self, key, path, metadata=None, content_type=None):
            if key.endswith(bad):
                raise PermissionError("denied")
            super().put_file(key, path, metadata, content_type)

    target = _Flaky()
    report = _run(_settings(data_dir), target)

    assert _keys(target) == {f"private/{WS}/{good}"}
    assert report.private_uploaded == 1 and len(report.failures) == 1 and bad in report.failures[0]


def test_a_full_backup_includes_them_and_says_so(data_dir):
    _put(data_dir, WS, _file_id(), b"abc")
    _database(data_dir, None)
    (data_dir / ".secret").write_text("k")
    target = MemoryBackupTarget()

    report = eng.run_backup(_settings(data_dir), target, None)

    assert report.private_uploaded == 1
    assert "private files 1 uploaded (0.0 MB), 0 unchanged" in report.summary(1.0, False)


def test_the_summary_is_unchanged_when_there_are_none(data_dir):
    assert "private files" not in eng.Report().summary(1.0, False)


def test_restore_brings_the_files_back_and_leaves_what_is_there(data_dir, tmp_path):
    a, b = _file_id(), _file_id()
    _put(data_dir, WS, a, b"first")
    _put(data_dir, OTHER_WS, b, b"second")
    target = MemoryBackupTarget()
    _run(_settings(data_dir), target)
    into = tmp_path / "restored"
    present = _put(into, WS, a, b"first")  # already there and the same
    stray = _put(into, WS, _file_id(), b"local only")  # never deleted

    downloaded, unchanged = eng.restore_private_files(target, into)

    assert (downloaded, unchanged) == (1, 1)
    assert (into / "app_private" / OTHER_WS / b).read_bytes() == b"second"
    assert present.read_bytes() == b"first" and stray.exists()
    assert not list((into / "app_private").rglob("*.part"))


def test_restore_refuses_a_key_that_leaves_the_folder(tmp_path):
    target = MemoryBackupTarget()
    target.objects["private/../evil"] = (b"x", {})

    with pytest.raises(BackupError, match="outside"):
        eng.restore_private_files(target, tmp_path / "into")
    assert not (tmp_path / "into" / "evil").exists() and not (tmp_path / "evil").exists()


def test_restore_ignores_keys_that_are_not_ours(tmp_path):
    target = MemoryBackupTarget()
    target.objects["private/loose"] = (b"x", {})
    target.objects[f"private/{WS}/{_file_id()}/deeper"] = (b"x", {})

    assert eng.restore_private_files(target, tmp_path / "into") == (0, 0)
