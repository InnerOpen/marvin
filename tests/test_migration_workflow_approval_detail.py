"""Migration ``a4d9e2c7b318`` (``workflow_approvals.detail``, nullable text: the whole of a long question, folded away under
its short message) — down, up, down, up on a scratch SQLite."""

import pytest
import sqlalchemy as sa

from tests._migrations import load_migration, scratch_connection, step_runner

TABLE = "workflow_approvals"
mig = load_migration("a4d9e2c7b318")


@pytest.fixture
def conn():
    with scratch_connection() as connection:
        yield connection


_run = step_runner(mig)


def _columns(conn) -> dict:
    return {c["name"]: c["nullable"] for c in sa.inspect(conn).get_columns(TABLE)}


def test_down_drops_detail_and_up_brings_it_back_nullable(conn):
    _run(conn, "downgrade")
    assert "detail" not in _columns(conn)

    _run(conn, "upgrade")

    assert _columns(conn)["detail"] is True
    _run(conn, "downgrade")
    _run(conn, "upgrade")
    assert _columns(conn)["detail"] is True and _columns(conn)["message"] is False  # the rest of the table is as it was
