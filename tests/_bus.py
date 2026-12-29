"""A stand-in event bus for tests that hand one to the code under test.

    bus = SpyBus()
    service = SomeService(session, gid, event_bus=bus)
    ...
    assert bus.types() == ["entry_created"]

It records every `dispatch` as its keyword arguments, in order, and never raises. A test that patches the *class*
(`EventBusService`) and so gets a new bus per call collects into a list of its own instead.
"""


class SpyBus:
    def __init__(self, *args, **kwargs) -> None:
        self.events: list[dict] = []

    def dispatch(self, **kw) -> None:
        self.events.append(kw)

    def types(self) -> list:
        return [e["event_type"] for e in self.events]

    def of(self, event_type) -> list[dict]:
        return [e for e in self.events if e["event_type"] == event_type]
