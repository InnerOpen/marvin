"""Limits on text that reaches the pattern matchers, the logs and the database error messages."""

import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from pydantic import ValidationError

from marvin.db import db_setup
from marvin.repos.all_repositories import get_repositories
from marvin.repos.seed.workspace_seed_loader import WorkspaceSeedLoader
from marvin.schemas.user.registration import UserRegistrationCreate
from marvin.services import alerting, automation_results, platform_alerts
from marvin.services.automation.actions.entry import _STEP_REF
from marvin.services.automation.matcher import interpolate


def _within_a_second(call) -> None:
    started = time.perf_counter()
    call()
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    "call",
    [
        lambda: interpolate("${" * 50_000, {}),
        lambda: interpolate("{{X}}" + "${" * 50_000, {"vars": {"X": "y"}}),
        lambda: automation_results._reads("${" * 50_000),
        lambda: _STEP_REF.search("${steps." * 40_000),
    ],
    ids=["embedded", "with-variables", "retry-reads", "step-ref"],
)
def test_long_unfinished_templates_are_read_quickly(call):
    _within_a_second(call)


def test_templates_still_read_dollars_and_braces_inside_an_expression():
    context = {"entry": {"title": None}}

    assert interpolate("is ${entry.title|default:$5 {approx}", context) == "is $5 {approx"


def test_an_alert_recipient_longer_than_an_address_can_be_is_refused():
    with pytest.raises(alerting.InvalidAlertSettings):
        alerting._clean_recipients(platform_alerts.PLATFORM, ["a" * 243 + "@example.com"])

    assert alerting._clean_recipients(platform_alerts.PLATFORM, [" Ada@Example.com "]) == ["Ada@Example.com"]


@pytest.mark.parametrize("field", ["group", "email", "username"])
def test_registration_names_are_one_line(field):
    data = {
        "group": "Shop",
        "email": "ada@t.test",
        "username": "ada",
        "full_name": "Ada",
        "password": "long-enough-1",
        "password_confirm": "long-enough-1",
    }
    assert UserRegistrationCreate(**data)

    with pytest.raises(ValidationError):
        UserRegistrationCreate(**{**data, field: f"{data[field]}\nsecond line"})


def test_database_errors_do_not_list_the_values_sent():
    with db_setup.engine.connect() as connection, pytest.raises(sa.exc.SQLAlchemyError) as raised:
        connection.execute(sa.text("SELECT * FROM no_such_table WHERE token = :token"), {"token": "value-kept-out"})

    assert "SQL parameters hidden" in str(raised.value)
    # Postgres quotes the failing line in its own message, which hiding the parameters doesn't reach.
    if db_setup.engine.dialect.name == "sqlite":
        assert "value-kept-out" not in str(raised.value)


def test_a_webhook_that_fails_to_import_does_not_put_its_address_in_the_log(db_session):
    logged = []
    loader = WorkspaceSeedLoader(get_repositories(db_session, group_id=None), logger=SimpleNamespace(error=logged.append, warning=logged.append))
    loader.repos = SimpleNamespace(group_id=None, session=db_session)

    loader._upsert = lambda model, key_field, key, values: db_session.execute(sa.text("SELECT * FROM no_such_table WHERE url = :url"), {"url": key})
    loader.repos.group_id = "workspace"
    loader._import_webhooks([{"url": "https://hooks.example/path-kept-out", "name": "Orders"}])

    assert logged and "path-kept-out" not in logged[0]
