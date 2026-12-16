"""Fixtures and helpers that several test modules share, first written for ``test_social_comment_trigger``."""

from datetime import timedelta

from fastapi.encoders import jsonable_encoder

from marvin.services.automation.context import event_context
from marvin.services.integrations.social_engagement import Settings, run_engagement
from tests import _social_engagement as se

NOW, item, rule, state = se.NOW, se.item, se.rule, se.state
ws, nets, _types = se.ws, se.nets, se._types  # the fake networks and the workspace, as the engine's own tests have them

EVENTS_ONLY = Settings()
LATER = NOW + timedelta(minutes=10)


def fresh(cid, text="Is this in stock?", **kw):
    """An item written after the first poll (at NOW): what the trigger announces."""
    return item(cid, text, **{"age_hours": -0.05, **kw})


class Bus:
    """What the engine dispatches to: records the events (and fails on the ids it is told to)."""

    def __init__(self, fail_on=()):
        self.sent: list[dict] = []
        self.fail_on = set(fail_on)

    def dispatch(self, **kw):
        if kw["document_data"].id in self.fail_on:
            raise RuntimeError("the bus is down")
        self.sent.append(kw)

    @property
    def ids(self):
        return [k["document_data"].id for k in self.sent]


def poll(ws, bus, settings=EVENTS_ONLY, now=LATER):
    return run_engagement(ws.session, ws.gid, settings, now=now, event_bus=bus)


def first_poll(ws, bus, settings=EVENTS_ONLY):
    """The poll that only notes what is already there (at NOW)."""
    return poll(ws, bus, settings, now=NOW)


def ctx_of(sent: dict) -> dict:
    """The `event` a workflow starting on this dispatch reads (the reaction listener's own builder)."""
    document = jsonable_encoder(sent["document_data"], by_alias=False)
    return event_context(sent["event_type"].name, document, entity_id=sent["entity_id"], entity_type=sent["entity_type"])
