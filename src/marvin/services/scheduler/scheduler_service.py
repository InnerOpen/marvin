"""
This module implements the scheduler service for the Marvin application.

It defines the `SchedulerService` class responsible for starting and managing
periodically executed tasks. Tasks (callbacks) are registered via the
`SchedulerRegistry` and are run at specified intervals (minutely, hourly)
using the `repeat_every` decorator from `marvin.services.scheduler.runner`.
"""

import asyncio  # For asynchronous operations and task scheduling
from collections.abc import Callable  # For type hinting callables
from datetime import UTC, datetime, timedelta  # For time calculations
from pathlib import Path  # For path operations (CWD)

from starlette.concurrency import run_in_threadpool

# Marvin core components and utilities
from marvin.core import root_logger
from marvin.core.config import get_app_settings
from marvin.services.scheduler.runner import repeat_every  # Decorator for periodic tasks

from .leader import acquire_or_renew  # Leader election — only one process may run a tick
from .scheduler_registry import SchedulerRegistry  # Central registry for scheduled functions

# Logger instance for this module
logger = root_logger.get_logger("scheduler")


def _is_leader() -> bool:
    """Whether this process holds the scheduler lease and may run the callbacks.

    Checked once per tick rather than per callback, so a batch either runs whole or not at all.
    A failure to reach the database is treated as "not the leader": skipping a tick is recoverable,
    while every replica assuming leadership is what this exists to prevent.
    """
    from marvin.db.db_setup import session_context

    try:
        with session_context() as session:
            return acquire_or_renew(session, ttl_seconds=get_app_settings().SCHEDULER_LEASE_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001 — a scheduler tick must never take the process down
        logger.error(f"scheduler leader election failed, skipping tick: {e}", exc_info=True)
        return False


# Current working directory of this file (not actively used in this module's logic)
CWD = Path(__file__).parent

# The frequent-tick interval, from SCHEDULER_INTERVAL_SECONDS. @repeat_every takes minutes, and the
# value is read once here at import — it is startup config, fixed for the process lifetime.
MINUTES = get_app_settings().SCHEDULER_INTERVAL_SECONDS / 60
MINUTES_HOUR = 60  # Number of minutes in an hour


class SchedulerService:
    """
    Service class responsible for initiating and managing scheduled tasks.

    The `start` method is the main entry point to begin the execution of
    minutely and hourly scheduled tasks. These tasks are defined
    elsewhere and registered with the `SchedulerRegistry`.
    """

    @staticmethod
    async def start() -> None:
        """
        Starts the scheduler service.

        This method initiates the periodic execution of tasks registered for
        minutely and hourly frequencies immediately (though `wait_first=True`
        for hourly and minutely means they wait for the first interval).
        """
        logger.info("SchedulerService starting...")
        # Start minutely and hourly tasks.
        # `run_minutely` and `run_hourly` are decorated with `repeat_every`.
        # Calling them here effectively schedules their first execution and subsequent repeats.
        # `wait_first=True` in their decorators means they will wait for the first interval.
        await run_minutely()  # Initial call to start the minutely repeating task loop
        await run_hourly()  # Initial call to start the hourly repeating task loop
        logger.info("SchedulerService started.")


def _scheduled_task_wrapper(task_callable: Callable[[], None]) -> None:  # Renamed callable to task_callable
    """
    A wrapper function to execute a scheduled task (callback) and handle exceptions.

    This ensures that if a registered scheduled task raises an exception, the error
    is logged, but it does not stop the scheduler service itself or other scheduled tasks.

    Args:
        task_callable (Callable[[], None]): The scheduled function to execute.
                                            It should take no arguments and return None.
    """
    try:
        task_name = getattr(task_callable, "__name__", repr(task_callable))
        logger.debug(f"Executing scheduled task: {task_name}")
        task_callable()  # Execute the registered callback
        logger.debug(f"Finished scheduled task: {task_name}")
    except Exception as e:
        # Log any exception that occurs during the task's execution.
        task_name_for_error = getattr(task_callable, "__name__", "unknown_task")
        logger.error(f"Error in scheduled task func='{task_name_for_error}': exception='{e}'", exc_info=True)


async def _scheduled_async_task_wrapper(task_callable) -> None:
    """`_scheduled_task_wrapper` for an async callback: awaited, its exceptions logged, never raised."""
    task_name = getattr(task_callable, "__name__", repr(task_callable))
    try:
        logger.debug(f"Executing scheduled task: {task_name}")
        await task_callable()
        logger.debug(f"Finished scheduled task: {task_name}")
    except Exception as e:
        logger.error(f"Error in scheduled task func='{task_name}': exception='{e}'", exc_info=True)


async def _run_callbacks(callbacks) -> None:
    """A tick's callbacks, one after the other and off the event loop: they run whole pipelines (AI calls, HTTP,
    renders), which would stall every API request meanwhile."""
    for registered_func in callbacks:
        if asyncio.iscoroutinefunction(registered_func):
            await _scheduled_async_task_wrapper(registered_func)  # moves its own work off the loop
        else:
            await run_in_threadpool(_scheduled_task_wrapper, registered_func)


@repeat_every(minutes=MINUTES_HOUR, wait_first=True, logger=logger)
async def run_hourly() -> None:  # Made async as repeat_every can handle it
    """
    Executes all registered hourly tasks.

    Decorated with `@repeat_every` to run once per hour. `wait_first=True` means
    it waits for one hour before the first execution after service start.
    It iterates through `SchedulerRegistry._hourly` callbacks.
    """
    current_time_utc = datetime.now(UTC)
    next_run_time = current_time_utc + timedelta(minutes=MINUTES_HOUR)
    logger.info(
        f"Running hourly callbacks at {current_time_utc.strftime('%Y-%m-%d %H:%M:%S %Z')}. "
        f"Next run approx: {next_run_time.strftime('%Y-%m-%d %H:%M:%S %Z')}"
    )
    if not _is_leader():
        logger.debug("Not the scheduler leader — skipping hourly callbacks.")
        return

    await _run_callbacks(SchedulerRegistry._hourly)
    logger.info("Finished processing hourly callbacks.")


@repeat_every(minutes=MINUTES, wait_first=True, logger=logger)
async def run_minutely() -> None:  # Made async
    """
    Executes all registered minutely tasks (currently set for every 5 minutes).

    Decorated with `@repeat_every` to run at `MINUTES` intervals.
    `wait_first=True` means it waits for the initial interval before the first run.
    It iterates through `SchedulerRegistry._minutely` callbacks.
    """
    current_time_utc = datetime.now(UTC)
    next_run_time = current_time_utc + timedelta(minutes=MINUTES)
    # DEBUG, like the per-minute lines below it: once a minute is a heartbeat, not an event.
    logger.debug(
        f"Running minutely (every {MINUTES} mins) callbacks at {current_time_utc.strftime('%Y-%m-%d %H:%M:%S %Z')}. "
        f"Next run approx: {next_run_time.strftime('%Y-%m-%d %H:%M:%S %Z')}"
    )
    if not _is_leader():
        logger.debug("Not the scheduler leader — skipping minutely callbacks.")
        return

    await _run_callbacks(SchedulerRegistry._minutely)
    logger.debug(f"Finished processing minutely (every {MINUTES} mins) callbacks.")
