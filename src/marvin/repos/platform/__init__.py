"""Platform repositories."""

from .api_clients import APIClientsRepository
from .assets import AssetsRepository
from .collections import CollectionsRepository
from .entries import EntriesRepository
from .entry_types import EntryTypesRepository
from .event_log import EventLogRepository
from .resources import ResourcesRepository
from .scheduled_tasks import ScheduledTaskExecutionLogRepository, ScheduledTasksRepository
from .tags import TagsRepository

# isort: split
# END: PLATFORM_REPO_IMPORTS

__all__ = [
    "APIClientsRepository",
    "AssetsRepository",
    "CollectionsRepository",
    "EntriesRepository",
    "EntryTypesRepository",
    "EventLogRepository",
    "ResourcesRepository",
    "ScheduledTaskExecutionLogRepository",
    "ScheduledTasksRepository",
    "TagsRepository",
    # END: PLATFORM_REPO_ALL
]
