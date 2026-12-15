"""Runs a scheduled task when its event is sent."""

from datetime import UTC, datetime, timedelta

from pydantic import UUID4

from marvin.services.event_bus_service.event_types import Event, EventScheduledTaskData, EventTypes

from .base import BuiltinReaction

# A scheduled task that fails again within this long of its last run is logged once, not every run.
REPEATED_FAILURE_WINDOW = timedelta(hours=23)


class ScheduledTaskListener(BuiltinReaction):
    """
    Event listener that executes scheduled tasks when triggered.

    This listener responds to scheduled_task.triggered events by:
    1. Looking up the appropriate handler via TaskHandlerRegistry
    2. Executing the handler with the task configuration
    3. Logging execution results
    4. Emitting completion/failure events
    5. Updating task execution state
    """

    label = "Runs the scheduled task"
    subscriber = "scheduled_task_handler"
    REACTS_TO = frozenset({EventTypes.scheduled_task_triggered})

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the ScheduledTaskListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group this listener is associated with.
        """
        from ..publisher import ConsolePublisher  # We don't actually publish anything, but need a publisher

        super().__init__(group_id, ConsolePublisher())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        """
        Executes the scheduled task.

        Args:
            event (Event): The triggered event containing task data.
            subscribers (list[str]): List of subscribers (always ["scheduled_task_handler"]).
        """
        import traceback

        from marvin.db.models.platform.scheduled_tasks import ScheduledTaskModel
        from marvin.repos.platform.scheduled_tasks import ScheduledTasksRepository
        from marvin.services.scheduled_tasks import TaskHandlerRegistry

        # Extract task data from event
        if not event.document_data:
            self.logger.error("ScheduledTaskListener: No document_data in event")
            return

        task_id = getattr(event.document_data, "task_id", None)
        if not task_id:
            self.logger.error("ScheduledTaskListener: No task_id in document_data")
            return

        # Load the task from database
        with self.ensure_repos(self.group_id) as repos:
            task = repos.session.get(ScheduledTaskModel, task_id)
            if not task:
                self.logger.error(f"ScheduledTaskListener: Task {task_id} not found")
                return

            start_time = datetime.now(UTC)

            # Import event bus for handler to use
            from marvin.services.event_bus_service.event_bus_service import EventBusService

            event_bus = EventBusService(bg_tasks=None)

            try:
                # Emit started event
                event_bus.dispatch(
                    integration_id="scheduled_tasks",
                    group_id=task.group_id,
                    event_type=EventTypes.scheduled_task_started,
                    document_data=event.document_data,  # Reuse same task data
                    message=f"Scheduled task '{task.name}' execution started",
                    entity_id=task.id,
                    entity_type="scheduled_task",
                )

                # Get and execute handler
                handler = TaskHandlerRegistry.get_handler(task.task_type)
                self.logger.debug(f"Executing scheduled task: {task.name} (type: {task.task_type})")
                output = handler.execute(task, event_bus)

                # Calculate duration
                end_time = datetime.now(UTC)
                duration_ms = int((end_time - start_time).total_seconds() * 1000)

                # Log the run (execution row and scheduled_task_completed event) — unless a handler
                # said there was nothing to report and nobody was watching. A frequent task (every 2
                # minutes is 720 runs a day) otherwise buries its own real events under identical
                # "nothing happened" rows. Liveness is not lost: last_run_at/last_status below are
                # updated either way. A run someone triggered by hand always logs, because they asked
                # and deserve an answer; so does the first success after a failure (the workspace's
                # notifications send "working again" on it); a failure always logs (_handle_task_failure).
                by_hand = event.integration_id != "scheduled_tasks"
                recovered = (task.failure_count or 0) > 0  # the run that ends a failure streak is news
                worth_recording = output is not None or by_hand or recovered
                if worth_recording:
                    repos.scheduled_task_executions.log_execution(
                        task_id=task.id,
                        group_id=task.group_id,
                        status="success",
                        executed_at=start_time,
                        duration_ms=duration_ms,
                        output=output if output is not None else "Nothing to do.",
                    )

                # Update task state
                repos.scheduled_tasks.update_execution_state(
                    task_id=task.id,
                    last_run_at=start_time,
                    last_status="success",
                    last_duration_ms=duration_ms,
                    failure_count=0,  # Reset on success
                )

                # Recalculate next_run_at for recurring tasks
                next_run = ScheduledTasksRepository.upcoming_run(task.schedule_type, task.schedule_config)
                if next_run or task.schedule_type == "once":  # a one-off that has run: nothing left, so it isn't due again
                    repos.scheduled_tasks.update_next_run(task.id, next_run)

                if worth_recording:
                    event_bus.dispatch(
                        integration_id="scheduled_tasks",
                        group_id=task.group_id,
                        event_type=EventTypes.scheduled_task_completed,
                        document_data=event.document_data,
                        message=f"Scheduled task '{task.name}' completed successfully in {duration_ms}ms",
                        entity_id=task.id,
                        entity_type="scheduled_task",
                    )

                # The console follows the execution log: a nothing-happened run is a DEBUG line, not an INFO one.
                log = self.logger.info if worth_recording else self.logger.debug
                log(f"Scheduled task '{task.name}' completed successfully in {duration_ms}ms")

            except ValueError as e:
                # Handler not found
                self.logger.error(f"Scheduled task handler error: {e}")
                self._handle_task_failure(repos, task, start_time, str(e), None, event_bus, event, e)

            except Exception as e:
                # Handler execution failed
                error_msg = str(e)
                error_trace = traceback.format_exc()
                self.logger.error(f"Scheduled task '{task.name}' failed: {error_msg}\n{error_trace}")
                self._handle_task_failure(repos, task, start_time, error_msg, error_trace, event_bus, event, e)

    def _handle_task_failure(
        self,
        repos,
        task,
        start_time,
        error_message: str,
        error_traceback: str | None,
        event_bus,
        event: Event,
        exc: BaseException | None = None,
    ) -> None:
        """Helper to handle task execution failures."""
        from marvin.repos.platform.scheduled_tasks import ScheduledTasksRepository
        from marvin.services.integrations.http_client import is_transient_network_error
        from marvin.services.scheduled_tasks.blips import defer_alert

        in_a_row = task.failure_count + 1  # read before the update below, which may change `task` in place
        # A failure that repeats one from the last day is not news to the Event Log; the task's own runs keep every one.
        by_hand = event.integration_id != "scheduled_tasks"
        previous = task.last_run_at.replace(tzinfo=task.last_run_at.tzinfo or UTC) if task.last_run_at else None
        is_repeat = not by_hand and in_a_row > 1 and previous is not None and start_time - previous < REPEATED_FAILURE_WINDOW
        # Decided before this failure is logged: the streak so far is the runs that failed before it.
        deferred = defer_alert(repos.session, task, exc)

        end_time = datetime.now(UTC)
        duration_ms = int((end_time - start_time).total_seconds() * 1000)

        # Log failed execution
        repos.scheduled_task_executions.log_execution(
            task_id=task.id,
            group_id=task.group_id,
            status="failed",
            executed_at=start_time,
            duration_ms=duration_ms,
            error_message=error_message,
            error_traceback=error_traceback,
        )

        # Update task state with incremented failure count
        repos.scheduled_tasks.update_execution_state(
            task_id=task.id,
            last_run_at=start_time,
            last_status="failed",
            last_duration_ms=duration_ms,
            failure_count=in_a_row,
        )

        # Still recalculate next_run_at so the task keeps retrying on schedule (a one-off has no other time to try)
        next_run = ScheduledTasksRepository.upcoming_run(task.schedule_type, task.schedule_config)
        if next_run or task.schedule_type == "once":
            repos.scheduled_tasks.update_next_run(task.id, next_run)

        # Emit failed event — saying how many runs in a row have failed and whether this was a network blip, so
        # alerts (workspace_alerts, the bell) can wait out a passing timeout instead of announcing every one.
        document_data = event.document_data
        if isinstance(document_data, EventScheduledTaskData):
            document_data = document_data.model_copy(
                update={
                    "consecutive_failures": in_a_row,
                    "transient": is_transient_network_error(exc),
                    "alert_deferred": deferred,
                    "last_status": "failed",
                    "error_message": error_message[:500],
                }
            )
        event_bus.dispatch(
            integration_id="scheduled_tasks",
            group_id=task.group_id,
            event_type=EventTypes.scheduled_task_failed,
            document_data=document_data,
            message=f"Scheduled task '{task.name}' failed: {error_message}",
            covered_by=(EventTypes.scheduled_task_failed.name,) if is_repeat else (),
            entity_id=task.id,
            entity_type="scheduled_task",
        )
