"""Migrations ``e2c7f4a9b815`` (``social_inbox_items.attachments``, nullable JSON) and ``f3d8a1c6e927`` (``trashed_at``,
nullable) — down, up, down, up on a scratch SQLite."""

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tests._migrations import load_migration, scratch_connection

TABLE = "social_inbox_items"
mig = load_migration("e2c7f4a9b815")
trash_mig = load_migration("f3d8a1c6e927")


@pytest.fixture
def conn():
    with scratch_connection() as connection:
        yield connection


def _run(conn, step: str, module=None) -> None:
    with Operations.context(MigrationContext.configure(conn)):
        getattr(module or mig, step)()


def _columns(conn) -> dict:
    return {c["name"]: c["nullable"] for c in sa.inspect(conn).get_columns(TABLE)}


def test_down_drops_attachments_and_up_brings_it_back_nullable(conn):
    _run(conn, "downgrade")
    assert "attachments" not in _columns(conn)

    _run(conn, "upgrade")

    assert _columns(conn)["attachments"] is True
    _run(conn, "downgrade")
    _run(conn, "upgrade")
    assert _columns(conn)["attachments"] is True


def test_trash_down_drops_trashed_at_and_up_brings_it_back_nullable(conn):
    _run(conn, "downgrade", trash_mig)
    assert "trashed_at" not in _columns(conn)

    _run(conn, "upgrade", trash_mig)

    assert _columns(conn)["trashed_at"] is True
