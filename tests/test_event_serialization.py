"""An event is stored and sent with its type's name, and a bodiless one renders no placeholder word."""

from fastapi.encoders import jsonable_encoder

from marvin.services.event_bus_service.event_types import Event, EventBusMessage, EventTypes
from marvin.services.events.event_variables import build_event_variables


def _event() -> Event:
    return Event(
        message=EventBusMessage.from_type(EventTypes.entry_published, body=""),
        event_type=EventTypes.entry_published,
        integration_id="t",
        document_data=None,
    )


def test_an_event_is_encoded_with_its_type_name():
    assert jsonable_encoder(_event())["eventType"] == "entry_published"


def test_a_bodiless_event_renders_an_empty_body():
    assert build_event_variables(_event())["message_body"] == ""
