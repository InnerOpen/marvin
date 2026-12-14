"""A workspace Secret never goes into a prompt, whoever wrote the text that names it."""

from types import SimpleNamespace

import pytest

from marvin.services.ai.context import resolve_prompt_messages


@pytest.fixture
def workspace(monkeypatch):
    backend = SimpleNamespace(get=lambda slug, gid: "DUMMY-SECRET-VALUE" if slug == "STRIPE_KEY" else None)
    monkeypatch.setattr("marvin.services.secrets.resolver.get_secret_backend", lambda: backend)
    monkeypatch.setattr("marvin.services.secrets.resolver._get_variable", lambda slug, gid: "Leather & Co" if slug == "SHOP_NAME" else None)


def test_prompt_naming_a_secret_never_carries_its_value(workspace):
    messages = [SimpleNamespace(role="user", content="Write about {{STRIPE_KEY}} for {{SHOP_NAME}} on {{current_date}}")]

    [sent] = resolve_prompt_messages(messages, "G", runtime={"current_date": "2026-12-13"})

    assert "DUMMY-SECRET-VALUE" not in sent.content
    assert sent.content.endswith("for Leather & Co on 2026-12-13")
