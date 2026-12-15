# ruff: noqa: F811 — the `workspace` fixture is imported, then named as a parameter
"""Fixtures and helpers that several test modules share, first written for ``test_playbook_import``."""

import io
import zipfile

from marvin.db.models.users.roles import WorkspaceRole
from tests import _content_role_gates as gates

workspace = gates.workspace  # fixture: a workspace with a signed-in user
IMPORT = "/api/groups/playbooks/import"
SKILL = "---\nname: {name}\ndescription: Does a thing. Use when asked.\n{extra}---\n\n{body}\n"


def skill(name="tidy-notes", body="# Steps\n\n1. Tidy.", extra=""):
    return SKILL.format(name=name, body=body, extra=extra)


def make_zip(files: dict[str, bytes | str], *, folder: str = "") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(f"{folder}{path}", data)
    return out.getvalue()


def post(workspace, data: bytes, filename="skill.zip", role=WorkspaceRole.EDITOR, **form):
    return gates._sign_in(workspace, role).post(IMPORT, files={"file": (filename, data, "application/octet-stream")}, data=form)


# ── The route ────────────────────────────────────────────────────────────────


def _entry(db_session, gid, name):
    from marvin.db.models.platform.entries import Entries

    db_session.expire_all()
    return db_session.query(Entries).filter_by(group_id=gid, slug=name).one()
