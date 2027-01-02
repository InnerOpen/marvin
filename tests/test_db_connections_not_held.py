# ruff: noqa: F811
"""A request never holds a database connection while it waits on something slow, and a starved pool never stops the server.

Seen in production (2027-01-01): a site's pages downloaded many private files at once. Each download kept its session open, idle inside
its transaction, until the slow client had read the last byte, so the pool (15) ran dry. Every request after that waited up to 30 s for
a connection, including the liveness probe, which timed out; the pod was killed and restarted six times in a day.

Two faults made it that bad, and each has its test:
  * a route that returns a file or stream released its session only after the response was sent (`release_connection`);
  * the sign-in and publishing dependencies are `async def` yet did their database calls on the event loop, so one request waiting for a
    connection froze every request, `/healthz` included.
"""

import asyncio
import inspect
import time

from marvin.app import app
from marvin.core.config import get_app_settings
from marvin.db.db_setup import engine
from marvin.routes import health_root
from tests.test_app_files import PDF, _file, vault  # noqa: F401 — fixtures
from tests.test_app_users import mailbox, site  # noqa: F401 — fixtures

settings = get_app_settings()


async def _asgi(method: str, path: str, headers: dict | None = None, *, gate: asyncio.Event | None = None, arrived: list | None = None) -> dict:
    """One request straight to the app. With a `gate`, the response body is not taken until it is set: a slow client. Each request that
    reaches its body (its route has finished) adds itself to `arrived` first, so a test can wait for that instead of guessing a time."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 50000),
        "headers": [(b"host", b"testserver"), *[(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]],
    }
    out = {"status": None, "body": b""}
    sent_request = False
    reached_body = False

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # no more from the client: never a disconnect

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
        elif message["type"] == "http.response.body":
            nonlocal reached_body
            if arrived is not None and not reached_body:
                reached_body = True
                arrived.append(1)
            if gate is not None:
                await gate.wait()
            out["body"] += message.get("body", b"")

    await app(scope, receive, send)
    return out


def _download_headers(site) -> dict:
    return {"Authorization": f"Bearer {site.token}", "X-App-Session": site.people["alice"]}


def _free_connections() -> int:
    return settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW - engine.pool.checkedout()


def test_the_liveness_probe_runs_on_the_event_loop_not_in_a_worker_thread():
    assert inspect.iscoroutinefunction(health_root.liveness)  # a sync route queues behind every thread held by a request waiting for a connection


def test_downloads_slower_than_the_pool_is_big_all_finish_and_no_connection_is_held_while_they_stream(db_session, vault, monkeypatch):
    fid = _file(vault, "alice", data=PDF)
    monkeypatch.setattr(engine.pool, "_timeout", 10)  # a request that cannot get a connection fails in 10 s here, not 30
    downloads = settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW + 5  # more than the pool can ever hold at once
    path = f"/api/app-users/{vault.slug}/my/files/{fid}"

    async def scenario():
        gate = asyncio.Event()
        arrived: list = []
        baseline = engine.pool.checkedout()
        running = [asyncio.create_task(_asgi("GET", path, _download_headers(vault), gate=gate, arrived=arrived)) for _ in range(downloads)]
        # Wait until EVERY request has finished its route and is handing its body to a slow client: a request still running its route
        # legitimately holds a connection, so sampling at a guessed time is flaky on a loaded machine.
        waited = time.perf_counter()
        while len(arrived) < downloads and time.perf_counter() - waited < 30:
            await asyncio.sleep(0.05)
        assert len(arrived) == downloads, f"only {len(arrived)} of {downloads} downloads reached their body"
        held = engine.pool.checkedout() - baseline
        started = time.perf_counter()
        probe = await _asgi("GET", "/healthz")
        probe_seconds = time.perf_counter() - started
        gate.set()
        results = await asyncio.wait_for(asyncio.gather(*running), timeout=30)
        return held, probe, probe_seconds, results, baseline

    held, probe, probe_seconds, results, baseline = asyncio.run(scenario())

    assert held == 0, f"{held} connections were held while the file bodies streamed"
    assert probe["status"] == 200 and probe_seconds < 1.0
    assert [r["status"] for r in results] == [200] * downloads
    assert all(r["body"] == PDF for r in results)
    assert engine.pool.checkedout() == baseline, "the pool did not recover"


def test_a_pool_with_no_free_connection_does_not_stop_the_liveness_probe(db_session, vault, monkeypatch):
    fid = _file(vault, "alice", data=PDF)
    monkeypatch.setattr(engine.pool, "_timeout", 2)
    path = f"/api/app-users/{vault.slug}/my/files/{fid}"

    async def scenario():
        hogs = [engine.connect() for _ in range(_free_connections())]  # every connection is taken
        try:
            started = time.perf_counter()
            # Both are handed to the loop together, the waiting request first. If its sign-in check waits for a connection ON the loop,
            # the probe does not even start until that wait ends; so the time is taken from here, not from when the probe begins.
            waiting = asyncio.create_task(_asgi("GET", path, _download_headers(vault)))
            probing = asyncio.create_task(_asgi("GET", "/healthz"))
            probe = await probing
            probe_seconds = time.perf_counter() - started
        finally:
            for hog in hogs:
                hog.close()
        await asyncio.gather(waiting, return_exceptions=True)
        return probe, probe_seconds

    probe, probe_seconds = asyncio.run(scenario())

    assert probe["status"] == 200
    assert probe_seconds < 1.0, f"the probe waited {probe_seconds:.1f} s: something is waiting for a connection on the event loop"
    # and once connections are back, the same request is served
    assert asyncio.run(_asgi("GET", path, _download_headers(vault)))["status"] == 200
