"""What the data-migration tests share: loading a revision, running a step of it, and the databases to run it on.

Each test module keeps its own fixtures (their scope and what they seed differ) and builds them from these.
"""

import importlib.util
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.pool import StaticPool

from marvin.db.models import SqlAlchemyBase

VERSIONS = Path(__file__).resolve().parents[1] / "src" / "marvin" / "alembic" / "versions"


def load_migration(revision: str) -> ModuleType:
    """The migration module of `revision`, loaded from its file."""
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", next(VERSIONS.glob(f"*_{revision}_*.py")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_step(migration: ModuleType, conn, step: str, *args):
    with Operations.context(MigrationContext.configure(conn)):
        return getattr(migration, step)(*args)


def step_runner(migration: ModuleType) -> Callable:
    """`run(conn, "upgrade")` for `migration`: the named function of it, run as Alembic runs it."""
    return partial(_run_step, migration)


@contextmanager
def scratch_engine() -> Iterator[sa.engine.Engine]:
    """A fresh in-memory SQLite database with the current schema."""
    engine = sa.create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SqlAlchemyBase.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@contextmanager
def scratch_connection() -> Iterator[sa.engine.Connection]:
    with scratch_engine() as engine, engine.connect() as connection:
        yield connection


@contextmanager
def rolled_back(request) -> Iterator[sa.engine.Connection]:
    """For a `conn` fixture parametrized over ``["postgres", "sqlite"]``: a connection to the suite's Postgres (skipped
    when the suite runs on SQLite) or to the module's `sqlite_engine`, in a transaction that is rolled back after."""
    if request.param == "postgres":
        from marvin.db.db_setup import engine

        if engine.dialect.name != "postgresql":
            pytest.skip("the suite's own database is SQLite here; the scratch SQLite case covers it")
    else:
        engine = request.getfixturevalue("sqlite_engine")
    connection = engine.connect()
    outer = connection.begin()
    try:
        yield connection
    finally:
        outer.rollback()
        connection.close()
