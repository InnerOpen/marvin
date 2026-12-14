"""Migration ``9d3b1c7e5a42`` (``metric_observations.unit``, string(16), not null, default empty) — down, up, down, up on a scratch
SQLite, an observation recorded before it kept with no unit."""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase

_PATH = next((Path(__file__).resolve().parents[1] / "src" / "marvin" / "alembic" / "versions").glob("*_9d3b1c7e5a42_*.py"))
_spec = importlib.util.spec_from_file_location("metric_unit_migration", _PATH)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


@pytest.fixture
def conn():
    engine = sa.create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SqlAlchemyBase.metadata.create_all(engine)  # the tables at head: the column already there
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def _run(conn, step: str) -> None:
    with Operations.context(MigrationContext.configure(conn)):
        getattr(mig, step)()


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
