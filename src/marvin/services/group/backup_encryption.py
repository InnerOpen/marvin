"""A workspace encrypting its own backup bundles to keys only it holds.

The owner pastes one or more public keys (an age key ``age1...`` or an SSH public key ``ssh-ed25519 ...``, with an optional label); every
bundle the workspace makes afterwards (Backups page, the daily scheduled bundle, a backup to its own bucket) is written as
``<name>.zip.age``, encrypted to those keys, and the plaintext zip is removed. Only public keys are stored. Marvin cannot open such a
bundle unless one of its recipients is a key Marvin holds, so a lost key is a lost backup: the owner decides whether the platform's
recovery key (``BACKUP_AGE_RECIPIENTS`` in the backend's environment, the same key the backup job encrypts to) is also a recipient.

Fails closed: if the workspace asked for encryption and it fails, no bundle is kept, never a plain one.
Changing the keys affects bundles made afterwards. Bundles already written stay as they are.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
from pathlib import Path

from sqlalchemy.orm import Session

from marvin.db.models.groups.preferences import GroupPreferencesModel
from marvin.services.backup_engine.layout import short_key

logger = logging.getLogger(__name__)

AGE_SUFFIX = ".age"
MAX_RECIPIENTS = 10
MAX_LABEL = 60
AGE_MAGIC = b"age-encryption.org/v1"
_AGE_KEY = re.compile(r"^age1[0-9a-z]{58}$")


class BackupEncryptionError(Exception):
    """Something the owner can fix or must know; the message is safe to show."""


def _pyrage():
    try:
        import pyrage
    except ImportError as exc:  # the image ships it
        raise BackupEncryptionError("Backup encryption is not available on this server (the pyrage package is missing).") from exc
    return pyrage


def kind_of(key: str) -> str | None:
    """ "age" for an age public key, "ssh" for an SSH public key, None for anything else."""
    if _AGE_KEY.match(key):
        return "age"
    if key.startswith(("ssh-ed25519 ", "ssh-rsa ")):
        return "ssh"
    return None


def fingerprint(key: str) -> str:
    """Something to compare by eye: the key's first and last characters (age), or ssh-keygen's `SHA256:...` (SSH)."""
    if kind_of(key) == "ssh":
        blob = base64.b64decode(key.split()[1] + "=" * (-len(key.split()[1]) % 4))
        return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    return short_key(key)


def parse_recipient(key: str):
    """The pyrage recipient for one public key; BackupEncryptionError says what is wrong without echoing a private key."""
    pyrage = _pyrage()
    if key.upper().startswith("AGE-SECRET-KEY-"):
        raise BackupEncryptionError("That is a private key (it starts AGE-SECRET-KEY). Paste the public key, the one that starts age1.")
    if "PRIVATE KEY" in key.upper():
        raise BackupEncryptionError("That is a private key. Paste the public key (an age1... key, or the .pub file of an SSH key).")
    kind = kind_of(key) or ("age" if key.startswith("age1") else "ssh" if key.startswith(("ssh-ed25519", "ssh-rsa")) else None)
    try:
        if kind == "age":
            return pyrage.x25519.Recipient.from_str(key)
        if kind == "ssh":
            return pyrage.ssh.Recipient.from_str(key)
    except (pyrage.RecipientError, ValueError) as exc:
        raise BackupEncryptionError(f"{key[:14]}... is not a valid {'age' if kind == 'age' else 'SSH'} public key.") from exc
    raise BackupEncryptionError(f"{key[:14]}... is not a public key age can use: paste an age1... key or an ssh-ed25519 / ssh-rsa public key.")


def clean_entries(entries: list[dict]) -> list[dict]:
    """The recipients as stored: [{key, label}], each key valid, no repeats, at most MAX_RECIPIENTS."""
    out, seen = [], set()
    for entry in entries:
        key = " ".join(str(entry.get("key", "")).split())
        if not key:
            continue
        label = " ".join(str(entry.get("label", "") or "").split())[:MAX_LABEL]
        parse_recipient(key)
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "label": label})
    if len(out) > MAX_RECIPIENTS:
        raise BackupEncryptionError(f"At most {MAX_RECIPIENTS} keys.")
    return out


def platform_recipients() -> list[str]:
    """The platform's recovery recipients: ``BACKUP_AGE_RECIPIENTS`` as the backend sees it (empty when it does not set it)."""
    return [r for r in re.split(r"[,\s]+", os.environ.get("BACKUP_AGE_RECIPIENTS") or "") if r]


def platform_key_fingerprints() -> list[dict]:
    """The platform recovery keys as the backend has them, each as {fingerprint, kind}: to show whose key it is, never the key's text."""
    out = []
    for key in platform_recipients():
        kind = kind_of(key)
        out.append({"fingerprint": fingerprint(key) if kind else f"{key[:9]}... (not a valid key)", "kind": kind})
    return out


def _row(session: Session, group_id) -> GroupPreferencesModel | None:
    return session.query(GroupPreferencesModel).filter_by(group_id=group_id).one_or_none()


def settings_of(session: Session, group_id) -> dict:
    """{recipients: [{key, label}], includePlatformKey}; includePlatformKey defaults to true."""
    row = _row(session, group_id)
    data = (row.backup_encryption_json if row else None) or {}
    return {"recipients": list(data.get("recipients") or []), "includePlatformKey": data.get("includePlatformKey", True)}


def describe(session: Session, group_id) -> dict:
    """What the API shows: the settings, each key with its kind and fingerprint, and whether the platform has a recovery key to offer."""
    data = settings_of(session, group_id)
    return {
        "recipients": [
            {"key": r["key"], "label": r.get("label", ""), "kind": kind_of(r["key"]), "fingerprint": fingerprint(r["key"])}
            for r in data["recipients"]
        ],
        "includePlatformKey": bool(data["includePlatformKey"]),
        "platformKeyAvailable": bool(platform_recipients()),
        "platformKeys": platform_key_fingerprints(),
        "encrypted": bool(data["recipients"]),
    }


def save(session: Session, group_id, entries: list[dict], include_platform_key: bool) -> dict:
    """Replace the workspace's keys. An empty list turns the workspace's encryption off (new bundles are then written plain again)."""
    recipients = clean_entries(entries)
    row = _row(session, group_id)
    if row is None:
        row = GroupPreferencesModel(session=session, group_id=group_id)
        session.add(row)
    row.backup_encryption_json = {"recipients": recipients, "includePlatformKey": bool(include_platform_key)} if recipients else None
    session.commit()
    return describe(session, group_id)


def recipients_for(session: Session, group_id) -> list[str]:
    """The keys to encrypt this workspace's bundles to; empty when the workspace has not asked for encryption."""
    data = settings_of(session, group_id)
    keys = [r["key"] for r in data["recipients"]]
    if not keys:
        return []
    if data["includePlatformKey"]:
        keys += [k for k in platform_recipients() if k not in keys]
    return keys


def seal_bundle(session: Session, group_id, zip_path: Path) -> Path:
    """Encrypt a freshly written bundle for the workspace's keys, if it has any: returns `<name>.zip.age` and removes the plain zip.
    With no keys returns `zip_path`. If encryption fails the plain zip is removed too and the error says nothing was kept."""
    keys = recipients_for(session, group_id)
    if not keys:
        return zip_path
    sealed = zip_path.with_name(zip_path.name + AGE_SUFFIX)
    try:
        _pyrage().encrypt_file(str(zip_path), str(sealed), [parse_recipient(k) for k in keys])
    except Exception as exc:
        sealed.unlink(missing_ok=True)
        zip_path.unlink(missing_ok=True)
        logger.error("workspace %s: bundle encryption failed (%s)", group_id, type(exc).__name__)
        raise BackupEncryptionError("The bundle could not be encrypted, so no backup was kept. Check the workspace's backup keys.") from exc
    zip_path.unlink(missing_ok=True)
    return sealed


def bundle_files(folder: Path, pattern: str = "*") -> list[Path]:
    """The bundles in `folder` matching `<pattern>.zip` (plain) or `<pattern>.zip.age` (encrypted by their workspace)."""
    return [*folder.glob(f"{pattern}.zip"), *folder.glob(f"{pattern}.zip{AGE_SUFFIX}")]


def is_bundle_filename(name: str) -> bool:
    return name.endswith((".zip", f".zip{AGE_SUFFIX}"))


ENCRYPTED_BUNDLE_MESSAGE = (
    "This bundle is encrypted (age). Decrypt it with the key it was made for first, for example "
    "`age -d -i identity.txt backup.zip.age > backup.zip`, then import the .zip."
)


def is_age_file(path: Path) -> bool:
    """Whether a file starts like an age-encrypted one (so an import can say to decrypt it first)."""
    try:
        with path.open("rb") as fh:
            return fh.read(len(AGE_MAGIC)) == AGE_MAGIC
    except OSError:
        return False
