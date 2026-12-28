"""The dashboard's Recent activity line for an event: an entry's event says which entry (its body), the others keep their title."""

from types import SimpleNamespace

import pytest

from marvin.routes.platform.stats_controller import _event_message


def _event(event_type, message):
    return SimpleNamespace(event_type=event_type, event_data={"message": message} if message is not None else {})


@pytest.mark.parametrize(
    ("event", "line"),
    [
        (
            _event("entry_updated", {"title": "Entry Updated", "body": "Entry 'Runner on lowburnstudio-studio' updated"}),
            "Entry 'Runner on lowburnstudio-studio' updated",
        ),
        (_event("entry_created", {"title": "Entry Created", "body": "Entry 'Hello' created"}), "Entry 'Hello' created"),
        (_event("entry_updated", {"title": "Entry Updated"}), "Entry Updated"),  # no body: the title, as before
        (
            _event("webhook_failed", {"title": "Webhook failed", "body": "Long text with a stack trace"}),
            "Webhook failed",
        ),  # another event keeps its title
        (_event("workflow_run_failed", {"body": "Only a body"}), "Only a body"),
        (_event("entry_published", "A plain string"), "A plain string"),
        (_event("entry_deleted", None), "Entry deleted"),
    ],
)
def test_the_dashboard_line_of_an_event(event, line):
    assert _event_message(event) == line
