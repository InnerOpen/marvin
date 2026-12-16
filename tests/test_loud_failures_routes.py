"""Failures in routes, core and schemas are loud and truthful (audit sweep, 2026-12-15).

S09-09 sign-in stamping, datetime/safe_call fallbacks; S09-10 release check; S10-06 the shared 403;
S10-15 database size; S11-01 stats/dashboard counts; S11-05 AssetRead URL; S11-09 form title / hook refusal.
"""

import logging
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from marvin.routes._base.checks import OperationChecks
from marvin.routes.platform import stats_controller as sc


class _BrokenSession:
    """A session whose every query fails, and which remembers it was rolled back."""

    def __init__(self):
        self.rollbacks = 0

    def execute(self, *_a, **_k):
        raise RuntimeError("relation does not exist")

    def commit(self):
        raise RuntimeError("commit failed")

    def rollback(self):
        self.rollbacks += 1


# --- S10-06 -------------------------------------------------------------------------------------------------


def _tb_depth(exc: BaseException) -> int:
    depth, tb = 0, exc.__traceback__
    while tb is not None:
        depth, tb = depth + 1, tb.tb_next
    return depth


def test_each_403_is_a_fresh_exception_so_tracebacks_do_not_pile_up():
    user = SimpleNamespace(platform_role=None, get_workspace_role=lambda _gid: None)
    checks = OperationChecks(user)
    raised = []
    for _ in range(5):
        with pytest.raises(HTTPException) as caught:
            checks.can_manage_settings(uuid.uuid4())
        raised.append(caught.value)
    assert len({id(e) for e in raised}) == 5
    assert {_tb_depth(e) for e in raised} == {_tb_depth(raised[0])}
    assert raised[0].status_code == 403


# --- S11-01 -------------------------------------------------------------------------------------------------


def test_a_failing_count_is_logged_and_rolled_back(caplog):
    session = _BrokenSession()
    with caplog.at_level(logging.ERROR):
        assert sc._count(session, sc.Entries, uuid.uuid4()) == 0
        assert sc._sum(session, sc.AIExecutionModel, sc.AIExecutionModel.total_tokens, uuid.uuid4()) == 0
    assert session.rollbacks == 2
    assert caplog.text.count("stats:") == 2


def test_the_dashboard_logs_and_rolls_back_every_failed_panel(monkeypatch, caplog):
    session = _BrokenSession()
    for name, value in (("group_id", uuid.uuid4()), ("repos", SimpleNamespace(session=session)), ("user", SimpleNamespace(id=uuid.uuid4()))):
        monkeypatch.setattr(sc.StatsController, name, property(lambda self, v=value: v), raising=False)
    monkeypatch.setattr(sc, "listed_clause", lambda *_a: sc.Entries.id.isnot(None))
    monkeypatch.setattr(sc, "DashboardData", lambda **kw: kw)  # the panels from services/dashboard.py are not under test
    monkeypatch.setattr(sc.dash, "approvals_waiting", lambda *_a: (0, []))
    monkeypatch.setattr(sc.dash, "parked_runs", lambda *_a: 0)
    for fn in ("oldest_entry_days", "upcoming", "health", "runs_by_day", "published_by_week", "recent_for_you", "by_type_status"):
        monkeypatch.setattr(sc.dash, fn, lambda *_a, **_k: None)
    monkeypatch.setattr(sc.StatsController, "_audience", lambda self, gid: (0, 0))
    monkeypatch.setattr(sc.StatsController, "_results", lambda self, gid: (0, 0))
    monkeypatch.setattr(sc.StatsController, "_automation", lambda self, gid: (0, None))
    with caplog.at_level(logging.ERROR):
        object.__new__(sc.StatsController).get_dashboard()
    assert session.rollbacks >= 10  # recent activity + every count
    assert "stats: recent activity" in caplog.text
    assert "stats: a count for" in caplog.text


def test_a_failed_members_count_is_logged(monkeypatch, caplog):
    session = _BrokenSession()
    repos = SimpleNamespace(
        session=session, workspace_members=SimpleNamespace(get_members_by_workspace=lambda _g: (_ for _ in ()).throw(RuntimeError("boom")))
    )
    for name, value in (("group_id", uuid.uuid4()), ("repos", repos)):
        monkeypatch.setattr(sc.StatsController, name, property(lambda self, v=value: v), raising=False)
    monkeypatch.setattr(sc, "listed_clause", lambda *_a: sc.Entries.id.isnot(None))
    with caplog.at_level(logging.ERROR):
        stats = object.__new__(sc.StatsController).get_stats()
    assert stats.members == 0
    assert "stats: members" in caplog.text
    assert session.rollbacks >= 1


def test_audience_results_and_automation_say_why_they_are_empty(monkeypatch, caplog):
    session = _BrokenSession()
    fake = SimpleNamespace(repos=SimpleNamespace(session=session), user=SimpleNamespace(platform_role=None))
    monkeypatch.setattr("marvin.routes._base.checks.require_workspace_role", lambda *_a, **_k: None)
    monkeypatch.setattr("marvin.services.audience.summary", lambda *_a: (_ for _ in ()).throw(RuntimeError("audience broke")))
    monkeypatch.setattr("marvin.services.automation_results.attention", lambda *_a: (_ for _ in ()).throw(RuntimeError("results broke")))
    monkeypatch.setattr("marvin.services.automation.attention.summary", lambda *_a: (_ for _ in ()).throw(RuntimeError("automation broke")))
    gid = uuid.uuid4()
    with caplog.at_level(logging.ERROR):
        assert sc.StatsController._audience(fake, gid) == (0, 0)
        assert sc.StatsController._results(fake, gid) == (0, 0)
        assert sc.StatsController._automation(fake, gid) == (0, None)
    assert caplog.text.count("Traceback") == 3
    assert session.rollbacks == 3


# --- S09-09 -------------------------------------------------------------------------------------------------


def test_a_failed_sign_in_stamp_is_logged_and_rolled_back(caplog):
    from marvin.core.security.providers.auth_providers import AuthProvider

    session = _BrokenSession()
    provider = object.__new__(type("P", (AuthProvider,), {"authenticate": lambda self: None}))
    provider.session = session
    with caplog.at_level(logging.WARNING):
        provider._record_sign_in(SimpleNamespace(id=uuid.uuid4()))
    assert session.rollbacks == 1
    assert "last sign-in" in caplog.text


def test_naive_datetime_only_passes_through_values_that_are_not_datetimes():
    from datetime import UTC, datetime

    from marvin.db.models._model_utils.datetime import NaiveDateTime

    column = NaiveDateTime()
    assert column.process_bind_param("2026-12-15", None) == "2026-12-15"  # not a datetime: stored as given
    assert column.process_bind_param(datetime(2026, 12, 15, tzinfo=UTC), None) == datetime(2026, 12, 15)  # noqa: DTZ001 - naive on purpose

    class Broken:
        tzinfo = object()

        def astimezone(self, _tz):
            raise ValueError("year out of range")

    with pytest.raises(ValueError):
        column.process_bind_param(Broken(), None)


def test_safe_call_says_when_it_had_to_retry_with_every_argument(caplog):
    from marvin.db.models._model_utils.helpers import safe_call

    def make(a):
        raise TypeError("a bug inside the constructor")

    with caplog.at_level(logging.WARNING), pytest.raises(TypeError):
        safe_call(make, {"a": 1, "b": 2})
    assert "make" in caplog.text


# --- S09-10 -------------------------------------------------------------------------------------------------


def test_a_failed_release_check_is_none_logged_and_not_refetched(monkeypatch, caplog):
    import requests

    from marvin.core import release_checker as rc

    calls = []

    def get(*_a, **_k):
        calls.append(1)
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(rc.requests, "get", get)
    rc.get_latest_github_release.cache_clear()
    monkeypatch.setattr(rc, "_LAST_RESET", None)
    with caplog.at_level(logging.WARNING):
        assert rc.get_latest_version("https://example.invalid/releases") is None
        assert rc.get_latest_version("https://example.invalid/releases") is None
    assert len(calls) == 1  # the failure is cached for the window, so an offline install is not stalled on every call
    assert "release check" in caplog.text
    rc.get_latest_github_release.cache_clear()


def test_about_does_not_call_an_unknown_latest_version_a_version(monkeypatch):
    from marvin.routes.admin import about_controller as about

    monkeypatch.setattr(about, "get_latest_version", lambda _url: None)
    assert about.latest_version_label("https://example.invalid") == "unknown"


# --- S10-15 -------------------------------------------------------------------------------------------------


def test_an_unreadable_database_size_is_unknown_not_zero(monkeypatch, caplog):
    from marvin.routes.admin import maintenance_controller as mc

    def broken(_session):
        raise RuntimeError("no such function")

    monkeypatch.setattr(mc, "database_size_bytes", broken)
    session = _BrokenSession()
    with caplog.at_level(logging.ERROR):
        assert mc.readable_database_size(session) == "unknown"
    assert session.rollbacks == 1
    assert "database size" in caplog.text


# --- S11-05 -------------------------------------------------------------------------------------------------


def _asset_row(**over):
    return {
        "id": uuid.uuid4(),
        "group_id": uuid.uuid4(),
        "slug": "a",
        "name": "a",
        "mime_type": "image/png",
        "original_filename": "a.png",
        "filename": "a.png",
        "extension": "png",
        "file_size": 1,
        "asset_type": "image",
        "checksum": "x",
        "storage_provider": "s3",
        "storage_key": "k/a.png",
        "public_url": "https://old.example/k/a.png",
        "uploaded_by": None,
        **over,
    }


def test_asset_read_keeps_the_stored_url_only_for_a_storage_config_error(monkeypatch, caplog):
    from marvin_integration_sdk.storage import StorageConfigError

    from marvin.schemas.platform.assets import AssetRead
    from marvin.services.storage import provider_factory as pf

    def config_error(*_a, **_k):
        raise StorageConfigError("keys removed")

    monkeypatch.setattr(pf, "public_url_for", config_error)
    with caplog.at_level(logging.WARNING):
        assert AssetRead.model_validate(_asset_row()).public_url == "https://old.example/k/a.png"
        AssetRead.model_validate(_asset_row())
    assert caplog.text.count("keys removed") == 1  # said once, not on every asset read

    def bug(*_a, **_k):
        raise AttributeError("a regression")

    monkeypatch.setattr(pf, "public_url_for", bug)
    with pytest.raises(AttributeError):
        AssetRead.model_validate(_asset_row())


# --- S11-09 -------------------------------------------------------------------------------------------------


def test_a_broken_title_template_is_logged_and_a_data_key_named_self_still_renders(caplog):
    from marvin.routes.publish.forms_controller import _derive_submission_title

    entry_type = SimpleNamespace(name="Contact")
    cfg = SimpleNamespace(title_template="{{ name }} wrote")
    assert _derive_submission_title(cfg, entry_type, {"name": "Ada", "self": "x"}) == "Ada wrote"

    broken = SimpleNamespace(title_template="{{ name | nosuchfilter }}")
    with caplog.at_level(logging.WARNING):
        assert _derive_submission_title(broken, entry_type, {"name": "Ada"}) == "Ada"  # falls back, as before
    assert "title template" in caplog.text


def test_a_lost_webhook_refusal_is_logged(caplog):
    from marvin.routes.hooks.hooks_controller import _note_refusal

    session = _BrokenSession()
    hook = SimpleNamespace(slug="incoming", refused_count=0, last_refused_at=None, last_refused_reason=None)
    with caplog.at_level(logging.WARNING):
        _note_refusal(session, hook, "bad signature")
    assert session.rollbacks == 1
    assert "incoming" in caplog.text
