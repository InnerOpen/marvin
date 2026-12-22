"""Migration ``d74d808f82d6``: record types and records. Both directions on a scratch in-memory SQLite.

A record has exactly one owner (a frontend account or a Marvin user), enforced by the database; removing a record type must not
remove people's records (no ON DELETE on that key).
"""

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration

mig = load_migration("d74d808f82d6")
TABLES = {"app_record_types", "app_records"}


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


def test_downgrade_drops_the_tables_and_upgrade_brings_them_back(conn):
    assert TABLES <= set(sa.inspect(conn).get_table_names())
    _run(conn, mig.downgrade)
    assert not TABLES & set(sa.inspect(conn).get_table_names())
    _run(conn, mig.upgrade)
    assert TABLES <= set(sa.inspect(conn).get_table_names())


def test_cascades_and_the_record_type_key_that_does_not_cascade(conn):
    _run(conn, mig.downgrade)
    _run(conn, mig.upgrade)
    inspector = sa.inspect(conn)
    types_fk = next(f for f in inspector.get_foreign_keys("app_record_types") if f["constrained_columns"] == ["group_id"])
    assert types_fk["options"].get("ondelete") == "CASCADE"
    by_col = {tuple(f["constrained_columns"]): f for f in inspector.get_foreign_keys("app_records")}
    for col in (("workspace_id",), ("owner_account_id",), ("owner_user_id",)):
        assert by_col[col]["options"].get("ondelete") == "CASCADE", col
    assert not by_col[("record_type_id",)]["options"].get("ondelete")


def test_a_record_needs_exactly_one_owner(conn):
    _run(conn, mig.downgrade)
    _run(conn, mig.upgrade)
    conn.execute(sa.text("INSERT INTO groups (id, name, slug) VALUES ('g','g','g')"))
    conn.execute(
        sa.text("INSERT INTO app_record_types (id, group_id, slug, name, route, schema_json, ownership_json) VALUES ('t','g','p','P','p','{}','{}')")
    )
    conn.execute(sa.text("INSERT INTO app_accounts (id, workspace_id, email, password_hash) VALUES ('a','g','a@t.test','h')"))
    conn.execute(
        sa.text(
            "INSERT INTO users (id, username, email, full_name, password, is_superuser, platform_role, auth_method) "
            "VALUES ('u','u','u@t.test','U','x',0,'NONE','MARVIN')"
        )
    )
    base = (
        "INSERT INTO app_records (id, workspace_id, record_type_id, owner_account_id, owner_user_id, data_json) "
        "VALUES ('{id}','g','t',{acct},{user},'{{}}')"
    )
    conn.execute(sa.text(base.format(id="r1", acct="'a'", user="NULL")))
    conn.execute(sa.text(base.format(id="r2", acct="NULL", user="'u'")))
    for acct, user in (("NULL", "NULL"), ("'a'", "'u'")):
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text(base.format(id="bad", acct=acct, user=user)))
