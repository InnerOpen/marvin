"""The backup engine: back up a Marvin data directory to one backup target, restore from it, prune it.

Grew out of the old single-target ``scripts/offsite_backup.py`` (removed in storage slice 7), moved onto the storage
contract: its S3 ``Bucket`` became any ``BackupTarget``, and assets are read through the storage
provider (``iter_keys`` + ``get``) rather than ``DATA_DIR/assets``, so backups keep working once assets
live in a cloud bucket. The key layout is unchanged (see ``layout``), so a target reads and prunes the
history the old script wrote.

What a run backs up, and how:

- the database: a consistent SQLite snapshot (online backup API + ``integrity_check``, gzip), or a
  ``pg_dump --format=custom`` checked with ``pg_restore --list``; the POSTGRES_* connection travels in
  PG* environment variables, never on a command line. Object metadata carries ``sha256`` (and
  ``db-sha256`` of the uncompressed SQLite file); restore checks both.
- the config archive: ``.secret`` (it decrypts every stored secret, so a target must stay private),
  ``scheduler_state.json``, ``templates/``.
- an incremental asset mirror under ``assets/``: an asset is copied when the target lacks it, or the
  size or a comparable digest differs. Never deleted from the target.
- workspace backup bundles: each zip in ``DATA_DIR/backups`` (the Backups feature's, and the daily
  ``create_workspace_bundles`` task's) copied once to ``bundles/<workspace>/``, the newest
  ``retention.bundles`` per workspace kept — per-workspace restore points beside the full backup.

- age encryption (opt-in, ``BACKUP_AGE_RECIPIENTS``): the database, config, bundles and private files are encrypted to the
  recipients' public keys before they leave the machine and stored as ``<key>.age``; the identity (private key) is never on
  the cluster. If encryption is on and fails, nothing is uploaded for that object (it fails closed, never plaintext).
  Assets stay plain: they are public anyway and the incremental mirror compares their digests.

Each step that fails is reported and the rest still run; a family is pruned only after this run's
upload to it succeeded, counting backups that exist (a run of failures never empties a target), and
never ``assets/`` or keys the engine didn't name.

Like the old script it runs in a CronJob next to the live backend, so importing and running it must
not build Marvin's settings, create directories in DATA_DIR or open the database through SQLAlchemy:
configuration comes from the environment (``BackupSettings.from_env``).
"""

from __future__ import annotations

import gzip
import hashlib
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from marvin_integration_sdk.storage import BackupTarget, StorageConfigError, StorageProvider, TargetObject, read_config

from marvin.core.settings.db_providers import resolve_engine

from .layout import (
    AGE_SUFFIX,
    ASSETS_PREFIX,
    BUNDLES_PREFIX,
    CONFIG_PREFIX,
    DB_PREFIX,
    PG_PREFIX,
    PRIVATE_PREFIX,
    BackupError,
    Retention,
    asset_key,
    bundle_key,
    config_key,
    db_key,
    db_prefix,
    expired_bundles,
    is_sealed,
    key_timestamp,
    pg_key,
    private_key,
    sealed,
    select_expired,
    stamp,
    unsealed,
)

log = logging.getLogger("marvin.backup")

DB_NAME = "marvin.db"
PRIVATE_DIR_NAME = "app_private"
PG_DUMP_NAME = "marvin.dump"
SQLITE = "sqlite"
POSTGRES = "postgres"


def sqlite_db_file(env: Mapping[str, str]) -> Path:
    """The live SQLite file the job's environment points at: DB_SQLITE_PATH, else BACKUP_DATA_DIR/marvin.db."""
    if env.get("DB_SQLITE_PATH"):
        return Path(env["DB_SQLITE_PATH"])
    return Path(env.get("BACKUP_DATA_DIR") or "/app/data") / DB_NAME


def check_engine(engine: str) -> str:
    """`sqlite` or `postgres` (lower-cased), or a ValueError naming what the engine does handle."""
    engine = (engine or "").strip().lower()
    if engine not in (SQLITE, POSTGRES):
        raise ValueError(f"unknown DB engine {engine!r}; the backup engine handles {SQLITE!r} and {POSTGRES!r}")
    return engine


# Files and directories under DATA_DIR that go into the config archive. Logs, `.temp`, `backups/`,
# the `marvin.db.pre-*` manual snapshots and the live `-wal`/`-shm` files are deliberately absent.
CONFIG_FILES = (".secret", "scheduler_state.json")
CONFIG_DIRS = ("templates",)  # operator-supplied email templates (services/email)

META_SHA256 = "sha256"  # sha256 of the stored object (the .gz; the ciphertext when it is encrypted)
META_PLAIN_SHA256 = "plain-sha256"  # an encrypted object: sha256 of what it decrypts to
META_ENCRYPTION = "encryption"  # "age" on an encrypted object
META_DB_SHA256 = "db-sha256"  # sha256 of the uncompressed database

CHUNK = 1024 * 1024

#: The storage service saying "not now": an asset is tried a few times before it counts as a failure. botocore's own retry covers named
#: throttling codes and 5xx, but not a bare HTTP 429: a HEAD has no body, so its code is just "429", and Cloudflare R2 answers 429 under
#: load. Without this, one such answer in the ~1,100 per-asset checks of an hourly run made the whole run "partial".
TRANSIENT_CODES = frozenset(
    {"429", "500", "502", "503", "504", "SlowDown", "Throttling", "ThrottlingException", "RequestLimitExceeded", "RequestTimeout"}
)
ASSET_ATTEMPTS = 4
ASSET_RETRY_SECONDS = 2.0  # doubled after each failed attempt: 2, 4, 8
PG_DUMP_TIMEOUT = 1800  # seconds


# --------------------------------------------------------------------------------------------------
# Settings, targets and the asset source
# --------------------------------------------------------------------------------------------------


def normalize_prefix(prefix: str | None) -> str:
    """`dev`, `/dev/` and `dev/` all mean `dev/`; empty means the target's root."""
    prefix = (prefix or "").strip().strip("/")
    return f"{prefix}/" if prefix else ""


@dataclass
class BackupSettings:
    data_dir: Path
    engine: str = POSTGRES
    prefix: str = ""
    retention: Retention = field(default_factory=Retention)
    asset_provider: str = "local"
    assets_root: Path | None = None  # the local provider's root (default DATA_DIR/assets)
    extra_asset_providers: tuple[str, ...] = ()  # BACKUP_ASSET_PROVIDERS: more providers to mirror
    # libpq environment for pg_dump (PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE); never logged.
    pg_env: dict[str, str] = field(default_factory=dict, repr=False)
    sqlite_path: Path | None = None  # DB_SQLITE_PATH: the SQLite file, when it is not DATA_DIR/marvin.db
    private_files: bool = True  # BACKUP_PRIVATE_FILES: mirror the site people's private files (DATA_DIR/app_private); off with 0/false/no/off
    age_recipients: tuple[str, ...] = ()  # BACKUP_AGE_RECIPIENTS: age public keys (age1...); set, everything but assets is encrypted to them

    def __post_init__(self) -> None:
        self.engine = check_engine(self.engine)
        if self.age_recipients:
            parse_recipients(self.age_recipients)  # a bad key stops the run before anything is backed up

    @property
    def encrypting(self) -> bool:
        return bool(self.age_recipients)

    @property
    def db_file(self) -> Path:
        """The live SQLite database file."""
        return self.sqlite_path or self.data_dir / DB_NAME

    @property
    def private_dir(self) -> Path:
        """Where the site people's private files live (`services/app_users/private_files.py` writes `app_private/<workspace>/<file>`)."""
        return self.data_dir / PRIVATE_DIR_NAME

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> BackupSettings:
        """BACKUP_DATA_DIR (default `/app/data`), BACKUP_DB_ENGINE (default: the engine ``resolve_engine`` finds in the
        environment, so DB_ENGINE, else Postgres when POSTGRES_SERVER is set, else `sqlite`), DB_SQLITE_PATH,
        BACKUP_PREFIX (else BACKUP_S3_PREFIX, so the old script's environment carries over),
        BACKUP_KEEP_HOURLY / _DAILY / _WEEKLY, STORAGE_PROVIDER + STORAGE_LOCAL_ROOT (where assets are
        read from), BACKUP_ASSET_PROVIDERS (comma-separated providers mirrored as well: an admin can send
        new uploads to another provider than STORAGE_PROVIDER, which this job can't see),
        POSTGRES_SERVER / _PORT / _USER / _PASSWORD / _DB."""
        env = dict(os.environ if env is None else env)
        data_dir = Path(env.get("BACKUP_DATA_DIR") or "/app/data")
        return cls(
            data_dir=data_dir,
            engine=(env.get("BACKUP_DB_ENGINE") or resolve_engine(env)).lower(),
            prefix=normalize_prefix(env.get("BACKUP_PREFIX") or env.get("BACKUP_S3_PREFIX")),
            retention=Retention.from_env(env),
            asset_provider=env.get("STORAGE_PROVIDER") or "local",
            assets_root=Path(env["STORAGE_LOCAL_ROOT"]) if env.get("STORAGE_LOCAL_ROOT") else data_dir / "assets",
            extra_asset_providers=tuple(p.strip() for p in (env.get("BACKUP_ASSET_PROVIDERS") or "").split(",") if p.strip()),
            pg_env=pg_env_from(env),
            sqlite_path=Path(env["DB_SQLITE_PATH"]) if env.get("DB_SQLITE_PATH") else None,
            private_files=(env.get("BACKUP_PRIVATE_FILES") or "").strip().lower() not in ("0", "false", "no", "off"),
            age_recipients=tuple(r.strip() for r in re.split(r"[,\s]+", env.get("BACKUP_AGE_RECIPIENTS") or "") if r.strip()),
        )


def pg_env_from(env: Mapping[str, str]) -> dict[str, str]:
    """The libpq variables (PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE) from Marvin's POSTGRES_*."""
    return {
        pg: env[app]
        for pg, app in (
            ("PGHOST", "POSTGRES_SERVER"),
            ("PGPORT", "POSTGRES_PORT"),
            ("PGUSER", "POSTGRES_USER"),
            ("PGPASSWORD", "POSTGRES_PASSWORD"),
            ("PGDATABASE", "POSTGRES_DB"),
        )
        if env.get(app)
    }


class PrefixedTarget(BackupTarget):
    """Another target with ``prefix`` (e.g. `dev/`) prepended to every key on the way out and stripped on
    the way back, so naming, retention and the asset diff work in keys relative to it and an
    environment under a prefix never sees (or prunes) another's objects."""

    def __init__(self, inner: BackupTarget, prefix: str) -> None:
        self.inner, self.prefix = inner, prefix
        self.slug = inner.slug

    def put_file(self, key, path, metadata=None, content_type=None):
        self.inner.put_file(self.prefix + key, path, metadata, content_type)

    def get(self, key, dest):
        return self.inner.get(self.prefix + key, dest)

    def list(self, prefix):
        n = len(self.prefix)
        return {k[n:]: TargetObject(k[n:], o.size, o.digest, o.algorithm, o.metadata) for k, o in self.inner.list(self.prefix + prefix).items()}

    def delete(self, keys):
        self.inner.delete([self.prefix + k for k in keys])

    def head(self, key):
        obj = self.inner.head(self.prefix + key)
        return None if obj is None else TargetObject(key, obj.size, obj.digest, obj.algorithm, obj.metadata)

    def describe(self) -> str:
        return f"{self.inner.describe()} (prefix {self.prefix})"


def open_target(slug: str, env: Mapping[str, Any] | None = None, prefix: str = "") -> BackupTarget:
    """The backup target of type ``slug`` (built-in ``local``, or an installed plugin's), built from the
    settings it declares, read from ``env``. Raises ``StorageConfigError``."""
    from marvin.services.storage import registry

    target_cls = registry.get_plugin(slug, needs="target").target
    try:
        target = target_cls.from_config(read_config(target_cls.settings, os.environ if env is None else env))
    except StorageConfigError as e:
        raise StorageConfigError(f"backup target {slug!r}: {e}") from e
    return PrefixedTarget(target, prefix) if prefix else target


def open_asset_source(settings: BackupSettings, env: Mapping[str, Any] | None = None, slug: str | None = None) -> StorageProvider | None:
    """The storage provider assets are read from (``slug``, default STORAGE_PROVIDER), or None for
    local when its assets directory doesn't exist yet (nothing uploaded; the engine never creates it)."""
    slug = slug or settings.asset_provider
    if slug == "local":
        from marvin.services.storage.local_provider import LocalStorageProvider

        root = settings.assets_root or settings.data_dir / "assets"
        return LocalStorageProvider(root=root) if root.is_dir() else None
    from marvin.services.storage import registry

    provider_cls = registry.get_plugin(slug, needs="provider").provider
    return provider_cls.from_config(read_config(provider_cls.settings, os.environ if env is None else env))


def asset_provider_slugs(settings: BackupSettings) -> list[str]:
    """Every provider the mirror reads, in order: local (built in: rows can live there whatever new
    uploads use), STORAGE_PROVIDER, then BACKUP_ASSET_PROVIDERS."""
    return list(dict.fromkeys(["local", settings.asset_provider, *settings.extra_asset_providers]))


def open_asset_sources(settings: BackupSettings, env: Mapping[str, Any] | None = None) -> tuple[list[StorageProvider], list[str]]:
    """(the providers to mirror assets from, why any of them couldn't be opened). A provider that
    can't be opened fails the asset step only: the database and config backups still run."""
    sources: list[StorageProvider] = []
    problems: list[str] = []
    for slug in asset_provider_slugs(settings):
        try:
            source = open_asset_source(settings, env, slug)
        except Exception as exc:  # StorageConfigError, or a plugin failing to build its client
            problems.append(f"assets from {slug}: {exc}")
            log.error("assets from %s: %s", slug, exc)
            continue
        if source is not None:
            sources.append(source)
    return sources, problems


# --------------------------------------------------------------------------------------------------
# Hashing, SQLite and archives
# --------------------------------------------------------------------------------------------------


def explain(exc: BaseException):
    """A plain explanation of a storage error, e.g. "the key is invalid or revoked … (InvalidAccessKeyId)"."""
    from marvin.services.storage.healthcheck import explain as _explain

    return _explain(exc)


def file_digest(path: Path, algorithm: str = "sha256") -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def check_integrity(path: Path) -> None:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"integrity_check could not read {path.name}: {exc}") from exc
    finally:
        conn.close()
    if rows != [("ok",)]:
        raise BackupError(f"integrity_check failed on {path.name}: {[r[0] for r in rows[:5]]}")


def snapshot_sqlite(src: Path, dest: Path) -> None:
    """Copy a live SQLite database with the online backup API, then verify the copy.

    The source is opened read-only and one backup step copies every page under a single read
    transaction, so the copy is a consistent snapshot even while the backend writes (WAL mode lets
    writers carry on meanwhile). The copy is switched to rollback-journal mode so it is one
    self-contained file; the app turns WAL back on when it opens a restored file.
    """
    if not src.is_file():
        raise BackupError(f"database not found: {src}")
    source = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True, timeout=60)
    target = sqlite3.connect(dest)
    try:
        source.backup(target)
        target.execute("PRAGMA journal_mode=DELETE")
    finally:
        target.close()
        source.close()
    check_integrity(dest)


def gzip_file(src: Path, dest: Path) -> None:
    with src.open("rb") as fin, gzip.open(dest, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout, CHUNK)


def gunzip_file(src: Path, dest: Path) -> None:
    with gzip.open(src, "rb") as fin, dest.open("wb") as fout:
        shutil.copyfileobj(fin, fout, CHUNK)


def build_config_archive(data_dir: Path, dest: Path) -> list[str]:
    """Tar the config files that exist; return the names archived."""
    names: list[str] = []
    with tarfile.open(dest, "w:gz") as tar:
        for name in CONFIG_FILES:
            if (data_dir / name).is_file():
                tar.add(data_dir / name, arcname=name)
                names.append(name)
        for name in CONFIG_DIRS:
            if (data_dir / name).is_dir():
                tar.add(data_dir / name, arcname=name)
                names.append(f"{name}/")
    return names


# --------------------------------------------------------------------------------------------------
# Backup
# --------------------------------------------------------------------------------------------------


# --------------------------------------------------------------------------------------------------
# age encryption
# --------------------------------------------------------------------------------------------------


def _pyrage():
    try:
        import pyrage
    except ImportError as exc:  # the image ships it; a bare checkout may not
        raise BackupError("age encryption needs the pyrage package (pip install pyrage)") from exc
    return pyrage


def parse_recipients(recipients: Sequence[str]) -> list:
    """The age public keys (`age1...`) as pyrage recipients; a key that does not parse is an error naming how it starts, never the rest."""
    pyrage = _pyrage()
    parsed = []
    for text in recipients:
        try:
            parsed.append(pyrage.x25519.Recipient.from_str(text))
        except pyrage.RecipientError as exc:
            raise BackupError(f"BACKUP_AGE_RECIPIENTS: {text[:12]}... is not an age public key (it starts age1)") from exc
    if not parsed:
        raise BackupError("BACKUP_AGE_RECIPIENTS: no age public key given")
    return parsed


def load_identities(path: Path) -> list:
    """The age identities (private keys) in a file written by `age-keygen`; comment lines and blanks are skipped."""
    pyrage = _pyrage()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise BackupError(f"cannot read the age identity file {path}: {exc.strerror or exc}") from exc
    identities = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            identities.append(pyrage.x25519.Identity.from_str(line))
        except pyrage.IdentityError as exc:
            raise BackupError(f"{path}: a line is not an age identity (AGE-SECRET-KEY-1...)") from exc
    if not identities:
        raise BackupError(f"{path}: no age identity found")
    return identities


def encrypt_file(settings: BackupSettings, src: Path, dest: Path) -> Path:
    """Encrypt `src` to `dest` for the settings' recipients. Raises BackupError on any failure and leaves no `dest`: callers upload
    nothing for the object then (fail closed)."""
    pyrage = _pyrage()
    try:
        pyrage.encrypt_file(str(src), str(dest), parse_recipients(settings.age_recipients))
    except BackupError:
        dest.unlink(missing_ok=True)
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise BackupError(f"age encryption failed ({type(exc).__name__}): not uploaded") from exc
    return dest


def decrypt_file(src: Path, dest: Path, identities: Sequence) -> Path:
    pyrage = _pyrage()
    try:
        pyrage.decrypt_file(str(src), str(dest), list(identities))
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise BackupError(f"cannot decrypt {src.name}: the identity does not open it, or it is damaged ({type(exc).__name__})") from exc
    return dest


def check_encryption(settings: BackupSettings, identity_file: Path | None = None) -> tuple[bool, list[str]]:
    """The `test` command's check of the encryption setup: (ok, lines to print). Encrypts a small file to the recipients and, when an identity
    file is given, decrypts it back and compares. With no recipients configured it says so (that is not a failure)."""
    if not settings.encrypting:
        return True, ["encryption: off (BACKUP_AGE_RECIPIENTS is not set; this target's backups are stored unencrypted)"]
    lines = [f"encryption: age, {len(settings.age_recipients)} recipient(s)"]
    with tempfile.TemporaryDirectory(prefix="marvin-agecheck-") as tmp:
        plain, cipher, back = (Path(tmp) / name for name in ("plain", "plain.age", "back"))
        payload = os.urandom(64)
        plain.write_bytes(payload)
        try:
            encrypt_file(settings, plain, cipher)
        except BackupError as exc:
            return False, [*lines, f"  encrypt: FAILED ({exc})"]
        lines.append("  encrypt: ok")
        if identity_file is None:
            lines.append("  round trip: not tried (give --identity FILE to decrypt it back)")
            return True, lines
        try:
            decrypt_file(cipher, back, load_identities(identity_file))
        except BackupError as exc:
            return False, [*lines, f"  round trip: FAILED ({exc})"]
        if back.read_bytes() != payload:
            return False, [*lines, "  round trip: FAILED (the decrypted bytes differ)"]
        lines.append("  round trip: ok (the identity opens what the recipients encrypt)")
    return True, lines


def _for_upload(settings: BackupSettings, path: Path, work: Path) -> tuple[Path, str, dict[str, str]]:
    """What to upload for `path`: (the file, the suffix its key takes, extra metadata). With encryption on that is the ciphertext in
    `work`, `.age`, and the plaintext's sha256; with it off, the file itself."""
    if not settings.encrypting:
        return path, "", {}
    out = encrypt_file(settings, path, work / (path.name + AGE_SUFFIX))
    return out, AGE_SUFFIX, {META_ENCRYPTION: "age", META_PLAIN_SHA256: file_digest(path)}


@dataclass
class Report:
    target: str = ""
    db_key: str | None = None
    db_bytes: int = 0
    db_gz_bytes: int = 0
    config_key: str | None = None
    config_files: list[str] = field(default_factory=list)
    assets_uploaded: int = 0
    assets_uploaded_bytes: int = 0
    assets_unchanged: int = 0
    private_uploaded: int = 0
    private_uploaded_bytes: int = 0
    private_unchanged: int = 0
    private_removed: int = 0
    encrypted: bool = False
    bundles_uploaded: int = 0
    bundles_uploaded_bytes: int = 0
    pruned: int = 0
    failures: list[str] = field(default_factory=list)

    def summary(self, seconds: float, dry_run: bool) -> str:
        status = "FAILED" if self.failures else "ok"
        verb = "would upload" if dry_run else "uploaded"
        if not self.db_key:
            db = "db not backed up"
        elif self.db_gz_bytes:
            db = f"db {_mb(self.db_bytes)} -> {_mb(self.db_gz_bytes)} gz ({self.db_key})"
        else:
            db = f"db {_mb(self.db_bytes)} ({self.db_key})"
        config = f"config {len(self.config_files)} item(s)" if self.config_key else "config not backed up"
        assets = f"assets {self.assets_uploaded} {verb} ({_mb(self.assets_uploaded_bytes)}), {self.assets_unchanged} unchanged"
        parts = [db, config, assets]
        if self.encrypted:
            parts.append("encrypted (age)")
        if self.private_uploaded or self.private_unchanged or self.private_removed:
            private = f"private files {self.private_uploaded} {verb} ({_mb(self.private_uploaded_bytes)}), {self.private_unchanged} unchanged"
            parts.append(private + (f", {self.private_removed} removed" if self.private_removed else ""))
        if self.bundles_uploaded:
            parts.append(f"bundles {self.bundles_uploaded} {verb} ({_mb(self.bundles_uploaded_bytes)})")
        parts += [f"pruned {self.pruned}", f"{seconds:.1f}s"]
        if dry_run:
            parts.insert(0, "DRY RUN")
        if self.failures:
            parts.append(f"{len(self.failures)} failure(s): " + "; ".join(self.failures[:5]))
        return f"backup[{self.target}] {status}: " + ", ".join(parts)


def _mb(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB"


def backup_database(settings: BackupSettings, target: BackupTarget, now: datetime, work: Path, report: Report, dry_run: bool) -> None:
    """Back up the database for the configured engine. The engine seam lives here."""
    if settings.engine == "sqlite":
        backup_sqlite(settings, target, now, work, report, dry_run)
    elif settings.engine == "postgres":
        backup_postgres(settings, target, now, work, report, dry_run)
    else:
        raise BackupError(f"unknown DB engine {settings.engine!r}")


def backup_sqlite(settings: BackupSettings, target: BackupTarget, now: datetime, work: Path, report: Report, dry_run: bool) -> None:
    snapshot = work / DB_NAME
    snapshot_sqlite(settings.db_file, snapshot)  # raises before anything is uploaded
    packed = work / f"{DB_NAME}.gz"
    gzip_file(snapshot, packed)
    key = db_key(now)
    meta = {META_DB_SHA256: file_digest(snapshot)}
    if not dry_run:
        upload, suffix, extra = _for_upload(settings, packed, work)  # raises when encryption fails: nothing is uploaded
        key += suffix
        target.put_file(
            key, upload, {META_SHA256: file_digest(upload), **meta, **extra}, "application/gzip" if not suffix else "application/octet-stream"
        )
    elif settings.encrypting:
        key += AGE_SUFFIX
    report.db_key, report.db_bytes, report.db_gz_bytes = key, snapshot.stat().st_size, packed.stat().st_size
    log.info("database: %s (%s, gz %s)", key, _mb(report.db_bytes), _mb(report.db_gz_bytes))


def _run_pg(args: list[str], settings: BackupSettings, what: str) -> subprocess.CompletedProcess:
    """Run a libpq client with the connection in its environment (never argv: /proc/<pid>/cmdline is
    world-readable). stderr is surfaced on failure; it never carries the password."""
    missing = [k for k in ("PGHOST", "PGUSER", "PGDATABASE") if not settings.pg_env.get(k)]
    if missing:
        raise BackupError(f"{what}: POSTGRES_SERVER/POSTGRES_USER/POSTGRES_DB not set")
    env = {**os.environ, **settings.pg_env}
    try:
        result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=PG_DUMP_TIMEOUT, check=False)
    except FileNotFoundError as exc:
        raise BackupError(f"{what}: {args[0]} not found (the backend image needs postgresql-client)") from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"{what}: timed out after {PG_DUMP_TIMEOUT}s") from exc
    if result.returncode != 0:
        raise BackupError(f"{what} failed ({result.returncode}): {result.stderr.strip()[-500:]}")
    return result


def dump_postgres(settings: BackupSettings, dest: Path) -> int:
    """pg_dump the database to `dest` (custom format: compressed, selective restore with pg_restore)
    and prove the archive reads back; returns its number of table-data entries."""
    _run_pg(["pg_dump", "--format=custom", "--no-owner", "--no-privileges", f"--file={dest}"], settings, "pg_dump")
    listing = _run_pg(["pg_restore", "--list", str(dest)], settings, "pg_restore --list").stdout
    tables = sum(1 for line in listing.splitlines() if " TABLE DATA " in line)
    if tables == 0:
        raise BackupError("pg_dump produced an archive with no table data")
    return tables


def backup_postgres(settings: BackupSettings, target: BackupTarget, now: datetime, work: Path, report: Report, dry_run: bool) -> None:
    dump = work / PG_DUMP_NAME
    tables = dump_postgres(settings, dump)  # raises before anything is uploaded
    key = pg_key(now)
    if not dry_run:
        upload, suffix, extra = _for_upload(settings, dump, work)
        key += suffix
        target.put_file(key, upload, {META_SHA256: file_digest(upload), **extra}, "application/octet-stream")
    elif settings.encrypting:
        key += AGE_SUFFIX
    report.db_key, report.db_bytes = key, dump.stat().st_size
    log.info("database: %s (pg_dump, %d tables, %s)", key, tables, _mb(report.db_bytes))


def backup_config(settings: BackupSettings, target: BackupTarget, now: datetime, work: Path, report: Report, dry_run: bool) -> None:
    archive = work / "config.tar.gz"
    names = build_config_archive(settings.data_dir, archive)
    if ".secret" not in names:
        log.warning("config: %s/.secret not found; a restore of this backup cannot decrypt stored secrets", settings.data_dir)
    if not names:
        raise BackupError("config: none of .secret, scheduler_state.json, templates/ found")
    key = config_key(now)
    if not dry_run:
        upload, suffix, extra = _for_upload(settings, archive, work)
        key += suffix
        target.put_file(key, upload, {META_SHA256: file_digest(upload), **extra}, "application/gzip" if not suffix else "application/octet-stream")
    elif settings.encrypting:
        key += AGE_SUFFIX
    report.config_key, report.config_files = key, names
    log.info("config: %s (%s)", key, ", ".join(names))


def asset_check(target: BackupTarget, env: Mapping[str, str] | None = None) -> str:
    """How an asset the target already has is checked: ``size`` (compare it with the source: one request per asset, per run) or
    ``presence`` (having the key is enough). Asset keys carry a UUID, so a file changed under the same key is the exception; a remote
    target that runs hourly (an S3 bucket) skips the per-asset request, which at a thousand assets was most of the run and the one
    place a throttled request failed it. A local target (the nightly one) keeps the size check. ``BACKUP_ASSET_CHECK`` overrides it."""
    value = ((os.environ if env is None else env).get("BACKUP_ASSET_CHECK") or "").strip().lower()
    if value in ("size", "presence"):
        return value
    return "size" if target.slug == "local" else "presence"


def asset_needs_copy(source: StorageProvider, key: str, remote: TargetObject | None, check: str = "size") -> bool:
    """Copy when the target lacks the asset, and with ``check="size"`` also when the size differs, or both sides can name a digest in the
    same algorithm and they differ. A target digest that isn't a content hash (an S3 multipart ETag),
    or a provider that can't hash without downloading, leaves the size as the test: asset keys carry a
    UUID, so a changed file under the same key is the exception."""
    if remote is None:
        return True
    if check == "presence":
        return False
    meta = source.get_metadata(key)
    if meta.size != remote.size:
        return True
    if not remote.algorithm or not remote.digest:
        return False
    if meta.checksum and meta.checksum_algorithm == remote.algorithm:
        ours = meta.checksum
    else:
        ours = source.checksum(key, remote.algorithm)
    return ours is not None and ours != remote.digest


type AssetSources = StorageProvider | Sequence[StorageProvider] | None


def _sources(source: AssetSources) -> list[StorageProvider]:
    if source is None:
        return []
    return [s for s in source if s is not None] if isinstance(source, Sequence) else [source]


def backup_assets(source: AssetSources, target: BackupTarget, report: Report, dry_run: bool, work: Path) -> None:
    """Mirror every key of every source (a key held by several, e.g. mid-move between providers, is
    copied once, from the first: the same key holds the same bytes on each)."""
    sources = _sources(source)
    if not sources:
        log.info("assets: no assets directory yet, nothing to mirror")
        return
    remote = target.list(ASSETS_PREFIX)
    check = asset_check(target)
    staged = work / "asset"
    seen: set[str] = set()
    for source, key in ((s, k) for s in sources for k in s.iter_keys("")):
        if key in seen:
            continue
        seen.add(key)
        tkey = asset_key(key)
        try:
            retrying(partial(_mirror_asset, source, key, tkey, remote.get(tkey), target, report, dry_run, staged, check), what=f"asset {key}")
        except FileNotFoundError:
            # Listed, then deleted before its turn (a run takes minutes; someone deleted an asset meanwhile).
            # Nothing is lost — the asset is gone — so it isn't a failure; the target's copy is kept, as always.
            log.info("asset %s: deleted since the listing, skipped", key)
        except Exception as exc:  # one unreadable file must not stop the rest of the mirror
            report.failures.append(f"asset {key}: {explain(exc).code or type(exc).__name__}")
            log.error("asset %s: %s", key, exc)
        finally:
            staged.unlink(missing_ok=True)


def _mirror_asset(
    source: StorageProvider,
    key: str,
    tkey: str,
    remote: TargetObject | None,
    target: BackupTarget,
    report: Report,
    dry_run: bool,
    staged: Path,
    check: str = "size",
) -> None:
    """Copy one asset if the target lacks it or has a different one. Counts only once it has succeeded, so a retry never counts twice."""
    if not asset_needs_copy(source, key, remote, check):
        report.assets_unchanged += 1
        return
    if dry_run:
        size = source.get_metadata(key).size
    else:
        with source.get(key) as fh, staged.open("wb") as out:
            shutil.copyfileobj(fh, out, CHUNK)
        target.put_file(tkey, staged)
        size = staged.stat().st_size
    report.assets_uploaded += 1
    report.assets_uploaded_bytes += size


def known_private_files(settings: BackupSettings) -> set[str] | None:
    """The ids (dashes and case ignored) of the private files Marvin's database still has a row for, or None when it cannot be read:
    the mirror is then not thinned this run. A person's file whose row is gone was deleted on purpose (a deleted file, account or
    workspace), and its copy must not outlive it on the target."""
    try:
        if settings.engine == POSTGRES:
            out = _run_pg(["psql", "--no-psqlrc", "--tuples-only", "--no-align", "--command", "SELECT id FROM app_files"], settings, "private files")
            return {line.strip().replace("-", "").lower() for line in out.stdout.splitlines() if line.strip()}
        connection = sqlite3.connect(f"{settings.db_file.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
        try:
            return {str(row[0]).replace("-", "").lower() for row in connection.execute("SELECT id FROM app_files")}
        finally:
            connection.close()
    except Exception as exc:  # no table yet, a locked or missing database, psql absent: copying still goes on
        log.warning("private files: could not read which ones the database knows (%s); the mirror is not thinned", exc)
        return None


def _local_private_files(settings: BackupSettings):
    """(workspace id, file id, path) of every finished private file on disk (an upload still arriving is a `.part` beside it)."""
    base = settings.private_dir
    if not base.is_dir():
        return
    for folder in sorted(base.iterdir()):
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.is_file() and not path.name.endswith(".part"):
                yield folder.name, path.name, path


def _private_file_id(key: str) -> str | None:
    """The file id of a `private/<workspace>/<file>` key, None for any other shape (not ours to touch)."""
    parts = unsealed(key)[len(PRIVATE_PREFIX) :].split("/")
    return parts[1].replace("-", "").lower() if len(parts) == 2 and all(parts) else None


@contextmanager
def _work_dir(work: Path | None):
    """The run's scratch folder, or a throwaway one when a step is called on its own (as the tests do)."""
    if work is not None:
        yield work
        return
    with tempfile.TemporaryDirectory(prefix="marvin-backup-") as tmp:
        yield Path(tmp)


def backup_private_files(settings: BackupSettings, target: BackupTarget, report: Report, dry_run: bool, work: Path | None = None) -> None:
    """Mirror the site people's private files (`DATA_DIR/app_private`) to the backup target under ``private/<workspace>/<file>``: never to
    the workspace's public asset storage. A file is written once under its own random id, so having the key is enough (the age check
    below is the same). With encryption on each is stored as ``<key>.age`` and a plaintext copy an earlier run left is removed.
    Copies of files the database no longer has a row for are removed, so a deleted person's file does not outlive the deletion here;
    a missing or empty folder never removes anything. ``BACKUP_PRIVATE_FILES=false`` turns the whole step off."""
    if not settings.private_files:
        log.info("private files: BACKUP_PRIVATE_FILES is off, not mirrored")
        return
    known = known_private_files(settings)  # before the listing: a file mirrored from here on is not in `remote`, so it cannot be thinned
    remote = target.list(PRIVATE_PREFIX)
    check = "presence" if settings.encrypting else asset_check(target)  # the ciphertext's size is not the file's
    with _work_dir(work) as scratch:
        for workspace_id, file_id, path in _local_private_files(settings):
            key = private_key(workspace_id, file_id, encrypted=settings.encrypting)
            leftover = private_key(workspace_id, file_id) if settings.encrypting and private_key(workspace_id, file_id) in remote else None
            try:
                retrying(
                    partial(_mirror_private, settings, path, key, leftover, remote.get(key), target, report, dry_run, check, scratch),
                    what=f"private file {file_id}",
                )
            except FileNotFoundError:
                log.info("private file %s: deleted since the listing, skipped", file_id)
            except Exception as exc:  # one unreadable file must not stop the rest
                report.failures.append(f"private file {file_id}: {explain(exc).code or type(exc).__name__}")
                log.error("private file %s: %s", file_id, exc)
    if known is None:
        return
    stale = [key for key in remote if (file_id := _private_file_id(key)) is not None and file_id not in known]
    if stale:
        if not dry_run:
            target.delete(stale)
        report.private_removed += len(stale)


def _mirror_private(
    settings: BackupSettings,
    path: Path,
    key: str,
    leftover: str | None,
    remote: TargetObject | None,
    target: BackupTarget,
    report: Report,
    dry_run: bool,
    check: str,
    scratch: Path,
) -> None:
    """Copy one private file if the target lacks it (or, with ``check="size"``, has another size). Counts only once it has gone.
    With encryption on the target's copy is the ciphertext, and a plaintext copy of the same file left from before is removed."""
    size = path.stat().st_size
    if remote is not None and (check == "presence" or remote.size == size):
        report.private_unchanged += 1
        if leftover and not dry_run:
            target.delete([leftover])
        return
    if not dry_run:
        upload, _, extra = _for_upload(settings, path, scratch)  # raises when encryption fails: nothing is uploaded
        try:
            target.put_file(key, upload, {META_SHA256: file_digest(upload), **extra} if extra else None)
        finally:
            if upload != path:
                upload.unlink(missing_ok=True)
        if leftover:
            target.delete([leftover])
    report.private_uploaded += 1
    report.private_uploaded_bytes += size


def is_transient(exc: BaseException) -> bool:
    """The service said "not now" (throttled, or briefly unavailable), as opposed to "no" (missing, forbidden, bad key)."""
    return explain(exc).code in TRANSIENT_CODES


def retrying(operation, *, what: str, attempts: int | None = None, delay: float | None = None):
    """Run `operation`, trying again with a growing pause when it fails in a way that is worth another go. Anything else raises at once."""
    attempts, delay = attempts or ASSET_ATTEMPTS, ASSET_RETRY_SECONDS if delay is None else delay
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:
            if attempt == attempts or not is_transient(exc):
                raise
            pause = delay * 2 ** (attempt - 1)
            log.warning("%s: %s, trying again in %.0f s (%d of %d)", what, explain(exc).code, pause, attempt, attempts)
            time.sleep(pause)


BUNDLES_DIR = "backups"  # under DATA_DIR, where the Backups feature writes workspace bundles


def backup_bundles(settings: BackupSettings, target: BackupTarget, report: Report, dry_run: bool, work: Path | None = None) -> None:
    """Copy each workspace bundle the target lacks (a bundle's name is unique, so presence is enough), then
    keep the newest `retention.bundles` per workspace. Bundles are written and thinned locally by the
    backend; the target keeps a longer history. With encryption on each is stored as ``<name>.zip.age``,
    and a plaintext copy an earlier run left is removed."""
    keep = settings.retention.bundles
    folder = settings.data_dir / BUNDLES_DIR
    if not keep or not folder.is_dir():
        return
    remote = target.list(BUNDLES_PREFIX)
    with _work_dir(work) as scratch:
        for path in sorted([*folder.glob("*.zip"), *folder.glob(f"*.zip{AGE_SUFFIX}")]):
            plain = bundle_key(path.name)
            if plain is None:
                continue
            # A `.zip.age` is a bundle its workspace already encrypted to its own keys: copied as it is, never encrypted a second time.
            own_sealed = is_sealed(path.name)
            key = sealed(plain) if settings.encrypting and not own_sealed else plain
            if key not in remote:
                if not dry_run:
                    upload, _, extra = (path, "", {META_ENCRYPTION: "age"}) if own_sealed else _for_upload(settings, path, scratch)
                    try:
                        target.put_file(
                            key,
                            upload,
                            {META_SHA256: file_digest(upload), **extra},
                            "application/zip" if upload == path and not own_sealed else "application/octet-stream",
                        )
                    finally:
                        if upload != path:
                            upload.unlink(missing_ok=True)
                report.bundles_uploaded += 1
                report.bundles_uploaded_bytes += path.stat().st_size
                remote[key] = TargetObject(key=key, size=path.stat().st_size)
                log.info("bundle: %s", key)
            if settings.encrypting and not own_sealed and plain in remote:  # the plaintext copy of what is now encrypted
                if not dry_run:
                    target.delete([plain])
                    del remote[plain]
                log.info("bundle: removed the plaintext copy %s", plain)
    prune_bundles(target, keep, report, dry_run, listing=remote)


def prune_bundles(target: BackupTarget, keep: int, report: Report, dry_run: bool, listing: Mapping[str, Any] | None = None) -> list[str]:
    expired = expired_bundles(listing if listing is not None else target.list(BUNDLES_PREFIX), keep)
    for key in expired:
        log.info("prune: %s%s", key, " (dry run)" if dry_run else "")
    if expired and not dry_run:
        target.delete(expired)
    report.pruned += len(expired)
    return expired


def prune(target: BackupTarget, prefix: str, retention: Retention, report: Report, dry_run: bool) -> list[str]:
    expired = select_expired(target.list(prefix), retention, prefix)
    for key in expired:
        log.info("prune: %s%s", key, " (dry run)" if dry_run else "")
    if expired and not dry_run:
        target.delete(expired)
    report.pruned += len(expired)
    return expired


def run_backup(
    settings: BackupSettings,
    target: BackupTarget,
    source: AssetSources,
    dry_run: bool = False,
    now: datetime | None = None,
    name: str = "",
) -> Report:
    """Run every step; a failed step is recorded and the rest still run. A family is pruned only when
    this run's upload to it succeeded, so failing backups never thin out the good ones."""
    now = now or datetime.now(UTC)
    report = Report(target=name or target.slug or "target", encrypted=settings.encrypting)
    with tempfile.TemporaryDirectory(prefix="marvin-backup-") as tmp:
        work = Path(tmp)
        for step_name, step, prefix in (
            ("database", lambda: backup_database(settings, target, now, work, report, dry_run), db_prefix(settings.engine)),
            ("config", lambda: backup_config(settings, target, now, work, report, dry_run), CONFIG_PREFIX),
        ):
            try:
                step()
                prune(target, prefix, settings.retention, report, dry_run)
            except Exception as exc:
                report.failures.append(f"{step_name}: {explain(exc)}")
                log.error("%s: %s", step_name, exc)
        try:
            backup_assets(source, target, report, dry_run, work)
        except Exception as exc:
            report.failures.append(f"assets: {explain(exc)}")
            log.error("assets: %s", exc)
        try:
            backup_private_files(settings, target, report, dry_run, work)
        except Exception as exc:
            report.failures.append(f"private files: {explain(exc)}")
            log.error("private files: %s", exc)
        try:
            backup_bundles(settings, target, report, dry_run, work)
        except Exception as exc:  # pruning happens inside, only after every copy succeeded
            report.failures.append(f"bundles: {explain(exc)}")
            log.error("bundles: %s", exc)
    return report


def run_prune(settings: BackupSettings, target: BackupTarget, dry_run: bool = False) -> Report:
    """Apply the retention to every family without backing anything up."""
    report = Report(target=target.slug)
    for prefix in (DB_PREFIX, PG_PREFIX, CONFIG_PREFIX):
        prune(target, prefix, settings.retention, report, dry_run)
    if settings.retention.bundles:
        prune_bundles(target, settings.retention.bundles, report, dry_run)
    return report


def list_backups(target: BackupTarget) -> list[TargetObject]:
    """The database and config backups in a target, oldest first per family, then the workspace bundles."""
    found: list[TargetObject] = []
    for prefix in (DB_PREFIX, PG_PREFIX, CONFIG_PREFIX):
        found += [o for k, o in sorted(target.list(prefix).items()) if key_timestamp(k) is not None]
    bundles = target.list(BUNDLES_PREFIX)
    return found + [o for k, o in sorted(bundles.items()) if bundle_key(k.rsplit("/", 1)[-1]) == k]


# --------------------------------------------------------------------------------------------------
# Restore
# --------------------------------------------------------------------------------------------------


def latest_key(target: BackupTarget, prefix: str) -> str:
    stamped = [k for k in target.list(prefix) if key_timestamp(k) is not None]
    if not stamped:
        raise BackupError(f"no backups under {prefix}")
    return max(stamped, key=lambda k: key_timestamp(k))  # type: ignore[arg-type, return-value]


def _verify_sha(path: Path, expected: str | None, what: str) -> None:
    if not expected:
        raise BackupError(f"{what}: no sha256 in object metadata; refusing to trust it")
    if file_digest(path) != expected:
        raise BackupError(f"{what}: sha256 mismatch (corrupt download or object)")


def _download(target: BackupTarget, key: str, dest: Path, identities: Sequence | None) -> dict[str, str]:
    """Fetch `key` into `dest`, checked against its sha256; an age-encrypted object (`.age`) is decrypted into `dest` with the identities
    and its plaintext sha256 checked too. Without the identity it says what to give, and nothing is written to `dest`."""
    if not is_sealed(key):
        meta = target.get(key, dest)
        _verify_sha(dest, meta.get(META_SHA256), key)
        return meta
    if not identities:
        raise BackupError(f"{key} is encrypted with age: give the identity file (restore --identity FILE, or BACKUP_AGE_IDENTITY)")
    cipher = dest.with_name(dest.name + AGE_SUFFIX)
    try:
        meta = target.get(key, cipher)
        _verify_sha(cipher, meta.get(META_SHA256), key)
        decrypt_file(cipher, dest, identities)
        if meta.get(META_PLAIN_SHA256):
            _verify_sha(dest, meta[META_PLAIN_SHA256], f"{key} (decrypted)")
    except BackupError:
        dest.unlink(missing_ok=True)
        raise
    finally:
        cipher.unlink(missing_ok=True)
    return meta


def _move_aside(path: Path, suffix: str) -> None:
    if path.exists():
        aside = path.with_name(f"{path.name}.pre-restore-{suffix}")
        path.rename(aside)
        log.info("moved existing %s to %s", path.name, aside.name)


def restore_database(target: BackupTarget, key: str, into: Path, suffix: str, identities: Sequence | None = None) -> Path:
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=into) as tmp:
        packed = Path(tmp) / "db.gz"
        meta = _download(target, key, packed, identities)
        staged = Path(tmp) / DB_NAME
        gunzip_file(packed, staged)
        _verify_sha(staged, meta.get(META_DB_SHA256), f"{key} (uncompressed)")
        check_integrity(staged)
        # A leftover -wal/-shm beside the restored file would be replayed onto it: move all three.
        for name in (DB_NAME, f"{DB_NAME}-wal", f"{DB_NAME}-shm"):
            _move_aside(into / name, suffix)
        dest = into / DB_NAME
        staged.replace(dest)
    log.info("restored %s -> %s", key, dest)
    return dest


def restore_pg_dump(target: BackupTarget, key: str, into: Path, suffix: str, identities: Sequence | None = None) -> Path:
    """Download and verify a pg_dump archive as into/marvin.dump. Loading it into a database is a
    deliberate, separate `pg_restore` (see docs/manual/postgres.md), never done here."""
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=into) as tmp:
        staged = Path(tmp) / PG_DUMP_NAME
        _download(target, key, staged, identities)
        _move_aside(into / PG_DUMP_NAME, suffix)
        dest = into / PG_DUMP_NAME
        staged.replace(dest)
    log.info("restored %s -> %s (load it with pg_restore)", key, dest)
    return dest


def restore_config(target: BackupTarget, key: str, into: Path, suffix: str, identities: Sequence | None = None) -> list[str]:
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=into) as tmp:
        archive = Path(tmp) / "config.tar.gz"
        _download(target, key, archive, identities)
        with tarfile.open(archive, "r:gz") as tar:
            tops = sorted({m.name.split("/", 1)[0] for m in tar.getmembers()})
            for top in tops:
                _move_aside(into / top, suffix)
            tar.extractall(into, filter="data")  # rejects absolute paths, `..`, links out of the directory
    if (into / ".secret").is_file():
        (into / ".secret").chmod(0o600)
    log.info("restored %s -> %s (%s)", key, into, ", ".join(tops))
    return tops


def fetch_bundle(target: BackupTarget, key: str, into: Path, identities: Sequence | None = None) -> Path:
    """Download one workspace bundle into `into`, checked against its sha256 (and decrypted when it is `.zip.age`), for Admin → Backups → Import."""
    if not key.startswith(BUNDLES_PREFIX) or bundle_key(key.rsplit("/", 1)[-1]) != key:
        raise BackupError(f"{key}: not a workspace bundle key (bundles/<workspace>/<workspace>-backup-….zip)")
    into.mkdir(parents=True, exist_ok=True)
    dest = into / unsealed(key.rsplit("/", 1)[-1])
    try:
        _download(target, key, dest, identities)
    except BackupError:
        dest.unlink(missing_ok=True)
        raise
    log.info("fetched %s -> %s", key, dest)
    return dest


def _local_matches(path: Path, obj: TargetObject) -> bool:
    if path.stat().st_size != obj.size:
        return False
    if not obj.algorithm or not obj.digest:
        return True
    return file_digest(path, obj.algorithm) == obj.digest


def restore_assets(target: BackupTarget, into: Path) -> tuple[int, int]:
    """Download assets missing or different under into/assets. Never deletes local files. Returns
    (downloaded, unchanged)."""
    assets_dir = (into / "assets").resolve()
    downloaded = unchanged = 0
    for key, obj in sorted(target.list(ASSETS_PREFIX).items()):
        dest = (assets_dir / key[len(ASSETS_PREFIX) :]).resolve()
        if not dest.is_relative_to(assets_dir) or dest == assets_dir:
            raise BackupError(f"refusing asset key outside assets/: {key}")
        if dest.is_file() and _local_matches(dest, obj):
            unchanged += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        target.get(key, part)
        part.replace(dest)
        downloaded += 1
    log.info("assets: %d downloaded, %d unchanged -> %s", downloaded, unchanged, assets_dir)
    return downloaded, unchanged


def restore_private_files(target: BackupTarget, into: Path, identities: Sequence | None = None) -> tuple[int, int]:
    """Download the private files missing or different under into/app_private (decrypting `.age` copies with the identities). Never deletes
    local files. Returns (downloaded, unchanged)."""
    private_dir = (into / PRIVATE_DIR_NAME).resolve()
    downloaded = unchanged = 0
    for key, obj in sorted(target.list(PRIVATE_PREFIX).items()):
        if _private_file_id(key) is None:
            log.warning("private files: ignoring %s (not a private/<workspace>/<file> key)", key)
            continue
        dest = (private_dir / unsealed(key)[len(PRIVATE_PREFIX) :]).resolve()
        if not dest.is_relative_to(private_dir) or dest == private_dir:
            raise BackupError(f"refusing private file key outside private/: {key}")
        # A file is written once under its own id: an existing one is the same file (the ciphertext's size is not its size).
        if dest.is_file() and (is_sealed(key) or _local_matches(dest, obj)):
            unchanged += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        try:
            _download(target, key, part, identities) if is_sealed(key) else target.get(key, part)
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
        downloaded += 1
    log.info("private files: %d downloaded, %d unchanged -> %s", downloaded, unchanged, private_dir)
    return downloaded, unchanged


def run_restore(
    target: BackupTarget,
    into: Path,
    db: str | None = None,
    config: str | None = None,
    assets: bool = True,
    private_files: bool = True,
    skip_db: bool = False,
    skip_config: bool = False,
    force: bool = False,
    engine: str = "postgres",
    identities: Sequence | None = None,
) -> None:
    """Restore into the directory `into` (a data dir layout). The database object is the newest of the
    engine's family unless `db` names one; a `postgres/` key is fetched as marvin.dump, a `sqlite/` key
    restored as marvin.db (its -wal/-shm moved aside)."""
    engine = check_engine(engine)
    into.mkdir(parents=True, exist_ok=True)
    db = None if skip_db else db or latest_key(target, db_prefix(engine))
    is_pg = bool(db and db.startswith(PG_PREFIX))
    replaces = ([] if not db else [PG_DUMP_NAME if is_pg else DB_NAME]) + ([] if skip_config else [".secret"])
    occupied = [n for n in replaces if (into / n).exists()]
    if occupied and not force:
        raise BackupError(
            f"{into} already has {', '.join(occupied)}; restore into an empty directory, or stop the "
            "backend and pass --force (existing files are moved aside as *.pre-restore-<ts>)"
        )
    # Pick the objects first, so a missing backup fails before anything in `into` changes. Each
    # object is downloaded and verified before the file it replaces is moved aside.
    config = None if skip_config else config or latest_key(target, CONFIG_PREFIX)
    suffix = stamp(datetime.now(UTC))
    if db:
        (restore_pg_dump if is_pg else restore_database)(target, db, into, suffix, identities)
    if config:
        restore_config(target, config, into, suffix, identities)
    if assets:
        restore_assets(target, into)
    if private_files:
        restore_private_files(target, into, identities)


__all__ = [
    "BackupError",
    "BackupSettings",
    "PrefixedTarget",
    "Report",
    "Retention",
    "list_backups",
    "asset_provider_slugs",
    "open_asset_source",
    "open_asset_sources",
    "open_target",
    "run_backup",
    "run_prune",
    "run_restore",
]
