"""What the app's startup puts on the scheduler, without starting it."""

import asyncio
import importlib

from marvin.services.scheduler.scheduler_registry import SchedulerRegistry


def hourly_callbacks(monkeypatch) -> list:
    """Run the app's ``start_scheduler`` against empty registries and return what it registered hourly (leader-only ticks)."""
    app = importlib.import_module("marvin.app")
    hourly: list = []

    async def not_started() -> None:
        pass

    monkeypatch.setattr(SchedulerRegistry, "_hourly", hourly)
    monkeypatch.setattr(SchedulerRegistry, "_minutely", [])
    monkeypatch.setattr(app.SchedulerService, "start", not_started)
    asyncio.run(app.start_scheduler())
    return hourly
