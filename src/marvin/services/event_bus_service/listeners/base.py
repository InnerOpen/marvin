"""What every event listener shares: the interface, its database session, and the built-in reaction base."""

import contextlib
from abc import ABC, abstractmethod
from collections.abc import Generator
from logging import Logger
from typing import Any, ClassVar

from pydantic import UUID4
from sqlalchemy.orm.session import Session

from marvin.core.root_logger import get_logger
from marvin.db.db_setup import session_context
from marvin.repos.repository_factory import AllRepositories
from marvin.services.event_bus_service.event_types import Event, EventTypes
from marvin.services.event_bus_service.publisher import PublisherLike


def _platform_event(event: Event) -> bool:
    """A platform-scope event (services/events/event_catalog.py): a sign-up, a password reset, a workspace or personal
    token change… It's stored under the workspace it touched, but it isn't the workspace's: no subscription a
    workspace admin can make — webhook, integration action, workflow, email — hears it. Checked here, as the event is
    sent, so a subscription made before the routes refused platform events is covered too."""
    from marvin.services.events.event_catalog import is_platform_event

    return is_platform_event(event.event_type.name)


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
