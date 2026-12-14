"""First start prints the admin password only when Marvin made it up; one the operator set stays out of the log."""

import logging
from types import SimpleNamespace

import pytest

from marvin.core.settings.settings import AppSettings
from marvin.repos.seed import init_users

SECRET = "a-signing-key-for-these-tests-only"


def _users():
    return SimpleNamespace(
        users=SimpleNamespace(create=lambda data: SimpleNamespace(email=data["email"], platform_role=data["platform_role"])),
    )


@pytest.mark.parametrize("demo", [False, True])
def test_a_password_the_operator_set_is_not_logged(monkeypatch, caplog, demo):
    monkeypatch.setattr(init_users, "settings", AppSettings(SECRET=SECRET, DEFAULT_PASSWORD="set-by-the-operator", IS_DEMO=demo))

    with caplog.at_level(logging.DEBUG):
        init_users.default_user_init(_users())

    assert "Default admin credentials" in caplog.text
    assert "set-by-the-operator" not in caplog.text


@pytest.mark.parametrize("demo", [False, True])
def test_a_generated_password_is_logged_so_the_first_sign_in_is_possible(monkeypatch, caplog, demo):
    monkeypatch.delenv("DEFAULT_PASSWORD", raising=False)
    settings = AppSettings(_env_file=None, SECRET=SECRET, IS_DEMO=demo)
    monkeypatch.setattr(init_users, "settings", settings)

    with caplog.at_level(logging.DEBUG):
        init_users.default_user_init(_users())

    assert settings.DEFAULT_PASSWORD in caplog.text
