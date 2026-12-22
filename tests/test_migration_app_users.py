"""Migration ``9cdc2720c5a8``: the site sign-in tables (accounts, invites, reset tokens, sessions, per-workspace settings).

Both directions are run on a scratch in-memory SQLite (the suite's other schema tests build tables from the models, which would
never run the migration). Every table is scoped to a workspace with ON DELETE CASCADE: deleting a workspace takes its accounts and
sign-ins with it.
"""

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration

mig = load_migration("9cdc2720c5a8")
TABLES = {"app_workspace_settings", "app_accounts", "app_invites", "app_account_tokens", "app_sessions"}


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


def _present(connection) -> set[str]:
    return TABLES & set(sa.inspect(connection).get_table_names())


def test_downgrade_drops_the_tables_and_upgrade_brings_them_back(conn):
    assert _present(conn) == TABLES  # the models already have them

    _run(conn, mig.downgrade)
    assert _present(conn) == set()

    _run(conn, mig.upgrade)
    assert _present(conn) == TABLES


def test_every_table_is_scoped_to_its_workspace_and_cascades(conn):
    _run(conn, mig.downgrade)
    _run(conn, mig.upgrade)
    inspector = sa.inspect(conn)
    for table in ("app_workspace_settings", "app_accounts", "app_invites", "app_sessions"):
        fk = next(f for f in inspector.get_foreign_keys(table) if f["constrained_columns"] == ["workspace_id"])
        assert fk["referred_table"] == "groups" and fk["options"].get("ondelete") == "CASCADE", table
    reset_fk = next(f for f in inspector.get_foreign_keys("app_account_tokens") if f["constrained_columns"] == ["account_id"])
    assert reset_fk["options"].get("ondelete") == "CASCADE"


def test_the_same_email_may_exist_on_two_workspaces_but_not_twice_on_one(conn):
    _run(conn, mig.downgrade)
    _run(conn, mig.upgrade)
    for gid in ("g1", "g2"):
        conn.execute(sa.text(f"INSERT INTO groups (id, name, slug) VALUES ('{gid}','{gid}','{gid}')"))
    insert = "INSERT INTO app_accounts (id, workspace_id, email, password_hash) VALUES ('{id}','{ws}','a@t.test','h')"
    conn.execute(sa.text(insert.format(id="a1", ws="g1")))
    conn.execute(sa.text(insert.format(id="a2", ws="g2")))
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text(insert.format(id="a3", ws="g1")))
