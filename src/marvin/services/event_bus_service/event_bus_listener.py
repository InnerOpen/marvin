"""
This module defines the base class and concrete implementations for event listeners
within the Marvin application's event bus system.

Event listeners are responsible for:
1. Identifying relevant subscribers (e.g., webhook configurations) for a given event.
2. Publishing the event data to these subscribers using an appropriate publisher
   (e.g., `WebhookPublisher`).

The module includes:
- `EventListenerBase`: An abstract base class defining the event listener interface
  and providing context managers for resource management (DB sessions, repositories).
- `WebhookEventListener`: A listener that finds scheduled webhooks relevant to an event
  (specifically `webhook_task` events), potentially processes data based on webhook
  type, and publishes to the webhook URLs.
"""

import contextlib  # For contextmanager decorator
from abc import ABC, abstractmethod  # For abstract base classes
from collections.abc import Generator  # For generator type hints
from datetime import UTC, datetime, timedelta  # For datetime operations
from logging import Logger
from typing import Any, ClassVar, cast  # For type casting

from fastapi.encoders import jsonable_encoder  # For encoding Pydantic models to JSON-compatible dicts
from pydantic import UUID4  # For UUID type hinting
from sqlalchemy import or_, select  # For SQLAlchemy select statements

# from sqlalchemy import func # `func` was imported but not used
from sqlalchemy.orm.session import Session  # SQLAlchemy session type

# Marvin specific imports
from marvin.core.root_logger import get_logger  # Application logger
from marvin.db.db_setup import session_context  # Context manager for DB sessions
from marvin.db.models.groups.webhooks import GroupWebhooksModel  # , Method # Method enum not directly used here
from marvin.repos.repository_factory import AllRepositories  # Central repository access
from marvin.schemas.group.webhook import WebhookRead  # Schema for reading webhook configurations
from marvin.services.publish_visibility import is_publishable_type, item_served_to_sites, item_visible_to_sites  # What the publishing API serves
from marvin.services.webhooks.all_webhooks import AllWebhooks, get_webhooks  # For accessing webhook runners

from .event_types import (  # Core event system types
    Event,
    EventOperation,
    EventScheduledTaskData,
    EventTypes,
    EventWebhookData,
    WebhookMode,
    event_entity,
)
from .publisher import PublisherLike, WebhookPublisher  # Publisher implementations


def _platform_event(event: Event) -> bool:
    """A platform-scope event (services/events/event_catalog.py): a sign-up, a password reset, a workspace or personal
    token change… It's stored under the workspace it touched, but it isn't the workspace's: no subscription a
    workspace admin can make — webhook, integration action, workflow, email — hears it. Checked here, as the event is
    sent, so a subscription made before the routes refused platform events is covered too."""
    from marvin.services.events.event_catalog import is_platform_event

    return is_platform_event(event.event_type.name)


# A scheduled task that fails again within this long of its last run is logged once, not every run.
REPEATED_FAILURE_WINDOW = timedelta(hours=23)


class EventListenerBase(ABC):
    """
    Abstract base class for event listeners.

    Provides a common structure for event listeners, including initialization
    with a group ID and a publisher, and abstract methods for retrieving
    subscribers and publishing to them. It also includes context managers
    for ensuring database sessions and repository access.
    """

    _logger: Logger | None = None

    _session: Session | None = None
    """Optional pre-existing SQLAlchemy session."""
    _repos: AllRepositories | None = None
    """Optional pre-existing AllRepositories instance."""
    _webhooks: AllWebhooks | None = None  # Added for WebhookEventListener consistency
    """Optional pre-existing AllWebhooks instance."""

    def __init__(self, group_id: UUID4, publisher: PublisherLike) -> None:
        """
        Initializes the EventListenerBase.

        Args:
            group_id (UUID4): The ID of the group this listener is associated with.
                              Events processed may be scoped to this group.
            publisher (PublisherLike): An instance of a publisher (e.g., WebhookPublisher)
                                       used to send out notifications.
        """
        self.group_id: UUID4 = group_id
        """The group ID this listener is primarily concerned with."""
        self.publisher: PublisherLike = publisher
        """The publisher instance used to dispatch events."""
        # Initialize private attributes for lazy loading of resources
        self._session = None
        self._repos = None
        self._webhooks = None  # Initialize webhooks attribute

    @property
    def logger(self) -> Logger:
        """
        Provides access to the Marvin application logger.

        Initializes the logger on first access.
        """
        if not self._logger:
            self._logger = get_logger("event_bus_listener")
        return self._logger

    @abstractmethod
    def get_subscribers(self, event: Event) -> list[Any]:  # Return type can vary by implementation
        """
        Abstract method to get a list of all subscribers for a given event.

        Subclasses must implement this to determine who should receive the event
        (e.g., a list of WebhookRead objects).

        Args:
            event (Event): The event for which to find subscribers.

        Returns:
            list[Any]: A list of subscribers. The type of items in the list
                       depends on the concrete listener implementation.
        """
        ...

    @abstractmethod
    def publish_to_subscribers(self, event: Event, subscribers: list[Any]) -> None:  # Param type matches get_subscribers
        """
        Abstract method to publish the given event to all provided subscribers.

        Subclasses must implement this to define how the event is dispatched
        using `self.publisher`.

        Args:
            event (Event): The event to publish.
            subscribers (list[Any]): A list of subscribers (format depends on listener)
                                     to which the event should be published.
        """
        ...

    @contextlib.contextmanager
    def ensure_session(self) -> Generator[Session, None, None]:
        """
        Ensures a SQLAlchemy session is available within a context.

        If `self._session` was provided during construction (e.g., within an existing
        request-response cycle), that session is yielded. Otherwise, a new session
        is created using `session_context` for the duration of the context, and
        it's automatically closed upon exiting.

        This is crucial for listeners that might operate both within a web request
        (session provided) and in background tasks (session needs to be created).

        Yields:
            Generator[Session, None, None]: The active SQLAlchemy session.
        """
        if self._session is None:
            # If no session exists, create one using the session_context manager
            with session_context() as new_session:
                self._session = new_session  # Store for potential reuse within this listener instance
                yield self._session
                self._session = None  # Clear after use if it was temporary
        else:
            # If a session already exists, yield it directly
            yield self._session

    @contextlib.contextmanager
    def ensure_repos(self, group_id: UUID4) -> Generator[AllRepositories, None, None]:
        """
        Ensures an `AllRepositories` instance is available within a context.

        Uses `ensure_session` to get a database session and then provides an
        `AllRepositories` instance initialized with that session and the given `group_id`.
        If `self._repos` was pre-configured, it's used directly.

        Args:
            group_id (UUID4): The group ID to scope the repositories to.

        Yields:
            Generator[AllRepositories, None, None]: The `AllRepositories` instance.
        """
        if self._repos is None:
            # If no repositories instance exists, create one within an ensured session context
            with self.ensure_session() as current_session:
                self._repos = AllRepositories(current_session, group_id=group_id)
                yield self._repos
                self._repos = None  # Clear after use if temporary
        else:
            # If a repositories instance already exists, yield it
            yield self._repos

    @contextlib.contextmanager
    def ensure_webhooks(self, group_id: UUID4) -> Generator[AllWebhooks, None, None]:
        """
        Ensures an `AllWebhooks` instance is available within a context.

        Uses `ensure_session` to get a database session and then provides an
        `AllWebhooks` instance initialized for the given `group_id`.
        If `self._webhooks` was pre-configured, it's used directly.

        Args:
            group_id (UUID4): The group ID for which to get webhook runners.

        Yields:
            Generator[AllWebhooks, None, None]: The `AllWebhooks` instance.
        """
        if self._webhooks is None:
            # If no webhooks instance exists, create one within an ensured session context
            with self.ensure_session() as current_session:
                self._webhooks = get_webhooks(current_session, group_id=group_id)
                yield self._webhooks
                self._webhooks = None  # Clear after use if temporary
        else:
            yield self._webhooks


def _resolve_webhook_headers(webhook_config: "WebhookRead", group_id) -> dict[str, str] | None:
    """Resolve {{SLUG}} references in webhook headers using the configured secret backend."""
    raw = getattr(webhook_config, "headers", None) or getattr(webhook_config, "headers_json", None)
    if not raw:
        return None
    from marvin.services.secrets.resolver import resolve_dict

    return resolve_dict(raw, group_id)


def _daily_run_in(first: datetime, start: datetime, end: datetime) -> bool:
    """Whether a run that repeats daily from `first` falls in [start, end)."""
    first = first if first.tzinfo else first.replace(tzinfo=UTC)
    days = max(0, -((first - start) // timedelta(days=1)))  # whole days from `first` to the first run not before `start`
    return first + timedelta(days=days) < end


class WebhookEventListener(EventListenerBase):
    """
    Event listener that handles events by triggering configured group webhooks.

    It specifically listens for `EventTypes.webhook_task` events, which are expected
    to carry `EventWebhookData` detailing a time range. It then finds scheduled
    webhooks within that time range for the group and publishes event data to them.
    It can also invoke registered functions based on `webhook.webhook_type` to generate
    dynamic data for the webhook payload.
    """

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the WebhookEventListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group whose webhooks will be processed.
        """
        super().__init__(group_id, WebhookPublisher())  # Uses WebhookPublisher for dispatching

    def get_subscribers(self, event: Event) -> list[WebhookRead]:
        """
        Retrieves a list of webhooks that should receive this event.

        This method handles two types of webhook triggers:
        1. Scheduled webhooks (`EventTypes.webhook_task`) - time-based triggers
        2. Event-subscribed webhooks - webhooks that subscribe to specific event types

        Args:
            event (Event): The event to find subscribers for.

        Returns:
            list[WebhookRead]: A list of `WebhookRead` schemas for webhooks that
                               should be triggered by this event.
        """
        if event.event_type == EventTypes.webhook_task and isinstance(event.document_data, EventWebhookData):
            webhook_event_data: EventWebhookData = cast(EventWebhookData, event.document_data)
            scheduled = self.get_scheduled_webhooks(webhook_event_data.webhook_start_dt, webhook_event_data.webhook_end_dt)
            self.logger.debug(f"webhook_task: {len(scheduled)} scheduled webhook(s) in window")
            return scheduled

        if _platform_event(event):
            return []

        # Event-driven: find webhooks subscribed to this event type
        from marvin.db.models.groups.webhook_event_subscriptions import WebhookEventSubscriptionModel

        with self.ensure_session() as session:
            filtered = (
                session.execute(
                    select(GroupWebhooksModel)
                    .join(WebhookEventSubscriptionModel, WebhookEventSubscriptionModel.webhook_id == GroupWebhooksModel.id)
                    .where(
                        GroupWebhooksModel.enabled == True,  # noqa: E712
                        GroupWebhooksModel.group_id == self.group_id,
                        GroupWebhooksModel.webhook_type == WebhookMode.event_driven,
                        WebhookEventSubscriptionModel.event_type == event.event_type.name,
                    )
                )
                .scalars()
                .all()
            )

            if filtered:
                self.logger.info(
                    f"event:{event.event_type.name} → {len(filtered)} webhook(s): " + ", ".join(wh.name or str(wh.id) for wh in filtered)
                )
            else:
                self.logger.debug(f"event:{event.event_type.name} → no webhook subscribers")

            return [WebhookRead.model_validate(wh) for wh in filtered]

    def publish_to_subscribers(self, event: Event, subscribers_webhooks: list[WebhookRead]) -> None:
        """Publish event data to each webhook subscriber."""
        from marvin.services.webhooks.substitution import apply_substitutions

        if event.event_type != EventTypes.webhook_task:
            # Event-driven path
            for webhook_config in subscribers_webhooks:
                self.logger.debug(f"  → firing event-driven webhook '{webhook_config.name}' [{webhook_config.method.name} {webhook_config.url}]")
                resolved_headers = _resolve_webhook_headers(webhook_config, self.group_id)
                payload_override = None
                if webhook_config.custom_payload:
                    ws_name, ws_slug = "", ""
                    try:
                        with self.ensure_repos(self.group_id) as repos:
                            grp = repos.groups.get_one(self.group_id)
                            if grp:
                                ws_name = getattr(grp, "name", "") or ""
                                ws_slug = getattr(grp, "slug", "") or ""
                    except Exception:
                        pass
                    ctx = {
                        "trigger": event.event_type.name,
                        "timestamp": event.timestamp.isoformat() if event.timestamp else "",
                        "workspace_name": ws_name,
                        "workspace_slug": ws_slug,
                    }
                    base = jsonable_encoder(event, exclude_none=True)
                    if "eventType" in base and hasattr(event.event_type, "name"):
                        base["eventType"] = event.event_type.name
                    base["meta"] = apply_substitutions(webhook_config.custom_payload, self.group_id, ctx)
                    payload_override = base
                self.publisher.publish(
                    event,
                    [webhook_config.url],
                    method=webhook_config.method.name,
                    webhook_id=webhook_config.id,
                    group_id=self.group_id,
                    headers=resolved_headers,
                    payload_override=payload_override,
                    webhook_name=webhook_config.name,
                )
            return

        # Scheduled webhook_task path
        if not isinstance(event.document_data, EventWebhookData):
            self.logger.warning(f"WebhookEventListener: unexpected document_data type: {type(event.document_data)}")
            return

        webhook_event_data: EventWebhookData = cast(EventWebhookData, event.document_data)
        now_iso = datetime.now(UTC).isoformat()

        # Build substitution context once — used by all webhooks in this batch
        workspace_name = ""
        workspace_slug = ""
        try:
            with self.ensure_repos(self.group_id) as repos:
                group = repos.groups.get_one(self.group_id)
                if group:
                    workspace_name = getattr(group, "name", "") or ""
                    workspace_slug = getattr(group, "slug", "") or ""
        except Exception:
            pass

        context = {
            "timestamp": now_iso,
            "workspace_name": workspace_name,
            "workspace_slug": workspace_slug,
            "trigger": "scheduled",
        }

        for webhook_config in subscribers_webhooks:
            self.logger.debug(
                f"  → scheduled webhook '{webhook_config.name}' "
                f"[{webhook_config.method.name if webhook_config.method else 'POST'} {webhook_config.url}] "
                f"type={webhook_config.webhook_type.value if webhook_config.webhook_type else 'generic'}"
            )

            handler_data: dict = {}
            webhook_type_name = webhook_config.webhook_type.value if webhook_config.webhook_type else "generic"

            if webhook_event_data.operation == EventOperation.info:
                with self.ensure_webhooks(self.group_id) as webhook_runners:
                    handler = webhook_runners.get_webhook_handler(webhook_type_name)
                    if handler:
                        try:
                            handler_data = handler.info(webhook_config, context)
                        except Exception as e:
                            self.logger.error(f"Error calling .info() for webhook {webhook_config.name} (type={webhook_type_name}): {e}")

            # Mirror event-driven shape: context at top level, stats in data
            clean_payload: dict = {
                "timestamp": now_iso,
                "workspaceId": str(self.group_id),
                "workspaceName": workspace_name,
                "workspaceSlug": workspace_slug,
                "webhookType": webhook_type_name,
            }
            if handler_data:
                clean_payload["documentData"] = handler_data
            if webhook_config.custom_payload:
                clean_payload["meta"] = apply_substitutions(webhook_config.custom_payload, self.group_id, context)

            self.logger.info(
                f"WEBHOOK FIRING: '{webhook_config.name}' "
                f"[{webhook_config.method.name if webhook_config.method else 'POST'} {webhook_config.url}] "
                f"type={webhook_type_name}"
            )
            resolved_headers = _resolve_webhook_headers(webhook_config, self.group_id)
            self.publisher.publish(
                event,
                [webhook_config.url],
                method=webhook_config.method.name,
                webhook_id=webhook_config.id,
                group_id=self.group_id,
                headers=resolved_headers,
                payload_override=clean_payload,
                webhook_name=webhook_config.name,
            )

    def get_scheduled_webhooks(self, start_datetime: datetime, end_datetime: datetime) -> list[WebhookRead]:  # Renamed params
        """
        The enabled scheduled webhooks of the listener's group with a daily run in the window
        (inclusive of start, exclusive of end).

        `scheduled_time` is the first run: the webhook fires then and at the same time of day (UTC) on every
        day after. Event-driven and workflow webhooks have no schedule, whatever time their row still holds.

        Args:
            start_datetime (datetime): The start of the datetime window (inclusive).
            end_datetime (datetime): The end of the datetime window (exclusive).

        Returns:
            list[WebhookRead]: A list of `WebhookRead` schemas for matching scheduled webhooks.
        """
        start, end = start_datetime.astimezone(UTC), end_datetime.astimezone(UTC)
        with self.ensure_session() as session:
            stmt = select(GroupWebhooksModel).where(
                GroupWebhooksModel.enabled == True,  # noqa: E712 - SQLAlchemy specific comparison
                or_(
                    GroupWebhooksModel.webhook_type.is_(None),
                    GroupWebhooksModel.webhook_type.notin_((WebhookMode.event_driven, WebhookMode.workflow)),
                ),
                GroupWebhooksModel.scheduled_time < end,  # its first run has come
                GroupWebhooksModel.group_id == self.group_id,  # Scope to listener's group
            )
            db_webhooks = session.execute(stmt).scalars().all()
            # Today's occurrence is worked out here: date arithmetic in SQL differs between SQLite and Postgres.
            return [WebhookRead.model_validate(w) for w in db_webhooks if _daily_run_in(w.scheduled_time, start, end)]


class BuiltinReaction(EventListenerBase):
    """A reaction Marvin ships in code, as opposed to one a person wired up (workflows, webhooks, emails,
    integration actions). It says what it does (`label`) and which events it reacts to (`reacts_to()`), and
    `get_subscribers` matches on that same set — so what the Events hub lists can't drift from what runs.
    `builtin_reactions()` (end of this module) lists them."""

    label: ClassVar[str]
    """What it does, in a few words ("Queues a site rebuild")."""
    subscriber: ClassVar[str]
    """The subscriber name `get_subscribers` returns; the listener acts on the event itself."""
    REACTS_TO: ClassVar[frozenset[EventTypes]] = frozenset()

    @classmethod
    def reacts_to(cls) -> frozenset[EventTypes]:
        """The events it reacts to."""
        return cls.REACTS_TO

    def get_subscribers(self, event: Event) -> list[str]:
        """Act only on the events it reacts to; cheap check, no DB access."""
        return [self.subscriber] if event.event_type in self.reacts_to() else []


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
        from .publisher import ConsolePublisher  # We don't actually publish anything, but need a publisher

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


class IndexingReactionListener(BuiltinReaction):
    """
    Reaction listener that keeps the RAG index fresh for every registered indexable type.

    Driven entirely by the indexable-type registry (``embeddings_registry``): it reacts to each
    type's index/delete events, (re)embeds on index events (gated per-type via ``should_index``),
    and purges embeddings on delete events. Adding a new indexable type needs NO change here — just
    a ``register_indexable(...)``.

    Deliberately:
      - best-effort: any failure is logged and swallowed, so it can never break a write;
      - a no-op when the workspace has AI disabled or a provider without embeddings;
      - acyclic: it only emits ai_embeddings_reindexed, which re-triggers nothing here.
    """

    def __init__(self, group_id: UUID4) -> None:
        from .publisher import ConsolePublisher  # We act on the event; we don't publish through it.

        super().__init__(group_id, ConsolePublisher())

    label = "Refreshes AI search"
    subscriber = "ai_index"

    @classmethod
    def reacts_to(cls) -> frozenset[EventTypes]:
        """Every registered indexable type's index and delete events."""
        from marvin.services.ai.embeddings_registry import trigger_events

        return frozenset(trigger_events())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services.ai.embeddings_registry import delete_descriptor_for, index_descriptor_for

        del_desc = delete_descriptor_for(event.event_type)
        idx_desc = index_descriptor_for(event.event_type)
        desc = idx_desc or del_desc
        if desc is None:
            return
        entity_id = getattr(event.document_data, desc.id_field, None) or event.entity_id
        if not entity_id:
            self.logger.error(f"IndexingReactionListener: {event.event_type} carried no {desc.id_field}")
            return

        from marvin.services.ai.embeddings import embedder_for, index_entity, purge_embeddings

        # Delete → purge the entity's embeddings; no provider needed.
        if del_desc is not None:
            with self.ensure_session() as session:
                n = purge_embeddings(session, self.group_id, del_desc.entity_type, entity_id)
            self.logger.info(f"Purged {n} embedding chunk(s) for deleted {del_desc.entity_type} {entity_id}")
            return

        # Index → (re)embed, gated by the type's should_index.
        # del_desc handled and returned above; `desc = idx_desc or del_desc` was non-None, so idx_desc holds here.
        assert idx_desc is not None
        from marvin.services.ai.factory import AIDisabledError, get_workspace_ai_provider

        with self.ensure_session() as session:
            # Marvin's built-in embedding model needs no AI provider, so indexing goes on with AI off or unavailable.
            try:
                provider = get_workspace_ai_provider(session, self.group_id)
            except AIDisabledError:
                provider = None
            except Exception as e:
                self.logger.warning(f"IndexingReactionListener: provider unavailable: {e}")
                provider = None
            embedder, model = embedder_for(provider)
            if not model:
                return

            obj = session.get(idx_desc.model, entity_id)
            if not obj or obj.group_id != self.group_id:
                self.logger.warning(f"IndexingReactionListener: {idx_desc.entity_type} {entity_id} not found for this workspace")
                return
            # Read now: index_entity commits, which expires `obj`, and the session is closed by the time the
            # reindexed event is emitted — a detached, expired row can't be read there.
            obj_id = obj.id
            has_index = self._has_index(session, idx_desc.entity_type, entity_id, model)
            if not idx_desc.should_index(obj, event.event_type, has_index):
                return
            # Content gate: a too-thin object (e.g. a bare icon/logo asset) doesn't belong in the
            # semantic index. Skip it — and purge any stale embedding if it just lost its content.
            if not idx_desc.content_ok(obj):
                if has_index:
                    from marvin.services.ai.embeddings import purge_embeddings

                    purge_embeddings(session, self.group_id, idx_desc.entity_type, entity_id, model)
                    session.commit()
                return

            from marvin.services.ai.embeddings import chunks_unchanged, entity_chunks

            text = idx_desc.text(obj)
            # Most saves of a published item don't change what's indexed (a workflow writing metadata,
            # a status flag): skip the embedding call — and the event — when the chunks are identical.
            if chunks_unchanged(session, self.group_id, idx_desc.entity_type, obj_id, model, entity_chunks(text)):
                return
            try:
                chunks = index_entity(session, self.group_id, idx_desc.entity_type, obj_id, text, embedder, model)
            except Exception as e:
                self.logger.warning(f"IndexingReactionListener: embed failed for {idx_desc.entity_type} {entity_id}: {e}")
                return

        verb = "on " + event.event_type.name.split("_", 1)[-1]  # e.g. "on published", "on updated"
        self.logger.info(f"Auto-indexed {idx_desc.entity_type} {entity_id} ({chunks} chunk(s)) {verb}")
        self._emit_reindexed(model, chunks, idx_desc.entity_type, verb, entity_id=obj_id)

    def _has_index(self, session: Session, entity_type: str, entity_id: UUID4, model: str) -> bool:
        """True if this entity already has embedding chunks for the given model."""
        from marvin.db.models.groups.ai_embeddings import AIEmbeddingModel

        return (
            session.query(AIEmbeddingModel).filter_by(group_id=self.group_id, entity_type=entity_type, entity_id=entity_id, model_id=model).first()
            is not None
        )

    def _emit_reindexed(self, model: str, chunks: int, entity_type: str = "entry", verb: str = "on publish", entity_id: UUID4 | None = None) -> None:
        """Surface the auto-index as an ai_embeddings_reindexed event (audit log + notifications), about
        the one item it indexed."""
        from marvin.services.event_bus_service.event_bus_service import EventBusService

        from .event_types import EventAIEmbeddingsData

        try:
            workspace_name = None
            with self.ensure_repos(self.group_id) as repos:
                grp = repos.groups.get_one(self.group_id)
                workspace_name = getattr(grp, "name", None) if grp else None
            EventBusService(bg_tasks=None).dispatch(
                integration_id="ai_operations",
                group_id=self.group_id,
                event_type=EventTypes.ai_embeddings_reindexed,
                document_data=EventAIEmbeddingsData(
                    model_id=model,
                    entities_indexed=1,
                    chunks_indexed=chunks,
                    workspace_id=self.group_id,
                    workspace_name=workspace_name,
                ),
                message=f"Auto-indexed 1 {entity_type} ({chunks} chunks) {verb}",
                entity_id=entity_id,
                entity_type=entity_type if entity_id else None,
            )
        except Exception as e:
            self.logger.error(f"IndexingReactionListener: failed to emit reindexed event: {e}")


class SmartCollectionReactionListener(BuiltinReaction):
    """
    Reaction listener that keeps smart-collection membership in sync.

    When an entry's type or status changes (created / updated / published / unpublished /
    archived / restored / trashed), re-evaluate which of the workspace's smart collections it belongs to
    and add or remove EntryCollections rows accordingly. The read path (renderers-core,
    publishing) is unchanged — it reads junction rows exactly as for a manually-curated
    collection. Declarative rules, imperative materialization, unchanged reads.

    entry_deleted is intentionally omitted: EntryCollections has ON DELETE CASCADE, so the DB
    removes membership automatically. Best-effort — any failure is logged and swallowed, so it
    can never break entry writes.
    """

    label = "Updates smart collections"
    subscriber = "smart_collections"
    REACTS_TO = frozenset(
        {
            EventTypes.entry_created,
            EventTypes.entry_updated,
            EventTypes.entry_published,
            EventTypes.entry_unpublished,
            EventTypes.entry_archived,
            EventTypes.entry_restored,
            EventTypes.entry_trashed,
        }
    )

    def __init__(self, group_id: UUID4) -> None:
        from .publisher import ConsolePublisher  # We act on the event; we don't publish through it.

        super().__init__(group_id, ConsolePublisher())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        entry_id = getattr(event.document_data, "entry_id", None) or event.entity_id
        if not entry_id:
            return

        from marvin.db.models.platform.entries import Entries
        from marvin.services.collections.smart_collections import sync_entry

        with self.ensure_session() as session:
            entry = session.get(Entries, entry_id)
            if not entry or entry.group_id != self.group_id:
                return
            try:
                changed = sync_entry(session, self.group_id, entry)
                if changed:
                    session.commit()
                    self.logger.info(f"Smart collections: synced entry {entry_id} ({changed} membership change(s))")
            except Exception as e:
                session.rollback()
                self.logger.warning(f"SmartCollectionReactionListener: sync failed for entry {entry_id}: {e}")


class MediaEmbedReactionListener(BuiltinReaction):
    """
    Warms the platform-wide media-embed cache when an entry is saved, so the publishing API (which
    never calls a provider) has titles, thumbnails and players for the entry's media links by the time
    the site rebuilds. Runs before the site-rebuild listener for that reason.

    Best-effort: at most ``MAX_URLS`` links per save, only links without a fresh cache row, and any
    failure is logged and swallowed — it can never break a write. Emits nothing.
    """

    label = "Warms the media-embed cache"
    subscriber = "media_embeds"
    REACTS_TO = frozenset({EventTypes.entry_created, EventTypes.entry_updated, EventTypes.entry_published})
    MAX_URLS = 20

    def __init__(self, group_id: UUID4) -> None:
        from .publisher import ConsolePublisher  # We act on the event; we don't publish through it.

        super().__init__(group_id, ConsolePublisher())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        entry_id = getattr(event.document_data, "entry_id", None) or event.entity_id
        if not entry_id:
            return

        from marvin.db.models.platform.entries import Entries
        from marvin.db.models.platform.entry_types import EntryTypes
        from marvin.services.media_embeds.cache import warm
        from marvin.services.media_embeds.extract import entry_embed_urls

        with self.ensure_session() as session:
            entry = session.get(Entries, entry_id)
            if not entry or entry.group_id != self.group_id:
                return
            entry_type = session.get(EntryTypes, entry.entry_type_id) if entry.entry_type_id else None
            urls = entry_embed_urls(entry_type.schema_json if entry_type else None, entry.data_json)
            if not urls:
                return
            try:
                n = warm(session, urls, limit=self.MAX_URLS)
                if n:
                    self.logger.info(f"Media embeds: resolved {n} link(s) for entry {entry_id}")
            except Exception as e:
                session.rollback()
                self.logger.warning(f"MediaEmbedReactionListener: resolving links for entry {entry_id} failed: {e}")


class SiteRebuildReactionListener(BuiltinReaction):
    """
    Requests a static-site rebuild when something a site can fetch from the publishing API changes, so a
    publish, an edit to a live entry, a collection change or a site-settings change reaches the site
    without a workflow. The rule: a change counts only if it changes what the API serves (see
    services/publish_visibility and routes/publish/publishing_controller); when this can't tell, it
    counts — a spare (coalesced) build beats a stale site.

    Requests are coalesced per workspace (services/site_rebuild): a burst of edits becomes one build,
    sent once they go quiet. Ignored as changing nothing a visitor can see: a draft saved, archived,
    trashed or deleted (an entry that was never published, or already in the Trash — so emptying the
    Trash rebuilds nothing), anything done to an entry of a non-publishable type (a newsletter signup
    confirmed), changes to a collection that isn't "Visible to sites" — unless that change is the
    visibility toggle itself — an edit to an asset or resource no site can see (attached to a published
    entry, in a public collection, or the site's logo/favicon), and settings no site renders. An asset or
    resource going into or out of the Trash counts when a site can see it. Off when the workspace turns off
    "Rebuild the site automatically" (preferences.site_auto_rebuild). Best-effort: never breaks the write.
    """

    # Events that can change what a static site renders. Entry-scoped ones count only for a published
    # entry (or one leaving 'published') of a publishable type; an entry delete counts only for one that
    # was published (the event carries the status it had: the row is gone). Collection events count only
    # for a public collection, or one changing visibility. Asset and resource events count only when the
    # publishing API serves the item.
    ENTRY_EVENTS = frozenset(
        {
            EventTypes.entry_created,  # an entry can be created already published
            EventTypes.entry_published,
            EventTypes.entry_unpublished,
            EventTypes.entry_archived,
            EventTypes.entry_trashed,
            EventTypes.entry_updated,
            EventTypes.entry_added_to_collection,
            EventTypes.entry_removed_from_collection,
            EventTypes.entry_tag_attached,
            EventTypes.entry_tag_detached,
            EventTypes.entry_resource_attached,
            EventTypes.entry_resource_detached,
            EventTypes.asset_attached_to_entry,
            EventTypes.asset_detached_from_entry,
        }
    )
    # Counted whatever they carry: nothing in the event says what changed, and a site fetches the thing —
    # the workspace's identity (name, slug), the entry-types list (rendering, capabilities, URL patterns).
    ALWAYS_EVENTS = frozenset(
        {
            EventTypes.workspace_updated,
            EventTypes.entry_type_updated,
            EventTypes.entry_type_deleted,
        }
    )
    # An asset or resource moved into or out of the Trash: counts only when a site can see it (a trashed
    # item is judged by its links, trashed or not — the move is what changes).
    TRASH_EVENTS = {
        EventTypes.asset_trashed: "asset",
        EventTypes.asset_restored: "asset",
        EventTypes.resource_trashed: "resource",
        EventTypes.resource_restored: "resource",
    }
    # An asset or resource edited or deleted for good: counts only when the API serves it (not in the Trash,
    # and a site can see it). A delete asks the flag the event carries — the row is gone.
    ITEM_EVENTS = {
        EventTypes.asset_updated: "asset",
        EventTypes.asset_deleted: "asset",
        EventTypes.resource_updated: "resource",
        EventTypes.resource_deleted: "resource",
    }
    label = "Queues a site rebuild"
    subscriber = "site_rebuild"
    REACTS_TO = (
        ENTRY_EVENTS
        | ALWAYS_EVENTS
        | frozenset({EventTypes.entry_deleted, EventTypes.workspace_settings_changed})
        | frozenset(TRASH_EVENTS)
        | frozenset(ITEM_EVENTS)
        | frozenset({EventTypes.collection_created, EventTypes.collection_updated, EventTypes.collection_deleted})
    )
    # Leaving 'published' is visible even though the entry no longer is — but only when it was published:
    # archiving a draft changes nothing a site serves.
    LEAVING_EVENTS = frozenset({EventTypes.entry_unpublished, EventTypes.entry_archived})
    COLLECTION_EVENTS = frozenset({EventTypes.collection_created, EventTypes.collection_updated, EventTypes.collection_deleted})
    MEMBERSHIP_EVENTS = frozenset({EventTypes.entry_added_to_collection, EventTypes.entry_removed_from_collection})
    # Document-data fields that name the changed thing, for a change line whose message doesn't.
    TITLE_FIELDS = ("entry_title", "collection_name", "resource_name", "name")
    # EventBusMessage stores an empty body as the "generic" placeholder — not a description.
    EMPTY_BODY = "generic"
    # Workspace settings no site renders: a settings change touching only these queues no rebuild. A field
    # counts by its first dotted segment, so "agents" covers every "agents.<slug>[.<field>]" an agent edit names.
    # A denylist on purpose: a setting nobody has classified (a new `site_*` field, say) rebuilds. The site's own
    # settings (`site_*`, name, slug) are what the publishing API's /site serves.
    UNSEEN_SETTINGS = frozenset(
        {
            "audit_overrides",
            "agents",
            "trash_auto_empty_days",
            "notifications",
            "storage",
            "custom_events",
            "first_day_of_week",
            "scheduled_publish_requires_approval",
            "integration_alert_reminder_hours",
            "workflow_max_steps",
            "approval_expires_hours",
            "paid_approvals_per_day",
            "submission_protection_json",
        }
    )

    def __init__(self, group_id: UUID4) -> None:
        from .publisher import ConsolePublisher

        super().__init__(group_id, ConsolePublisher())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        try:
            with self.ensure_session() as session:
                if not self._enabled(session):
                    return
                if not self._visible(session, event):
                    self.logger.debug(f"Site rebuild skipped: {event.event_type.name} changes nothing a site can see")
                    return
                from marvin.services.site_rebuild import request_rebuild

                request_rebuild(
                    session,
                    self.group_id,
                    f"content change: {event.message.body if event.message else event.event_type.name}"[:200],
                    change=self._change(event),
                )
        except Exception as e:
            self.logger.warning(f"SiteRebuildReactionListener: could not queue a rebuild: {e}")

    @classmethod
    def _change(cls, event: Event) -> dict:
        """The line this event adds to the rebuild's "what changed" list, worded like the event log."""
        from marvin.services.site_rebuild import rebuild_change

        message = getattr(event, "message", None)
        body = getattr(message, "body", None)
        label = body if body and body != cls.EMPTY_BODY else getattr(message, "title", None) or event.event_type.name.replace("_", " ").capitalize()
        names = (getattr(event.document_data, field, None) for field in cls.TITLE_FIELDS)
        title = next((n for n in names if isinstance(n, str) and n), None)
        if title and title not in label:
            label = f"{label} — {title}"
        entity_type, entity_id = event_entity(event)
        return rebuild_change(label, event.event_type.name, entity_type, entity_id)

    def _enabled(self, session: Session) -> bool:
        """On unless the workspace turned it off — and only where a rebuild reaches something: with no deploy
        hook or deploy integration on `webhook_triggered`, a queued rebuild would build nothing and only toast."""
        from marvin.services.site_rebuild import auto_rebuild_enabled

        return auto_rebuild_enabled(session, self.group_id)

    def _visible(self, session: Session, event: Event) -> bool:
        """Whether this event changes what a site can see. When it can't tell, it says yes — a spare
        (coalesced) rebuild beats a stale site."""
        if event.event_type in self.COLLECTION_EVENTS:
            return self._collection_visible(session, event)
        if event.event_type == EventTypes.entry_deleted:
            return self._deleted_entry_visible(session, event)
        if event.event_type == EventTypes.workspace_settings_changed:
            changed = getattr(event.document_data, "changed_fields", None)
            return not changed or not {str(f).split(".", 1)[0] for f in changed} <= self.UNSEEN_SETTINGS
        if event.event_type in self.ALWAYS_EVENTS:
            return True
        if event.event_type in self.TRASH_EVENTS or event.event_type in self.ITEM_EVENTS:
            return self._item_visible(session, event)
        return self._entry_visible(session, event)

    def _item_visible(self, session: Session, event: Event) -> bool:
        """An asset or resource event. A trash/restore is judged by the item's links (it is the move that
        changes what the API serves); an edit, or a delete for good, only if the API serves the item."""
        kind = self.TRASH_EVENTS.get(event.event_type) or self.ITEM_EVENTS[event.event_type]
        if event.event_type in (EventTypes.asset_deleted, EventTypes.resource_deleted):
            # The row is gone: the delete recorded whether it was served. An older event, or one without it, counts.
            served = getattr(event.document_data, "visible_to_sites", None)
            return served is None or bool(served)
        item_id = getattr(event.document_data, f"{kind}_id", None) or event.entity_id
        if not item_id:
            return True
        from marvin.db.models.platform import Assets, Resources

        row = session.get(Assets if kind == "asset" else Resources, item_id)
        if row is None:
            return True
        if event.event_type in self.TRASH_EVENTS:
            return item_visible_to_sites(session, kind, row)
        return item_served_to_sites(session, kind, row)

    def _entry_visible(self, session: Session, event: Event) -> bool:
        entry_id = getattr(event.document_data, "entry_id", None) or event.entity_id
        if not entry_id:
            return True
        from marvin.db.models.platform.entries import Entries

        entry = session.get(Entries, entry_id)
        if entry is None:
            return True
        if entry.entry_type is not None and not is_publishable_type(entry.entry_type):
            return False  # never served, whatever its status
        if event.event_type in self.MEMBERSHIP_EVENTS and not self._collection_public(session, event.document_data):
            return False  # entries list only their public collections
        if entry.status == "published":
            return True
        # An event that took the entry out of 'published' is visible too: an update, trash or archive whose
        # diff says it was published. Unpublish/archive with no status in the diff can't be told: it counts.
        before = getattr(event.document_data, "before", None) or {}
        if "status" in before:
            return before["status"] == "published"
        return event.event_type in self.LEAVING_EVENTS

    def _deleted_entry_visible(self, session: Session, event: Event) -> bool:
        """The row is gone; its type survives by slug in the event, and so does the status it had. Only a
        published entry was on the site — a draft, or one already in the Trash (so every Empty Trash and
        nightly auto-empty), leaves nothing to rebuild. An event without the status can't be told: it counts."""
        slug = getattr(event.document_data, "entry_type", None)
        if slug:
            from marvin.db.models.platform import EntryTypes

            entry_type = session.query(EntryTypes).filter_by(group_id=self.group_id, slug=slug).first()
            if entry_type is not None and not is_publishable_type(entry_type):
                return False
        before = getattr(event.document_data, "before", None) or {}
        return "status" not in before or before["status"] == "published"

    def _collection_visible(self, session: Session, event: Event) -> bool:
        data = event.document_data
        is_public = self._collection_public(session, data, getattr(data, "collection_id", None) or event.entity_id)
        was_public = (getattr(data, "before", None) or {}).get("is_public")
        return is_public or (was_public is not None and bool(was_public) != is_public)

    @staticmethod
    def _collection_public(session: Session, data, collection_id=None) -> bool:
        """The collection's visibility as the event recorded it, else as stored; unknown counts as public."""
        recorded = getattr(data, "is_public", None)
        if recorded is not None:
            return bool(recorded)
        collection_id = collection_id or getattr(data, "collection_id", None)
        if not collection_id:
            return True
        from marvin.db.models.platform import Collections

        collection = session.get(Collections, collection_id)
        return collection is None or bool(collection.is_public)


class AutomationReactionListener(EventListenerBase):
    """Flavor B: run the workspace's *user-configured* automations for a triggering event.

    Where the reaction listeners above are hardcoded (Flavor A — developer-defined), this one loads
    data-defined automations (`WorkspaceAutomationModel`) and runs their `event → conditions →
    actions` pipelines via the automation engine. Best-effort: any failure is logged and swallowed,
    so an automation can never break event dispatch.

    Loop-guard: an automation's `emit_event`/write-back re-dispatches at `reaction_depth + 1`; we
    refuse to react once depth reaches `MAX_REACTION_DEPTH`, so data-defined chains stay finite.
    """

    # Automation lifecycle events drive the chained / on-error trigger types (not the event dropdown).
    _AUTOMATION_EVENT_NAMES = ("automation_ran", "automation_failed")

    def __init__(self, group_id: UUID4) -> None:
        from .publisher import ConsolePublisher  # We act on the event; we don't publish through it.

        super().__init__(group_id, ConsolePublisher())

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.schemas.group.custom_events import PREFIX as CUSTOM_PREFIX
        from marvin.services.automation.engine import MAX_REACTION_DEPTH
        from marvin.services.events.event_catalog import TRIGGERABLE_EVENT_TYPES

        if getattr(event, "reaction_depth", 0) >= MAX_REACTION_DEPTH:
            return []  # loop-guard: a chain has gone deep enough — stop reacting
        if _platform_event(event):
            return []  # none is triggerable today; a workflow is a workspace's, so it never may be
        name = event.event_type.name
        # a custom event is the workspace's own: only a registered one is ever sent (the Emit event step looks it up)
        if name in TRIGGERABLE_EVENT_TYPES or name.startswith(CUSTOM_PREFIX) or name == "incoming_webhook" or name in self._AUTOMATION_EVENT_NAMES:
            return ["automation"]
        return []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services.automation.context import event_context_from_event
        from marvin.services.automation.engine import run_automations_for_event
        from marvin.services.automation.recorder import ExecutionRecorder

        # The event's document_data flattened into `$event.*` (see automation.context) — the same
        # builder a workflow dry run replays a logged event through.
        event_ctx = event_context_from_event(event)
        with self.ensure_session() as session:
            try:
                ran = run_automations_for_event(
                    session,
                    self.group_id,
                    event_ctx,
                    logger=self.logger,
                    recorder=ExecutionRecorder(session, self.group_id),
                )
            except Exception as e:
                session.rollback()
                self.logger.warning(f"AutomationReactionListener: engine error: {e}")
                return
        if ran:
            self.logger.info(f"Ran {ran} automation(s) for {event.event_type.name}")


class ConsoleEventListener(EventListenerBase):
    """
    Event listener that logs all events to the console for debugging.

    This listener is useful during development to see events in real-time
    without needing to configure external webhooks or notification services.
    """

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the ConsoleEventListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group this listener is associated with.
        """
        from .publisher import ConsolePublisher

        super().__init__(group_id, ConsolePublisher())

    def get_subscribers(self, event: Event) -> list[str]:
        """
        Returns a list of subscribers for console logging.

        For ConsoleEventListener, we always return ["console"] to indicate
        that all events should be logged to the console.

        Args:
            event (Event): The event to log.

        Returns:
            list[str]: Always returns ["console"] to log all events.
        """
        from marvin.services.events.event_catalog import INTERNAL_EVENT_TYPES

        if event.event_type.name in INTERNAL_EVENT_TYPES:  # scheduler plumbing stays out of the console
            return []
        return ["console"]

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        """
        Publishes the event to the console logger.

        Args:
            event (Event): The event to log.
            subscribers (list[str]): List of subscribers (ignored, always logs to console).
        """
        # Use the ConsolePublisher to log the event
        self.publisher.publish(event, subscribers)


class EmailEventListener(EventListenerBase):
    """
    Event listener that fires email templates when a matching event occurs.

    Reads EmailEventSubscription rows for the group, resolves recipients,
    and sends email via EmailService._send_db_template.  When no workspace
    subscription exists for an event that has a system template mapping, a
    VirtualEmailSubscription pointing to the system template is used instead.
    """

    def __init__(self, group_id) -> None:
        from .publisher import ConsolePublisher

        super().__init__(group_id, ConsolePublisher())

    def get_subscribers(self, event: Event) -> list[Any]:
        from marvin.services.email.system_email_events import SENT_DIRECTLY, get_template_type_for_event, system_email_route

        if event.event_type == EventTypes.webhook_task:
            return []

        name = event.event_type.name
        # A platform event (a sign-up, a password reset…) is the platform's, not the workspace it's stored under:
        # none of the workspace's subscriptions hears it — only Marvin's own email for it (the welcome email).
        platform = _platform_event(event)

        with self.ensure_repos(self.group_id) as repos:
            # A platform event dispatched with no workspace (backup_failed) has no workspace subscribers: the
            # repository only scopes by group when it has one, and would otherwise match every workspace's.
            workspace_subs = (
                repos.email_event_subscriptions.multi_query({"event_type": name, "enabled": True}) if self.group_id and not platform else []
            )
            # A connection's "working again" notice also goes to every email route that delivered its alert.
            from marvin.db.models.groups.email_event_subscriptions import EmailEventSubscriptionModel
            from marvin.services.integrations.errors import resolved_channel_rows

            delivered = resolved_channel_rows(repos.session, self.group_id, event, EmailEventSubscriptionModel, "email")
            if delivered:
                known = {sub.id for sub in workspace_subs}
                workspace_subs = [*workspace_subs, *(row for row in delivered if row.id not in known)]

            # Marvin's own email for the event (invitation, welcome): a connected workspace template of its type
            # replaces it — and then only those send; with none, the enabled system template sends instead of every
            # subscription. One that carries a live link (the invitation) is sent by the code that mints the link,
            # not from here.
            route = system_email_route(repos.session, self.group_id, name)
            if route is None:
                return workspace_subs
            template_type = get_template_type_for_event(name)
            if template_type in SENT_DIRECTLY:
                return []
            self.logger.info(f"EmailEventListener: Marvin's '{template_type}' email for {name} ({len(route)} template(s))")
            return route

    def publish_to_subscribers(self, event: Event, subscribers: list[Any]) -> None:
        from marvin.db.models.groups.email_templates import EmailTemplateModel
        from marvin.services.email.email_service import EmailService
        from marvin.services.events.event_variables import build_event_variables, enrich_variables

        variables = enrich_variables(build_event_variables(event), self.group_id)
        email_service = EmailService(group_id=str(self.group_id))

        with self.ensure_session() as session:
            for sub in subscribers:
                template = session.get(EmailTemplateModel, sub.template_id)
                if template is not None and template.group_id is not None and str(template.group_id) != str(sub.group_id):
                    # Only this workspace's templates or system ones; never another workspace's.
                    template = None
                if template is None or not template.enabled:
                    self.logger.warning(f"EmailEventListener: template {sub.template_id} not found or disabled")
                    continue

                recipients = self._resolve_recipients(sub, variables, session)
                if not recipients:
                    self.logger.info(f"EmailEventListener: no recipients for subscription {sub.id} (event={event.event_type.name})")
                    continue

                for addr in recipients:
                    try:
                        self.logger.info(f"EmailEventListener: sending template '{template.name}' to {addr} for event {event.event_type.name}")
                        email_service._send_db_template(addr, template, variables)
                    except Exception as exc:
                        self.logger.error(
                            f"EmailEventListener: failed sending to {addr} (template={template.name}, event={event.event_type.name}): {exc}"
                        )

    def _resolve_recipients(self, sub: Any, variables: dict, session) -> list[str]:
        match sub.recipient_type:
            case "event_field":
                field = sub.recipient_field
                if field and field in variables:
                    addr = variables[field]
                    if isinstance(addr, str) and addr and "@" in addr:
                        return [addr]
                    self.logger.warning(
                        f"EmailEventListener: event_field '{field}' resolved to non-email value "
                        f"'{addr}' for subscription {sub.id} — possible misconfiguration, skipping"
                    )
                    return []
                return []
            case "specific":
                if not sub.recipient_email:
                    return []
                return [a.strip() for a in sub.recipient_email.split(",") if a.strip()]
            case "admins":
                from marvin.services.workspace_alerts import admin_emails

                return admin_emails(session, self.group_id)
            case _:
                return []


class AuditLogListener(EventListenerBase):
    """
    Event listener that persists all events to the database for audit trail.

    This listener creates an immutable record of every event that occurs in Marvin,
    enabling event history queries, entity timelines, and user activity tracking.
    It should be registered first in the listener chain to ensure events are
    persisted even if subsequent listeners fail.
    """

    def __init__(self, group_id: UUID4) -> None:
        """
        Initializes the AuditLogListener for a specific group.

        Args:
            group_id (UUID4): The ID of the group this listener is associated with.
        """
        from .publisher import AuditLogPublisher

        super().__init__(group_id, AuditLogPublisher())

    def get_subscribers(self, event: Event) -> list[str]:
        """
        Returns a list of subscribers for audit logging.

        Args:
            event (Event): The event to persist.

        Returns:
            list[str]: ["database"] to persist the event, or [] when this workspace doesn't audit its type.
        """
        # The catalog declares each type's default (`audited`); a workspace admin may override it per type
        # (services/events/audit_settings.py). Locked (security) types and types without a catalog entry are
        # always audited, and so is everything if the workspace's setting can't be read.
        from marvin.services.events.audit_settings import is_audited

        if not is_audited(self.group_id, event.event_type.name):
            return []
        if any(is_audited(self.group_id, name) for name in event.covered_by):
            return []  # already in the log under that type
        return ["database"]

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        """
        Publishes the event to the audit log database.

        Args:
            event (Event): The event to persist.
            subscribers (list[str]): List of subscribers (ignored, always persists to database).
        """
        # Use the AuditLogPublisher to persist the event
        self.publisher.publish(event, subscribers)


class IntegrationEventListener(EventListenerBase):
    """Runs integration actions wired to events (the integration_event_subscriptions table).

    This is how integrations are *consumed*: connect an integration's action to an event type and
    it fires whenever that event happens — the same subscribe-to-an-event model webhooks
    and email use. The provider runs directly (no publisher), so there's no channel indirection.
    """

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # runs provider actions directly; no publisher

    def get_subscribers(self, event: Event) -> list[dict]:
        if event.event_type == EventTypes.webhook_task or _platform_event(event):
            return []

        from marvin.db.models.groups.integration_event_subscriptions import IntegrationEventSubscriptionModel
        from marvin.db.models.groups.integrations import IntegrationModel

        event_name = event.event_type.name
        subs: list[dict] = []
        with self.ensure_session() as session:
            rows = (
                session.query(IntegrationEventSubscriptionModel)
                .filter(
                    IntegrationEventSubscriptionModel.group_id == self.group_id,
                    IntegrationEventSubscriptionModel.event_type == event_name,
                    IntegrationEventSubscriptionModel.enabled.is_(True),
                )
                .all()
            )
            # A connection's "working again" notice also goes to every route that delivered its alert.
            from marvin.services.integrations.errors import resolved_channel_rows

            known = {row.id for row in rows}
            rows += [
                row
                for row in resolved_channel_rows(session, self.group_id, event, IntegrationEventSubscriptionModel, "integration")
                if row.id not in known
            ]
            for row in rows:
                integ = session.get(IntegrationModel, row.integration_id)
                if not integ or not integ.enabled:
                    continue
                # Snapshot everything needed so publish_to_subscribers is session-independent.
                subs.append(
                    {
                        "integration_id": integ.id,
                        "name": integ.name,
                        "provider": integ.provider,
                        "config": integ.config or {},
                        "secret_ref": integ.secret_ref,
                        "action": row.action,
                        "args": row.args or {},
                    }
                )
        if subs:
            self.logger.debug(f"event:{event_name} → {len(subs)} integration action(s)")
        return subs

    def publish_to_subscribers(self, event: Event, subscribers: list[dict]) -> None:
        if not subscribers:
            return

        try:
            from marvin.services.integrations import IntegrationContext, build_http, get_provider
        except ImportError:
            return
        from marvin.services.integrations import errors
        from marvin.services.integrations.alert_routing import needs_approval
        from marvin.services.secrets.resolver import resolve_secret

        ctx_data = self._event_context(event)
        # Loop guard: delivering an integration alert never opens, bumps or resolves one — a broken
        # Slack connection must not alert about itself through itself.
        track = event.event_type.name not in errors.ALERT_EVENTS
        for sub in subscribers:
            try:
                provider = get_provider(sub["provider"])
            except KeyError:
                self.logger.warning(f"integration provider '{sub['provider']}' not installed; skipping")
                continue
            if needs_approval(provider.get_action(sub["action"])):
                # Nobody is there to approve a run an event starts (a row stored before this was refused, or by a preset).
                self.logger.warning(f"integration '{sub['name']}' action '{sub['action']}' needs a person's approval; not run on an event")
                continue
            secret = resolve_secret(sub["secret_ref"], self.group_id) if sub["secret_ref"] else None
            ctx = IntegrationContext(config=sub["config"], secret=secret, logger=self.logger, http=build_http())
            args = self._template(sub["args"], ctx_data)
            try:
                out = provider.run_action(sub["action"], args, ctx)
                self.logger.info(f"integration '{sub['name']}' ran '{sub['action']}' on {event.event_type.name}")
            except Exception as e:  # noqa: BLE001 — one action failing must not affect the others
                self.logger.warning(f"integration '{sub['name']}' action '{sub['action']}' failed: {e}")
                if track:
                    # An action that hands work off (a site rebuild's deploy): the hand-off failed, which is what Results shows.
                    self._record_hand_off(sub, provider, args, ctx_data, error=errors.redact(str(e), errors.secret_values(secret)))
                    # Connection scope: the provider's notify only — no entry to review, nothing to retry.
                    errors.connection_failed(
                        self.group_id, sub.get("integration_id"), provider, sub["action"], e, source="subscription", secrets=(secret,)
                    )
                continue
            if track:  # an action that hands work off: it is in flight now, until the other side reports back
                self._record_hand_off(sub, provider, args, ctx_data, out=out if isinstance(out, dict) else {})
                errors.connection_succeeded(self.group_id, sub.get("integration_id"))

    def _record_hand_off(self, sub: dict, provider, args: dict, ctx_data: dict, *, out: dict | None = None, error: str | None = None) -> None:
        """Keep the hand-off an event subscription just made (Settings › Automation › Results), as a workflow's integration step does:
        no workflow, and an entry only when the event is about one. Never raises."""
        from marvin.services import automation_results

        entry_id = ctx_data.get("entry_id") or (ctx_data.get("entity_id") if ctx_data.get("entity_type") == "entry" else None)
        automation_results.track_direct(
            self.group_id, sub.get("integration_id"), provider, sub["action"], args, out=out, error=error, event={"entry_id": entry_id}
        )

    def _event_context(self, event: Event) -> dict:
        """{{placeholder}} values for action args: the names email templates use (build_event_variables), an unset field
        as empty, the camelCase spellings of the fields, `message`, and `title` for an entry."""
        from marvin.services.events.event_variables import build_event_variables

        data: dict = {}
        try:
            data = build_event_variables(event)
            if event.document_data is not None:
                for by_alias in (False, True):
                    for key, value in jsonable_encoder(event.document_data, by_alias=by_alias).items():
                        data.setdefault(key, "" if value is None else value)
        except Exception as e:  # noqa: BLE001 — templating context is best-effort
            self.logger.warning(f"integration placeholders for {event.event_type.name} could not all be built: {e}")
        data.setdefault("event_type", event.event_type.name)
        if event.entity_id is not None:
            data.setdefault("entity_id", str(event.entity_id))
        if event.entity_type is not None:
            data.setdefault("entity_type", event.entity_type)
        if event.message:
            body = "" if event.message.body == "generic" else event.message.body  # "generic" stands for no body
            data["message_body"] = body
            data.setdefault("message", body or event.message.title)  # never blank: a chat post refuses an empty message
        if "entry_title" in data:
            data.setdefault("title", data["entry_title"])
        return data

    @staticmethod
    def _template(args: dict, ctx: dict):
        """Substitute {{field}} placeholders in string args with event-context values."""
        import re

        def render(value):
            if isinstance(value, str):
                return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(ctx.get(m.group(1), m.group(0))), value)
            if isinstance(value, dict):
                return {k: render(v) for k, v in value.items()}
            if isinstance(value, list):
                return [render(v) for v in value]
            return value

        return {k: render(v) for k, v in (args or {}).items()}


class PlatformAlertListener(EventListenerBase):
    """Sends platform events past the bell — email, chat — as Admin → Platform alerts says
    (services/platform_alerts.py). Once per dispatched event, whatever workspace it's stored under; any
    event type that can't alert costs one set lookup."""

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # sends directly; no publisher

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.services import platform_alerts

        if event.event_type.name not in platform_alerts.ALERT_EVENT_TYPES:
            return []
        with self.ensure_session() as session:
            settings = platform_alerts.load(session)
        return ["platform_alerts"] if settings.enabled_kind(event.event_type.name, platform_alerts.event_data(event)) else []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services import platform_alerts

        with self.ensure_session() as session:
            platform_alerts.deliver(session, event)


class WorkspaceAlertListener(EventListenerBase):
    """Sends the workspace's own failures past the bell — email, chat — as Settings → Automation →
    Notifications says (services/workspace_alerts.py): once per incident, and a note when it works again.
    Never a platform event or one without a workspace; any other event type costs one set lookup."""

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # sends directly; no publisher

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.services import workspace_alerts

        return ["workspace_notifications"] if workspace_alerts.wants(self.group_id, event) else []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services import workspace_alerts

        with self.ensure_session() as session:
            workspace_alerts.deliver(session, self.group_id, event)


class PushNotificationListener(EventListenerBase):
    """Pushes what the bell asks a person to act on — an AI approval, a form submission, a scheduled publish
    that's waiting — to the devices of the people it's for (services/push_notifications.py). Inert unless Web
    Push is configured; any other event type costs one set lookup."""

    def __init__(self, group_id: UUID4) -> None:
        super().__init__(group_id, cast(Any, None))  # sends directly; no publisher

    def get_subscribers(self, event: Event) -> list[str]:
        from marvin.services import push_notifications

        return ["web_push"] if push_notifications.wants(self.group_id, event) else []

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services import push_notifications

        with self.ensure_session() as session:
            push_notifications.deliver(session, self.group_id, event)


BUILTIN_REACTIONS: tuple[type[BuiltinReaction], ...] = (
    ScheduledTaskListener,
    IndexingReactionListener,
    MediaEmbedReactionListener,
    SiteRebuildReactionListener,
    SmartCollectionReactionListener,
)
"""Every built-in reaction, in the order EventBusService runs them."""


def builtin_reactions(event_type: EventTypes | str) -> list[tuple[str, type[BuiltinReaction]]]:
    """The built-in reactions to an event type (a member or its name), as (label, listener class) pairs."""
    name = getattr(event_type, "name", event_type)
    return [(cls.label, cls) for cls in BUILTIN_REACTIONS if name in {e.name for e in cls.reacts_to()}]
