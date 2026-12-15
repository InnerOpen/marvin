"""Migration ``b7596d29dc7c`` (``group_preferences.paid_approvals_per_day``, nullable integer; ``workflow_approvals.paid``,
boolean, false) — down, up, down, up on a scratch SQLite, an approval kept as not paid."""

import pytest
import sqlalchemy as sa

from tests._migrations import load_migration, scratch_connection, step_runner

mig = load_migration("b7596d29dc7c")


@pytest.fixture
def conn():
    with scratch_connection() as connection:
        yield connection


_run = step_runner(mig)


def _columns(conn, table: str) -> dict:
    return {c["name"]: c["nullable"] for c in sa.inspect(conn).get_columns(table)}


def test_down_drops_both_and_up_brings_them_back_with_an_old_approval_not_paid(conn):
    _run(conn, "downgrade")
    assert "paid" not in _columns(conn, "workflow_approvals") and "paid_approvals_per_day" not in _columns(conn, "group_preferences")
    conn.execute(
        sa.text(
            "INSERT INTO workflow_approvals (id, group_id, automation_id, step_index, target_index, message, min_role, status, expires_at)"
            " VALUES ('a1', 'g1', 'w1', 0, 0, 'Make it?', 30, 'approved', '2026-11-20 00:00:00')"
        )
    )

    _run(conn, "upgrade")

    assert _columns(conn, "workflow_approvals")["paid"] is False and _columns(conn, "group_preferences")["paid_approvals_per_day"] is True
    assert conn.execute(sa.text("SELECT paid FROM workflow_approvals")).scalar() in (0, False)
    _run(conn, "downgrade")
    _run(conn, "upgrade")
    assert "paid" in _columns(conn, "workflow_approvals")
