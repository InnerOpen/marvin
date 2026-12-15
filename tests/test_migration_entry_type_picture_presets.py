"""Migration ``7c2e5a91d4f3`` (``entry_types.picture_presets_json``, nullable JSON: the type's picture presets) — down, up, down,
up on a scratch SQLite, with a type's row kept throughout."""

import pytest
import sqlalchemy as sa
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase
from tests._migrations import load_migration, step_runner

TABLE = "entry_types"
mig = load_migration("7c2e5a91d4f3")


@pytest.fixture
def conn():
    engine = sa.create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SqlAlchemyBase.metadata.create_all(engine)  # the table at head: picture_presets_json already there
    with engine.connect() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO entry_types (id, name, slug, sort_order, is_system, is_rendered, schema_json) "
                "VALUES ('a', 'Artwork', 'artwork', 0, 0, 0, '{}')"
            )
        )
        yield connection
    engine.dispose()


_run = step_runner(mig)


def _columns(conn) -> dict:
    return {c["name"]: c["nullable"] for c in sa.inspect(conn).get_columns(TABLE)}


def test_down_drops_picture_presets_and_up_brings_them_back_nullable(conn):
    _run(conn, "downgrade")
    assert "picture_presets_json" not in _columns(conn)
    _run(conn, "upgrade")
    assert _columns(conn)["picture_presets_json"] is True
    _run(conn, "downgrade")
    _run(conn, "upgrade")
    assert _columns(conn)["picture_presets_json"] is True
    assert conn.execute(sa.text("SELECT slug, picture_presets_json FROM entry_types")).all() == [("artwork", None)]  # the type kept, no presets
