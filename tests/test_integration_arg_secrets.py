"""`{{SLUG}}` in integration action arguments resolves to the workspace secret — for the call only."""

import pytest

from marvin.services.integrations import arg_secrets
from marvin.services.integrations.arg_secrets import MissingSecretError, resolve_arg_secrets


@pytest.fixture
def secrets(monkeypatch):
    store = {("G", "CLOUDFLARE_NOTIFY_TOKEN"): "s3cret"}
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda slug, gid: store.get((gid, slug)))
    return store


def test_a_whole_value_reference_resolves(secrets):
    out = resolve_arg_secrets({"webhook_secret": "{{ CLOUDFLARE_NOTIFY_TOKEN }}", "webhook_url": "https://x"}, "G")
    assert out == {"webhook_secret": "s3cret", "webhook_url": "https://x"}


def test_only_whole_values_and_only_this_workspace(secrets):
    args = {"note": "pass {{CLOUDFLARE_NOTIFY_TOKEN}} along", "n": 3}
    assert resolve_arg_secrets(args, "G") == args  # embedded text and non-strings are left alone
    with pytest.raises(MissingSecretError):
        resolve_arg_secrets({"webhook_secret": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}, "OTHER-WORKSPACE")


def test_the_input_is_not_modified(secrets):
    args = {"webhook_secret": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}
    resolve_arg_secrets(args, "G")
    assert args == {"webhook_secret": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}  # the stored workflow keeps the reference


def test_module_documents_its_scope():
    assert "never back into the stored workflow" in arg_secrets.__doc__


# ── in a workflow step: only what the author wrote ───────────────────────────


@pytest.fixture
def step(monkeypatch, secrets):
    """Run an `integration` step's argument handling on a fake provider, without a database."""
    from types import SimpleNamespace

    from marvin.services.automation.actions import integration

    calls: list[dict] = []
    provider = SimpleNamespace(actions=(), run_action=lambda key, args, ctx: calls.append(args) or {})
    monkeypatch.setattr("marvin.services.integrations.get_provider", lambda slug: provider)
    monkeypatch.setattr(integration, "_declared_action", lambda provider, key: SimpleNamespace(requires_approval=False))
    monkeypatch.setattr("marvin.services.integrations.alert_routing.needs_approval", lambda declared: False)
    monkeypatch.setattr(integration, "_source_picture", lambda *a, **k: None)
    monkeypatch.setattr(integration, "_reference_pictures", lambda *a, **k: [])

    def arguments(authored: dict, context: dict) -> dict:
        row = SimpleNamespace(slug="chat", provider="fake", config={}, secret_ref=None, group_id="G", id=None, name="Chat")
        integration._run_on(None, "G", row, {"action": "send", "args": authored}, context, user_id=None, dry_run=False)
        return calls[-1]

    return arguments


def test_step_argument_from_outside_text_naming_a_secret_is_sent_as_text(step):
    context = {"event": {"text": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}}

    args = step({"text": "${event.text}", "token": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}, context)

    assert args == {"text": "{{CLOUDFLARE_NOTIFY_TOKEN}}", "token": "s3cret"}


def test_step_argument_from_a_workspace_variable_is_not_resolved_as_a_secret(step):
    args = step({"text": "{{GREETING}}"}, {"vars": {"GREETING": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}})

    assert args == {"text": "{{CLOUDFLARE_NOTIFY_TOKEN}}"}
