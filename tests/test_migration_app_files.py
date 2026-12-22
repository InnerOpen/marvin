"""Migration ``23d2abaa4f91``: the index of people's private files. Both directions on a scratch in-memory SQLite.

A file has exactly one owner and goes with its workspace, its owner and its record.
"""

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration

mig = load_migration("23d2abaa4f91")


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
    assert "app_files" in sa.inspect(conn).get_table_names()
    _run(conn, mig.downgrade)
    assert "app_files" not in sa.inspect(conn).get_table_names()
    _run(conn, mig.upgrade)
    assert "app_files" in sa.inspect(conn).get_table_names()


def test_every_key_of_a_file_cascades_and_it_needs_exactly_one_owner(conn):
    _run(conn, mig.downgrade)
    _run(conn, mig.upgrade)
    inspector = sa.inspect(conn)
    for fk in inspector.get_foreign_keys("app_files"):
        assert fk["options"].get("ondelete") == "CASCADE", fk["constrained_columns"]
    conn.execute(sa.text("INSERT INTO groups (id, name, slug) VALUES ('g','g','g')"))
    conn.execute(sa.text("INSERT INTO app_accounts (id, workspace_id, email, password_hash) VALUES ('a','g','a@t.test','h')"))
    insert = (
        "INSERT INTO app_files (id, workspace_id, owner_account_id, owner_user_id, name, content_type, size_bytes, sha256) "
        "VALUES ('{id}','g',{a},{u},'n','t',1,'s')"
    )
    conn.execute(sa.text(insert.format(id="f1", a="'a'", u="NULL")))
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text(insert.format(id="f2", a="NULL", u="NULL")))
