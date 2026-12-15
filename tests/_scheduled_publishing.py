"""Fixtures and helpers that several test modules share, first written for ``test_scheduled_publishing``."""

from types import SimpleNamespace

from marvin.services.scheduled_tasks.handlers.publishing import PublishScheduledEntriesHandler


def run_task(workspace_id, handler=PublishScheduledEntriesHandler, **config):
    events: list[dict] = []
    task = SimpleNamespace(group_id=workspace_id, task_config=config)
    summary = handler().execute(task, SimpleNamespace(dispatch=lambda **kw: events.append(kw)))
    return summary, events
