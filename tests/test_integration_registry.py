"""Unit tests for the integration provider registry (services/integrations).

Integrations are an optional, plugin-only feature: the provider contract lives in the standalone
``marvin_integration_sdk`` package, which Marvin core does not depend on. These tests exercise the
core mechanics Marvin owns — entry-point discovery, the orphaned-row read path, the event-listener
action dispatcher, and capability handler ordering. They require the SDK to construct fixtures, so
the whole module skips cleanly when no integration package is installed.

Provider-specific behaviour (rss parsing, vercel check logic) lives with each provider's own repo
and is tested there, not here.
"""

import logging
import uuid
from types import SimpleNamespace

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")


_LOG = logging.getLogger("test")


def test_orphaned_row_reads_as_unavailable():
    # A row whose provider package isn't installed must surface as unavailable, not a stale status.
    from marvin.routes.groups.integrations_controller import _to_read

    row = SimpleNamespace(
        id=uuid.uuid4(),
        provider="ghost_provider",
        name="Ghost",
        slug="ghost",
        enabled=True,
        config=None,
        secret_ref=None,
        status="ok",
        last_checked_at=None,
        last_error=None,
        error_overrides=None,
    )
    read = _to_read(row)
    assert read.status == "unavailable"
    assert "not installed" in (read.last_error or "")


def test_entry_point_discovery_is_resilient(monkeypatch):
    # A good plugin registers (with its distribution version); a broken one is reported failed and
    # skipped — it must not take down discovery of the others.
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider

    import marvin.services.integrations.loader as loader

    class _GoodProvider(IntegrationProvider):
        slug = "test_good"
        name = "Test Good"

    def _boom():
        raise RuntimeError("boom")

    class _EP:
        def __init__(self, name, fn, dist):
            self.name, self._fn, self.dist = name, fn, dist

        def load(self):
            return self._fn()

    class _Dist:
        def __init__(self, name, version):
            self.name, self.version = name, version

    eps = [
        _EP("good", lambda: _GoodProvider, _Dist("marvin-integration-good", "1.2.3")),
        _EP("bad", _boom, _Dist("marvin-integration-bad", "0.1")),
    ]
    monkeypatch.setattr(loader.importlib_metadata, "entry_points", lambda group=None: eps)
    try:
        reports = {r.name: r for r in loader._load_entry_points()}
        assert reports["good"].ok
        assert reports["good"].slugs == ["test_good"]
        assert reports["good"].version == "1.2.3"
        assert not reports["bad"].ok
        assert "boom" in (reports["bad"].error or "")
        assert "test_good" in INTEGRATION_REGISTRY
    finally:
        INTEGRATION_REGISTRY.pop("test_good", None)


def test_event_listener_runs_action_with_templated_args():
    # The core "consume integration via events" mechanism: a connected action fires when its event
    # does, with {{field}} placeholders filled from the event.
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction, register_provider

    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener

    calls: list = []

    class _RecorderProvider(IntegrationProvider):
        slug = "recorder"
        name = "Recorder"
        actions = (ProviderAction(key="do", label="Do"),)

        def run_action(self, key, args, ctx):
            calls.append((key, args))
            return {"ok": True}

    register_provider(_RecorderProvider)

    try:
        listener = IntegrationEventListener(group_id=uuid.uuid4())
        sub = {
            "name": "My Slack",
            "provider": "recorder",
            "config": {},
            "secret_ref": None,
            "action": "do",
            "args": {"text": "New: {{title}} ({{entity_type}})"},
        }
        listener.publish_to_subscribers(_entry_published(title="Hello World"), [sub])
        assert calls == [("do", {"text": "New: Hello World (entry)"})]
    finally:
        INTEGRATION_REGISTRY.pop("recorder", None)


def _entry_published(title: str, body: str = "", **data):
    """A real event, as the bus builds it: a typed payload and a message object."""
    from marvin.services.event_bus_service.event_types import (
        Event,
        EventBusMessage,
        EventDocumentType,
        EventEntryData,
        EventOperation,
        EventTypes,
    )

    entry_id, workspace_id = uuid.uuid4(), uuid.uuid4()
    return Event(
        message=EventBusMessage.from_type(EventTypes.entry_published, body),
        event_type=EventTypes.entry_published,
        integration_id="test",
        document_data=EventEntryData(
            document_type=EventDocumentType.entry,
            operation=EventOperation.update,
            entry_id=entry_id,
            entry_title=title,
            workspace_id=workspace_id,
            workspace_name="Field Notes",
            **data,
        ),
        workspace_id=workspace_id,
        entity_id=entry_id,
        entity_type="entry",
    )


def _rendered(event, args: dict) -> dict:
    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener

    listener = IntegrationEventListener(group_id=uuid.uuid4())
    return listener._template(args, listener._event_context(event))


def test_event_placeholders_use_the_same_names_as_email_templates():
    event = _entry_published("Waxing a jacket")

    out = _rendered(event, {"text": "{{entry_title}} / {{workspace_name}} / {{entry_id}} / {{title}}"})

    assert out == {"text": f"Waxing a jacket / Field Notes / {event.entity_id} / Waxing a jacket"}


def test_event_placeholders_keep_the_camel_case_spellings():
    out = _rendered(_entry_published("Waxing a jacket"), {"text": "{{entryTitle}} / {{workspaceName}}"})

    assert out == {"text": "Waxing a jacket / Field Notes"}


def test_an_unset_field_renders_empty_and_an_unknown_one_stays():
    out = _rendered(_entry_published("Waxing a jacket"), {"text": "[{{author_name}}][{{authorName}}][{{nope}}]"})

    assert out == {"text": "[][][{{nope}}]"}


@pytest.mark.parametrize(("body", "message"), [("Ready to read.", "Ready to read."), ("", "Entry Published")], ids=["body", "no body"])
def test_message_placeholder_is_text(body, message):
    out = _rendered(_entry_published("Waxing a jacket", body), {"text": "{{message}}", "body": "{{message_body}}"})

    assert out == {"text": message, "body": body}


def test_event_listener_skips_uninstalled_provider():
    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener

    class _EvType:
        name = "entry-published"

    class _Event:
        event_type = _EvType()
        document_data = {}
        entity_id = None
        entity_type = None
        message = ""

    listener = IntegrationEventListener(group_id=uuid.uuid4())
    # No exception even though provider isn't installed — just logged and skipped.
    listener.publish_to_subscribers(_Event(), [{"name": "Gone", "provider": "ghost", "config": {}, "secret_ref": None, "action": "x", "args": {}}])


def test_template_substitution():
    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener

    out = IntegrationEventListener._template(
        {"text": "Hi {{name}}", "nested": {"k": "{{missing}}"}, "list": ["{{name}}"]},
        {"name": "Sam"},
    )
    assert out == {"text": "Hi Sam", "nested": {"k": "{{missing}}"}, "list": ["Sam"]}


def test_provider_action_advertises_capability_in_info():
    from marvin_integration_sdk import IntegrationProvider, ProviderAction

    class _CapProvider(IntegrationProvider):
        slug = "capx"
        name = "CapX"
        actions = (ProviderAction(key="g", label="Generate", capability="image.generate", priority=3, cost_hint="paid", requires_approval=True),)

    action = _CapProvider().info()["actions"][0]
    assert action["capability"] == "image.generate"
    assert action["priority"] == 3
    assert action["cost_hint"] == "paid"
    assert action["requires_approval"] is True


def test_capability_handlers_sort_by_priority_and_invoke():
    from marvin_integration_sdk import IntegrationProvider, ProviderAction

    from marvin.services.integrations.capability import _build_handlers, _Snapshot

    calls: list = []

    class _Gen(IntegrationProvider):
        slug = "imggen"
        name = "Img Gen"
        actions = (ProviderAction(key="gen", label="Gen", capability="image.generate", priority=5),)

        def run_action(self, key, args, ctx):
            calls.append((key, args))
            return {"images": [{"image_b64": "abc"}]}

    provider = _Gen()

    def snap(priority: int, name: str) -> _Snapshot:
        return _Snapshot(
            provider=provider,
            action_key="gen",
            capability="image.generate",
            priority=priority,
            cost_hint=None,
            requires_approval=False,
            config={},
            secret_ref=None,
            integration_id=uuid.uuid4(),
            integration_name=name,
            group_id=uuid.uuid4(),
            model=None,
        )

    handlers = _build_handlers([snap(1, "low"), snap(9, "high"), snap(5, "mid")], uuid.uuid4(), lambda ref, gid: None)
    # highest-priority first — the resolver takes the top that succeeds
    assert [h.integration_name for h in handlers] == ["high", "mid", "low"]
    # uniform invoke → canonical outputs; metadata surfaced for the resolver
    out = handlers[0].invoke({"prompt": "a cat"})
    assert out == {"images": [{"image_b64": "abc"}]}
    assert calls == [("gen", {"prompt": "a cat"})]
    assert handlers[0].capability == "image.generate"
    assert handlers[0].requires_approval is False


def test_installed_provider_reads_normally():
    # A registered provider is required for a non-"unavailable" read; register a stub for the slug.
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, register_provider

    from marvin.routes.groups.integrations_controller import _to_read

    class _StubProvider(IntegrationProvider):
        slug = "stub_feed"
        name = "Stub Feed"

    register_provider(_StubProvider)
    try:
        row = SimpleNamespace(
            id=uuid.uuid4(),
            provider="stub_feed",
            name="My feed",
            slug="my_feed",
            enabled=True,
            config={"feed_url": "https://x/feed"},
            secret_ref=None,
            status="ok",
            last_checked_at=None,
            last_error=None,
            error_overrides=None,
        )
        read = _to_read(row)
        assert read.status == "ok"
        assert read.last_error is None
    finally:
        INTEGRATION_REGISTRY.pop("stub_feed", None)


def test_an_event_never_runs_an_action_that_needs_approval():
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction, register_provider

    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener

    calls: list = []

    class _Poster(IntegrationProvider):
        slug = "poster"
        name = "Poster"
        actions = (ProviderAction(key="publish", label="Publish", requires_approval=True),)

        def run_action(self, key, args, ctx):
            calls.append(key)
            return {}

    register_provider(_Poster)
    try:
        sub = {"name": "P", "provider": "poster", "config": {}, "secret_ref": None, "action": "publish", "args": {}}
        IntegrationEventListener(group_id=uuid.uuid4()).publish_to_subscribers(_entry_published(title="T"), [sub])
        assert calls == []
    finally:
        INTEGRATION_REGISTRY.pop("poster", None)


def test_an_event_fills_in_only_the_secrets_its_author_named(monkeypatch):
    """`{{SLUG}}` in a subscription's args is the workspace secret, as in a workflow step. A reference the event's own text
    brings in is just text, and a placeholder that names nothing stays as written."""
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction, register_provider

    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener

    calls: list = []

    class _Recorder(IntegrationProvider):
        slug = "secretive"
        name = "Secretive"
        actions = (ProviderAction(key="do", label="Do"),)

        def run_action(self, key, args, ctx):
            calls.append(args)
            return {}

    register_provider(_Recorder)
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda slug, gid=None: {"SIGNING": "s3cret"}.get(slug))
    args = {"key": "{{SIGNING}}", "text": "{{title}}", "unset": "{{excerpt_of_nothing}}"}
    try:
        sub = {"name": "S", "provider": "secretive", "config": {}, "secret_ref": None, "action": "do", "args": args}
        IntegrationEventListener(group_id=uuid.uuid4()).publish_to_subscribers(_entry_published(title="{{SIGNING}}"), [sub])

        assert calls == [{"key": "s3cret", "text": "{{SIGNING}}", "unset": "{{excerpt_of_nothing}}"}]
    finally:
        INTEGRATION_REGISTRY.pop("secretive", None)


def test_an_event_to_a_notify_action_that_reports_sent_false_is_a_failed_delivery(monkeypatch):
    """Apprise reports a refused message as data (`{"sent": False}`), not an error. An event subscription must not call that a run:
    it records the hand-off as failed and tells the connection's error policy, as it does for an exception."""
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction, register_provider

    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener
    from marvin.services.integrations import errors

    connection = uuid.uuid4()
    failed: list = []
    succeeded: list = []
    monkeypatch.setattr(errors, "connection_failed", lambda *a, **kw: failed.append(a[4]))
    monkeypatch.setattr(errors, "connection_succeeded", lambda *a, **kw: succeeded.append(a))
    handed_off: list = []
    monkeypatch.setattr(IntegrationEventListener, "_record_hand_off", lambda self, sub, provider, args, ctx, **kw: handed_off.append(kw))

    class _Refusing(IntegrationProvider):
        slug = "refusing"
        name = "Refusing Notifier"
        actions = (ProviderAction(key="notify", label="Notify", capability="notify"),)
        sent = False

        def run_action(self, key, args, ctx):
            return {"sent": type(self).sent, "targets": 1}

    register_provider(_Refusing)
    sub = {"name": "R", "provider": "refusing", "config": {}, "secret_ref": None, "action": "notify", "args": {}, "integration_id": connection}
    try:
        listener = IntegrationEventListener(group_id=uuid.uuid4())
        listener.publish_to_subscribers(_entry_published(title="T"), [sub])
        assert succeeded == [] and len(failed) == 1 and "did not deliver" in str(failed[0])
        assert len(handed_off) == 1 and "did not deliver" in handed_off[0]["error"]

        _Refusing.sent = True  # delivered: the run is recorded as before
        listener.publish_to_subscribers(_entry_published(title="T"), [sub])
        assert len(failed) == 1 and len(succeeded) == 1 and handed_off[-1]["out"] == {"sent": True, "targets": 1}
    finally:
        INTEGRATION_REGISTRY.pop("refusing", None)


def test_an_event_to_a_non_notify_action_that_reports_sent_false_is_not_a_failure(monkeypatch):
    """`sent: False` means "refused" only on an action that sends a message; a draft or a dry run says it too, and ran fine."""
    from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction, register_provider

    from marvin.services.event_bus_service.event_bus_listener import IntegrationEventListener
    from marvin.services.integrations import errors

    failed: list = []
    monkeypatch.setattr(errors, "connection_failed", lambda *a, **kw: failed.append(a))
    monkeypatch.setattr(errors, "connection_succeeded", lambda *a, **kw: None)
    monkeypatch.setattr(IntegrationEventListener, "_record_hand_off", lambda self, *a, **kw: None)

    class _Drafter(IntegrationProvider):
        slug = "drafter"
        name = "Drafter"
        actions = (ProviderAction(key="draft", label="Draft"),)

        def run_action(self, key, args, ctx):
            return {"sent": False}

    register_provider(_Drafter)
    try:
        sub = {"name": "D", "provider": "drafter", "config": {}, "secret_ref": None, "action": "draft", "args": {}, "integration_id": uuid.uuid4()}
        IntegrationEventListener(group_id=uuid.uuid4()).publish_to_subscribers(_entry_published(title="T"), [sub])
        assert failed == []
    finally:
        INTEGRATION_REGISTRY.pop("drafter", None)
