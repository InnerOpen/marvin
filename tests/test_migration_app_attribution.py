"""Migration ``2b0aab19d93f``: who a run was for (``app_account_id`` on events, workflow runs and AI runs) and a per-person monthly cap.

Both directions on a scratch in-memory SQLite. Each new key clears when its account is deleted (SET NULL): a person's attribution goes with
their data. Rows that existed before stay as they were, attributed to nobody.
"""

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration

mig = load_migration("2b0aab19d93f")
TABLES = ("event_log", "automation_executions", "ai_executions")


@pytest.fixture
def conn():
    engine = sa.create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SqlAlchemyBase.metadata.create_all(engine)
    connection = engine.connect()
    yield connection
    connection.close()
    engine.dispose()


def _run(connection, step) -> None:
    with Operations.context(MigrationContext.configure(connection)):
        step()
    connection.commit()


def _columns(connection, table) -> set[str]:
    return {c["name"] for c in sa.inspect(connection).get_columns(table)}


def test_downgrade_drops_the_columns_and_upgrade_puts_them_back(conn):
    assert all("app_account_id" in _columns(conn, t) for t in TABLES) and "person_month_usd" in _columns(conn, "app_workspace_settings")
    _run(conn, mig.downgrade)
    assert not any("app_account_id" in _columns(conn, t) for t in TABLES) and "person_month_usd" not in _columns(conn, "app_workspace_settings")
    _run(conn, mig.upgrade)
    inspector = sa.inspect(conn)
    for table in TABLES:
        column = next(c for c in inspector.get_columns(table) if c["name"] == "app_account_id")
        assert column["nullable"] is True
        assert any(i["column_names"] == ["app_account_id"] for i in inspector.get_indexes(table)), table
        fk = next(f for f in inspector.get_foreign_keys(table) if f["constrained_columns"] == ["app_account_id"])
        assert fk["referred_table"] == "app_accounts" and fk["options"].get("ondelete") == "SET NULL"


def test_a_run_that_existed_before_is_attributed_to_nobody(conn):
    _run(conn, mig.downgrade)
    conn.execute(
        sa.text("INSERT INTO groups (id, name, slug) VALUES ('g','g','g')"),
    )
    conn.execute(
        sa.text(
            "INSERT INTO ai_executions (id, group_id, operation_slug, provider_type, model_id, status, trigger_type) "
            "VALUES ('r1','g','op','p','m','completed','api')"
        )
    )
    conn.commit()
    _run(conn, mig.upgrade)
    assert conn.execute(sa.text("SELECT app_account_id FROM ai_executions WHERE id='r1'")).scalar() is None
