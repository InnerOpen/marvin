"""Migration ``9d3b1c7e5a42`` (``metric_observations.unit``, string(16), not null, default empty) — down, up, down, up on a scratch
SQLite, an observation recorded before it kept with no unit."""

import pytest
import sqlalchemy as sa

from tests._migrations import load_migration, scratch_connection, step_runner

mig = load_migration("9d3b1c7e5a42")


@pytest.fixture
def conn():
    with scratch_connection() as connection:
        yield connection


_run = step_runner(mig)


def _columns(conn) -> dict:
    return {c["name"]: c for c in sa.inspect(conn).get_columns("metric_observations")}


def test_down_drops_it_and_up_gives_an_earlier_observation_no_unit(conn):
    _run(conn, "downgrade")
    assert "unit" not in _columns(conn)
    conn.execute(
        sa.text(
            "INSERT INTO metric_observations (id, group_id, metric, variant, subject, window_label, granularity, window_start, value)"
            " VALUES ('o1', 'g1', 'clicks', '', '', '2026-12-01', 'day', '2026-12-01', 3)"
        )
    )

    _run(conn, "upgrade")

    assert _columns(conn)["unit"]["nullable"] is False
    assert conn.execute(sa.text("SELECT metric, value, unit FROM metric_observations")).one() == ("clicks", 3.0, "")
    _run(conn, "downgrade")
    assert conn.execute(sa.text("SELECT metric FROM metric_observations")).scalar() == "clicks"
    _run(conn, "upgrade")
    assert "unit" in _columns(conn)
