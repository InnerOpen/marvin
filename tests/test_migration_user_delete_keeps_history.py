"""Migration ``b4c8e2a6d1f7``: deleting a user keeps what they made (audit S09-01).

The four author columns (``assets.uploaded_by``, ``resources.created_by``, ``api_clients.created_by``,
``long_live_tokens.created_by``) take NULL, and ``event_log.user_id`` gets ``ON DELETE SET NULL``. Checked on both engines
(PostgreSQL, the test database, rolled back after; and a scratch in-memory SQLite). The suite's database is already at head, so
each case first downgrades, checks the old behaviour, then upgrades.
"""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.pool import StaticPool

import marvin.db.migration_types as mt
from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration, rolled_back, step_runner

mig = load_migration("b4c8e2a6d1f7")
_run = step_runner(mig)

AUTHORS = [("assets", "uploaded_by"), ("resources", "created_by"), ("api_clients", "created_by"), ("long_live_tokens", "created_by")]


@pytest.fixture
def sqlite_engine():
    engine = sa.create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    # The app's engine enforces foreign keys, and the delete checks below need that (the tables are empty when a batch step rebuilds them).
    sa.event.listen(engine, "connect", lambda dbapi, _: dbapi.execute("PRAGMA foreign_keys=ON"))
    SqlAlchemyBase.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(params=["postgres", "sqlite"])
def conn(request):
    with rolled_back(request) as connection:
        yield connection


def _nullable(conn, table, column) -> bool:
    return next(c for c in sa.inspect(conn).get_columns(table) if c["name"] == column)["nullable"]


def _event_fk_ondelete(conn):
    fk = next(f for f in sa.inspect(conn).get_foreign_keys("event_log") if f["constrained_columns"] == ["user_id"])
    return (fk["options"].get("ondelete") or "").upper() or None


GUID = mt.GUID()


def _user(conn) -> uuid.UUID:
    uid = uuid.uuid4()
    marker = uid.hex[:8]
    conn.execute(
        sa.text(
            "insert into users (id, username, email, full_name, password, auth_method, login_attemps, is_superuser, platform_role) "
            "values (:i, :u, :e, 'n', 'x', 'MARVIN', 0, false, 'NONE')"
        ).bindparams(sa.bindparam("i", type_=GUID)),
        {"i": uid, "u": f"mig-{marker}", "e": f"mig-{marker}@t.test"},
    )
    return uid


def _event(conn, user_id) -> uuid.UUID:
    eid = uuid.uuid4()
    conn.execute(
        sa.text(
            "insert into event_log (id, event_id, event_type, occurred_at, user_id, integration_id, event_data, message_title) "
            "values (:i, :e, 'x.y', current_timestamp, :u, 'marvin', '{}', 't')"
        ).bindparams(*(sa.bindparam(k, type_=GUID) for k in ("i", "e", "u"))),
        {"i": eid, "e": uuid.uuid4(), "u": user_id},
    )
    return eid


def test_downgrade_restores_not_null_and_the_plain_event_key_then_upgrade_undoes_it(conn):
    _run(conn, "downgrade")

    assert not any(_nullable(conn, t, c) for t, c in AUTHORS)
    assert _event_fk_ondelete(conn) is None

    _run(conn, "upgrade")

    assert all(_nullable(conn, t, c) for t, c in AUTHORS)
    assert _event_fk_ondelete(conn) == "SET NULL"


def test_after_the_upgrade_deleting_a_user_nulls_the_event_log_row_and_keeps_it(conn):
    _run(conn, "downgrade")
    _run(conn, "upgrade")
    uid = _user(conn)
    eid = _event(conn, uid)

    conn.execute(sa.text("delete from users where id = :i").bindparams(sa.bindparam("i", type_=GUID)), {"i": uid})

    row = conn.execute(sa.text("select user_id from event_log where id = :i").bindparams(sa.bindparam("i", type_=GUID)), {"i": eid})
    assert row.one() == (None,)


def test_before_it_deleting_a_user_with_a_logged_event_is_refused(conn):
    _run(conn, "downgrade")
    uid = _user(conn)
    _event(conn, uid)

    with pytest.raises(sa.exc.IntegrityError):
        with conn.begin_nested():
            conn.execute(sa.text("delete from users where id = :i").bindparams(sa.bindparam("i", type_=GUID)), {"i": uid})


def test_downgrade_refuses_while_an_authorless_row_exists(conn):
    _run(conn, "downgrade")
    _run(conn, "upgrade")
    gid = uuid.uuid4()
    conn.execute(
        sa.text("insert into groups (id, name, slug) values (:i, :n, :n)").bindparams(sa.bindparam("i", type_=GUID)),
        {"i": gid, "n": f"mig-{gid.hex[:8]}"},
    )
    conn.execute(
        sa.text("insert into resources (id, group_id, slug, name, resource_type, created_by) values (:i, :g, 'r', 'R', 'tool', null)").bindparams(
            sa.bindparam("i", type_=GUID), sa.bindparam("g", type_=GUID)
        ),
        {"i": uuid.uuid4(), "g": gid},
    )

    with pytest.raises(RuntimeError, match=r"resources\.created_by"):
        _run(conn, "downgrade")
