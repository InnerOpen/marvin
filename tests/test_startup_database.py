"""The app does not serve on a database it could not prepare: a failed migration, or a database that never answers, stops startup."""

import asyncio

import pytest

from marvin import app as app_module
from marvin.db import init_db


@pytest.mark.parametrize(
    "failure",
    [RuntimeError("migration failed"), ConnectionError("Database connection failed - exiting application.")],
    ids=["migration", "connection"],
)
def test_startup_stops_when_the_database_cannot_be_prepared(monkeypatch, failure):
    def fail():
        raise failure

    monkeypatch.setattr(init_db, "main", fail)
    monkeypatch.setattr(app_module, "_start_interrupted_run_sweep", lambda started_at: None)
    served = []

    async def start():
        async with app_module.lifespan_fn(app_module.app):
            served.append(True)

    with pytest.raises(type(failure), match=str(failure)):
        asyncio.run(start())
    assert not served
