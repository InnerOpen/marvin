"""Migration ``405a40177415`` (``workspace_packages.sidebar``, string, not null, default ``collections``) — down, up, down, up on a
scratch SQLite, a package installed before it kept and placed under Collections."""

import pytest
import sqlalchemy as sa

from tests._migrations import load_migration, scratch_connection, step_runner

mig = load_migration("405a40177415")


@pytest.fixture
def conn():
    with scratch_connection() as connection:
        yield connection


_run = step_runner(mig)


def _columns(conn) -> dict:
    return {c["name"]: c for c in sa.inspect(conn).get_columns("workspace_packages")}


def test_down_drops_it_and_up_places_an_installed_package_under_collections(conn):
    _run(conn, "downgrade")
    assert "sidebar" not in _columns(conn)
    conn.execute(
        sa.text(
            "INSERT INTO workspace_packages (id, group_id, slug, name, description, version, manifest)"
            " VALUES ('p1', 'g1', 'screenplay-studio', 'Screenplay Studio', '', '239', '{}')"
        )
    )

    _run(conn, "upgrade")

    column = _columns(conn)["sidebar"]
    assert column["nullable"] is False and "collections" in str(column["default"])
    assert conn.execute(sa.text("SELECT slug, version, sidebar FROM workspace_packages")).one() == ("screenplay-studio", "239", "collections")
    _run(conn, "downgrade")
    assert conn.execute(sa.text("SELECT slug FROM workspace_packages")).scalar() == "screenplay-studio"
    _run(conn, "upgrade")
    assert "sidebar" in _columns(conn)
