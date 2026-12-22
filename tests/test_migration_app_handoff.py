"""Migration ``6e1f3a9c2d84``: one-time hand-over codes. Both directions on a scratch in-memory SQLite."""

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration

mig = load_migration("6e1f3a9c2d84")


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


def test_downgrade_drops_the_table_and_upgrade_brings_it_back(conn):
    assert "app_handoff_codes" in sa.inspect(conn).get_table_names()
    _run(conn, mig.downgrade)
    assert "app_handoff_codes" not in sa.inspect(conn).get_table_names()
    _run(conn, mig.upgrade)
    assert "app_handoff_codes" in sa.inspect(conn).get_table_names()


def test_a_code_goes_with_its_workspace_and_its_sign_in_and_is_unique(conn):
    _run(conn, mig.downgrade)
    _run(conn, mig.upgrade)
    for fk in sa.inspect(conn).get_foreign_keys("app_handoff_codes"):
        assert fk["options"].get("ondelete") == "CASCADE", fk["constrained_columns"]
    conn.execute(sa.text("INSERT INTO groups (id, name, slug) VALUES ('g','g','g')"))
    conn.execute(sa.text("INSERT INTO app_accounts (id, workspace_id, email, password_hash) VALUES ('a','g','a@t.test','h')"))
    conn.execute(
        sa.text(
            "INSERT INTO app_sessions (id, workspace_id, kind, account_id, token_hash, expires_at) VALUES ('s','g','account','a','t','2030-01-01')"
        )
    )
    insert = "INSERT INTO app_handoff_codes (id, workspace_id, session_id, token_hash, redirect_uri, expires_at) VALUES ('{id}','g','s','{h}','https://x.test/cb','2030-01-01')"
    conn.execute(sa.text(insert.format(id="c1", h="hash1")))
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text(insert.format(id="c2", h="hash1")))
