"""Scheduler callbacks run off the event loop: one that takes a while must not stall every API request."""

import asyncio

import pytest

from marvin.services.scheduler import runner, scheduler_service
from marvin.services.scheduler.scheduler_registry import SchedulerRegistry


class _TickDone(Exception):
    pass


TICKS = [("run_minutely", "_minutely", True), ("run_hourly", "_hourly", True), ("run_daily", "_daily", False)]


@pytest.mark.parametrize(("tick", "registry", "waits_first"), TICKS)
def test_a_callback_of_each_tick_runs_off_the_event_loop(monkeypatch, tick, registry, waits_first):
    ran_on_the_loop: list[bool] = []

    def callback() -> None:
        try:
            asyncio.get_running_loop()
            ran_on_the_loop.append(True)
        except RuntimeError:
            ran_on_the_loop.append(False)

    scheduled: list = []
    sleeps = 0

    async def sleep(_seconds) -> None:
        """Return at once for the wait before the first run; stop at the wait for the next one."""
        nonlocal sleeps
        sleeps += 1
        if sleeps > int(waits_first):
            raise _TickDone

    async def one_tick() -> None:
        await getattr(scheduler_service, tick)()
        await scheduled[0]

    monkeypatch.setattr(scheduler_service, "_is_leader", lambda: True)
    monkeypatch.setattr(SchedulerRegistry, registry, [callback])
    monkeypatch.setattr(runner, "ensure_future", scheduled.append)
    monkeypatch.setattr(runner.asyncio, "sleep", sleep)

    with pytest.raises(_TickDone):
        asyncio.run(one_tick())

    assert ran_on_the_loop == [False]
