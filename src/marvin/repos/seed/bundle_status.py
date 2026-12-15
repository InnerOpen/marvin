"""What a backup bundle could not take.

An export that cannot read an asset's file, a secret's value or an entry's type still writes the bundle (the rest is worth
having), but records each gap here so nothing downstream mistakes it for a full backup. The record is `meta/backup-status.json`
inside the zip: not at the root (the restore reads the one root-level JSON as the workspace data) and cheap to read without
opening the data. A bundle without it (made before this existed, or by hand) reports no gaps.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

STATUS_MEMBER = "meta/backup-status.json"

Incomplete = dict[str, str]
"""One gap: {"kind": "asset" | "secret" | "entry", "ref": its slug (an asset's slug, not its storage key), "reason": why}."""


def gap(kind: str, ref: str, error: BaseException | str) -> Incomplete:
    reason = f"{type(error).__name__}: {error}" if isinstance(error, BaseException) else error
    return {"kind": kind, "ref": ref, "reason": reason[:300]}


def status_document(incomplete: list[Incomplete]) -> str:
    return json.dumps({"complete": not incomplete, "incomplete": incomplete}, indent=2)


def incomplete_items(zip_path: Path) -> list[Incomplete]:
    """The gaps recorded in a bundle; [] when it records none, or has no record or is not a readable zip."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            if STATUS_MEMBER not in zf.namelist():
                return []
            document: Any = json.loads(zf.read(STATUS_MEMBER))
    except (OSError, zipfile.BadZipFile, ValueError):
        return []
    return list(document.get("incomplete") or []) if isinstance(document, dict) else []
