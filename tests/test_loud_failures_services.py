"""A failure must be loud and truthful: services that swallowed a real failure now log it and say so (audit 2026-12-15:
S12-04, S15-01, S15-09, S15-10, S16-06, S17-08, S17-10)."""

import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

# ── S12-04: Admin Overview says which check or section failed ────────────────────────────────────────────────────────


def test_a_health_check_that_crashes_shows_a_failed_dot_not_a_missing_one(db_session, monkeypatch, caplog):
    from marvin.services import backup_health
    from marvin.services.admin_overview import WARN, _health

    def boom(*_a, **_k):
        raise RuntimeError("backup table unreadable")

    monkeypatch.setattr(backup_health, "all_targets", boom)
    with caplog.at_level(logging.WARNING):
        dots = {d.key: d for d in _health(db_session, datetime.now(UTC))}

    assert dots["backups"].tone == WARN and "check failed" in dots["backups"].label
    assert dots["backups"].href == "/admin/backup-health"
    assert "tasks" in dots  # the other checks still show
    assert "overview health dot" in caplog.text


def test_a_section_that_fails_is_named_in_the_health_strip(db_session, monkeypatch):
    from marvin.services import admin_overview as ao

    def boom(*_a, **_k):
        raise RuntimeError("spend query failed")

    monkeypatch.setattr(ao, "_spend", boom)

    out = ao.overview(db_session)

    failed = [d for d in out.health if d.key == "spend"]
    assert len(failed) == 1 and failed[0].tone == ao.BAD and "could not load" in failed[0].label
    assert out.spend == []


def test_a_workspace_column_that_fails_is_named_too(db_session, monkeypatch):
    from marvin.services import admin_overview as ao
    from marvin.services.ai import budget

    def boom(*_a, **_k):
        raise RuntimeError("limits unreadable")

    monkeypatch.setattr(budget, "limits_for", boom)
    # needs a workspace row for the AI-settings query to have a row to read limits from
    from marvin.db.models.groups.ai_settings import WorkspaceAISettingsModel
    from tests._workspaces import throwaway_workspace

    with throwaway_workspace(db_session, "lf") as ws:
        db_session.add(WorkspaceAISettingsModel(session=db_session, group_id=ws.gid, budget_config={}))
        db_session.commit()
        out = ao.overview(db_session)

    assert any(d.key == "workspaces" and "could not load" in d.label for d in out.health)


# ── S15-01: a malformed `where` is refused, never ignored ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("where", [{"price": 5}, ["price"], [{"op": "gt", "value": 5}], [{"field": "", "value": 1}], "price > 5"])
def test_a_malformed_where_is_refused_by_a_query(db_session, where):
    from marvin.services.entries import query

    result = query.run(db_session, None, {"entry_type": "x", "where": where})

    assert result.rows == [] and result.total == 0
    assert result.note and "where" in result.note


def test_a_well_formed_where_still_runs(db_session):
    from marvin.services.entries import query

    result = query.run(db_session, None, {"entry_type": "no-such-type", "where": [{"field": "price", "op": "gt", "value": 5}]})

    assert "where" not in (result.note or "")


@pytest.mark.parametrize("where", [{"price": 5}, [{"op": "gt", "value": 5}]])
def test_a_bulk_delete_with_a_malformed_where_is_refused(db_session, where):
    from marvin.services.entries import bulk_delete

    with pytest.raises(bulk_delete.BulkDeleteError, match="where"):
        bulk_delete._matching(db_session, None, {"entry_type": "x", "where": where}, "trash")


def test_a_smart_collection_rule_with_a_malformed_condition_never_matches_on_it():
    from marvin.services.collections.smart_collections import _where_dimensions

    entry = SimpleNamespace(data_json={"price": 9})
    assert _where_dimensions(entry, [{"field": "price", "op": "gt", "value": 5}]) == [True]
    assert _where_dimensions(entry, [{"op": "gt", "value": 5}]) == [False]
    assert _where_dimensions(entry, ["price"]) == [False]
    assert _where_dimensions(entry, {"price": 5}) == [False]


def test_a_text_search_takes_percent_and_underscore_literally():
    from marvin.services.entries.query import escape_like

    assert escape_like("100%") == "100\\%"
    assert escape_like("a_b") == "a\\_b"
    assert escape_like("a\\b") == "a\\\\b"


def test_a_percent_text_search_does_not_match_everything(db_session):
    import uuid

    from marvin.db.models.platform import Entries, EntryTypes
    from marvin.services.entries import query
    from tests._workspaces import throwaway_workspace

    with throwaway_workspace(db_session, "lf") as ws:
        entry_type = EntryTypes(session=db_session, group_id=ws.gid, name="Plain", slug=f"plain-{uuid.uuid4().hex[:6]}", schema_json={})
        db_session.add(entry_type)
        db_session.flush()
        for title in ("Sale 100% off", "Plain title"):
            db_session.add(
                Entries(
                    session=db_session,
                    group_id=ws.gid,
                    entry_type_id=entry_type.id,
                    title=title,
                    slug=title.lower().replace(" ", "-").replace("%", ""),
                )
            )
        db_session.commit()
        wide = [e.title for e in query.run(db_session, ws.gid, {"entry_type": entry_type.slug, "text": "%"}).rows]
        exact = [e.title for e in query.run(db_session, ws.gid, {"entry_type": entry_type.slug, "text": "100%"}).rows]

    assert wide == ["Sale 100% off"]  # `%` is a character, not a wildcard
    assert exact == ["Sale 100% off"]


# ── S15-09: fallbacks that change what is sent or shown are logged or refused ──────────────────────────────────────


def test_a_failed_smtp_profile_lookup_fails_the_send_instead_of_using_the_platform_relay(monkeypatch, caplog):
    import marvin.db.db_setup
    from marvin.services.email import email_senders

    def boom():
        raise RuntimeError("database is down")

    monkeypatch.setattr(marvin.db.db_setup, "session_context", boom)
    platform_used = []
    monkeypatch.setattr(email_senders, "platform_sender", lambda: SimpleNamespace(send=lambda *a: platform_used.append(a) or True))

    with caplog.at_level(logging.WARNING):
        sent = email_senders.WorkspaceEmailSender("00000000-0000-0000-0000-000000000001").send("a@example.com", "Hi", "<p>x</p>")

    assert sent is False and platform_used == []
    assert "SMTP profile" in caplog.text


def test_a_workspace_without_a_profile_still_uses_the_platform_sender(db_session, monkeypatch):
    import uuid

    from marvin.services.email import email_senders

    used = []
    monkeypatch.setattr(email_senders, "platform_sender", lambda: SimpleNamespace(send=lambda *a: used.append(a) or True))

    assert email_senders.WorkspaceEmailSender(uuid.uuid4()).send("a@example.com", "Hi", "<p>x</p>") is True
    assert len(used) == 1


def test_a_branding_lookup_that_fails_is_logged_before_the_platform_brand_is_used(monkeypatch, caplog):
    import marvin.db.db_setup
    from marvin.services.email import branding

    def boom():
        raise RuntimeError("database is down")

    monkeypatch.setattr(marvin.db.db_setup, "session_context", boom)
    with caplog.at_level(logging.WARNING):
        brand = branding.effective_branding("00000000-0000-0000-0000-000000000001")

    assert brand == branding.email_branding()
    assert "branding" in caplog.text


def test_a_subject_that_does_not_render_is_logged(caplog):
    from marvin.services.email.email_service import EmailService

    template = SimpleNamespace(custom_html="<p>x</p>", subject="Hello {{ unclosed", body_markdown="", template_type="x", group_id=None, name="t")
    with caplog.at_level(logging.WARNING):
        subject, _html = EmailService().render_db_template(template, {}, require_vars=False)

    assert subject == "Hello {{ unclosed"
    assert "subject" in caplog.text.lower()


def test_a_stored_custom_event_that_no_longer_validates_is_logged(db_session, caplog):
    from marvin.db.models.groups.preferences import GroupPreferencesModel
    from marvin.services.events import custom_events
    from tests._workspaces import throwaway_workspace

    with throwaway_workspace(db_session, "lf") as ws:
        db_session.add(GroupPreferencesModel(session=db_session, group_id=ws.gid, custom_events_json=[{"name": "Not valid!!", "fields": "nope"}]))
        db_session.commit()
        with caplog.at_level(logging.WARNING):
            assert custom_events.read(db_session, ws.gid) == []

    assert "custom event" in caplog.text


def test_a_base_url_that_cannot_be_read_is_logged(monkeypatch, caplog):
    from marvin.core import config
    from marvin.services.events.event_variables import enrich_variables

    def boom():
        raise RuntimeError("settings broken")

    monkeypatch.setattr(config, "get_app_settings", boom)
    with caplog.at_level(logging.WARNING):
        variables = enrich_variables({})

    assert "login_url" not in variables or not variables["login_url"]
    assert "BASE_URL" in caplog.text


# ── S15-10: a schema that does not parse still enforces its required fields ──────────────────────────────────────────


def _evaluate(schema_json, data):
    from marvin.services.entries import completeness as C

    entry_type = SimpleNamespace(schema_json=schema_json, recipe_json=None)
    return C.evaluate_entry(SimpleNamespace(data_json=data, title="T", summary=None, description=None), entry_type)


UNPARSED = {
    "fields": [
        {"key": "body", "label": "Body", "type": "richtext", "required": True},  # a type the parser does not know
        {"key": "note", "label": "Note", "type": "text"},
    ]
}


def test_a_required_field_of_an_unparsed_schema_still_blocks_publishing():
    report = _evaluate(UNPARSED, {})

    assert [(i.kind, i.key) for i in report.blocking] == [("field", "body")]
    assert not report.ok


def test_a_filled_required_field_of_an_unparsed_schema_passes():
    assert _evaluate(UNPARSED, {"body": "<p>x</p>"}).ok


def test_a_parsed_schema_is_unaffected():
    schema = {"fields": [{"key": "name", "label": "Name", "type": "text", "required": True}]}

    assert [i.key for i in _evaluate(schema, {}).blocking] == ["name"]
    assert _evaluate(schema, {"name": "x"}).ok


# ── S16-06: a failed plugin-update check keeps the last good answer and says so ────────────────────────────────────


class _Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or []

    def json(self):
        return self._body


class _Http:
    def __init__(self, status=None, error=None, tags=("v9.0.0",)):
        self.status, self.error, self.tags = status, error, tags

    def get(self, url, **_kw):
        if self.error:
            raise self.error
        return _Resp(self.status, [{"name": t} for t in self.tags] if self.status == 200 else [])


@pytest.fixture
def plugin_cache(db_session, monkeypatch):
    from marvin.services import plugin_updates as pu
    from marvin.services.platform_settings import PlatformSettingsService

    monkeypatch.setattr(pu, "installed_from_github", lambda: {"marvin-a": ("0.1.0", "o/a"), "marvin-b": ("0.1.0", "o/b")})
    svc = PlatformSettingsService(db_session)
    svc.set(pu.CACHE_KEY, {"checked_at": "2026-01-01T00:00:00+00:00", "latest": {"marvin-a": "v0.5.0"}})
    yield svc
    svc.set(pu.CACHE_KEY, {})


def test_when_github_cannot_be_read_the_previous_answer_is_kept_and_a_warning_logged(db_session, plugin_cache, caplog):
    from marvin.services import plugin_updates as pu

    with caplog.at_level(logging.WARNING):
        value = pu.refresh(db_session, _Http(status=403))

    assert value["latest"] == {"marvin-a": "v0.5.0"}
    assert value["checked_at"] == "2026-01-01T00:00:00+00:00"  # not a good check: not recorded as one
    assert plugin_cache.get(pu.CACHE_KEY)["latest"] == {"marvin-a": "v0.5.0"}
    assert "plugin update check" in caplog.text and "403" in caplog.text


def test_a_network_error_is_logged_at_warning_and_keeps_the_answer(db_session, plugin_cache, caplog):
    from marvin.services import plugin_updates as pu

    with caplog.at_level(logging.WARNING):
        value = pu.refresh(db_session, _Http(error=OSError("no route to host")))

    assert value["latest"] == {"marvin-a": "v0.5.0"}
    assert any(r.levelno >= logging.WARNING and "plugin update check" in r.getMessage() for r in caplog.records)


def test_a_failed_check_is_not_retried_on_every_page_load(db_session, plugin_cache, monkeypatch):
    from marvin.services import plugin_updates as pu

    pu.refresh(db_session, _Http(status=403))
    started = []
    monkeypatch.setattr(pu, "_refresh_in_background", lambda: started.append(1))

    pu.available_updates(db_session)

    assert started == []  # the failed attempt counts for the throttle, only `checked_at` stays old


def test_a_good_check_replaces_the_answer(db_session, plugin_cache):
    from marvin.services import plugin_updates as pu

    value = pu.refresh(db_session, _Http(status=200, tags=("v0.9.0",)))

    assert value["latest"] == {"marvin-a": "v0.9.0", "marvin-b": "v0.9.0"}
    assert value["checked_at"] != "2026-01-01T00:00:00+00:00"


# ── S17-08: CAPTCHA verification fails closed, and says why ────────────────────────────────────────────────────────


class _Client:
    def __init__(self, response=None, error=None):
        self.response, self.error = response, error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def post(self, *_a, **_k):
        if self.error:
            raise self.error
        return self.response


class _CaptchaResp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body


def _verify(monkeypatch, client, **kwargs):
    import anyio

    from marvin.services.security import captcha_service

    captcha_service._reported.clear()
    monkeypatch.setattr(captcha_service.httpx, "AsyncClient", lambda *a, **k: client)
    return anyio.run(lambda: captcha_service.CaptchaService().verify("tok", **{"secret_key": "s", **kwargs}))


def test_a_provider_that_cannot_be_reached_rejects_and_logs(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        assert _verify(monkeypatch, _Client(error=OSError("dns failure"))) is False
    assert "CAPTCHA" in caplog.text and "hcaptcha" in caplog.text


def test_a_provider_error_status_rejects_and_logs(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        assert _verify(monkeypatch, _Client(_CaptchaResp(status=503))) is False
    assert "503" in caplog.text


def test_a_wrong_secret_is_named_in_the_log(monkeypatch, caplog):
    body = {"success": False, "error-codes": ["invalid-input-secret"]}
    with caplog.at_level(logging.WARNING):
        assert _verify(monkeypatch, _Client(_CaptchaResp(body=body)), provider="turnstile") is False
    assert "invalid-input-secret" in caplog.text


def test_a_bad_token_is_just_a_rejection_not_a_warning(monkeypatch, caplog):
    body = {"success": False, "error-codes": ["invalid-input-response"]}
    with caplog.at_level(logging.WARNING):
        assert _verify(monkeypatch, _Client(_CaptchaResp(body=body))) is False
    assert caplog.text == ""


def test_a_good_token_passes(monkeypatch):
    assert _verify(monkeypatch, _Client(_CaptchaResp(body={"success": True}))) is True


def test_the_same_failure_is_logged_once(monkeypatch, caplog):
    import anyio

    from marvin.services.security import captcha_service

    captcha_service._reported.clear()
    monkeypatch.setattr(captcha_service.httpx, "AsyncClient", lambda *a, **k: _Client(error=OSError("down")))
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            anyio.run(lambda: captcha_service.CaptchaService().verify("tok", secret_key="s"))

    assert caplog.text.count("CAPTCHA") == 1


# ── S17-10: a failed read of the storage choice is logged and not cached ───────────────────────────────────────────


@pytest.fixture
def storage_cache():
    from marvin.services.storage import provider_factory as pf

    pf.reset_upload_choice()
    pf.reset_workspace_public_bases()
    yield pf
    pf.reset_upload_choice()
    pf.reset_workspace_public_bases()


def _break_db(monkeypatch):
    import marvin.db.db_setup

    state = {"down": True, "calls": 0}
    real = marvin.db.db_setup.session_context

    def context():
        state["calls"] += 1
        if state["down"]:
            raise RuntimeError("database is down")
        return real()

    monkeypatch.setattr(marvin.db.db_setup, "session_context", context)
    return state


def test_a_failed_choice_read_warns_and_is_read_again_next_time(monkeypatch, caplog, storage_cache):
    state = _break_db(monkeypatch)
    with caplog.at_level(logging.WARNING):
        assert storage_cache.chosen_upload_provider() is None
        assert storage_cache.chosen_upload_provider() is None

    assert state["calls"] == 2  # the failure was not cached
    assert "upload provider choice" in caplog.text
    assert caplog.text.count("upload provider choice") == 1  # warned once, not on every upload

    state["down"] = False
    assert storage_cache.chosen_upload_provider() is None or isinstance(storage_cache.chosen_upload_provider(), str)
    assert state["calls"] >= 3


def test_failed_workspace_domains_read_warns_and_is_read_again_next_time(monkeypatch, caplog, storage_cache):
    state = _break_db(monkeypatch)
    with caplog.at_level(logging.WARNING):
        assert storage_cache.workspace_public_bases() == {}
        assert storage_cache.workspace_public_bases() == {}

    assert state["calls"] == 2
    assert "public domains" in caplog.text


# ── S18-03: the integrations SDK is a hard dependency, so nothing skips for want of it ────────────────────────────────


def test_the_integrations_sdk_is_installed_and_new_enough():
    import marvin_integration_sdk as sdk

    from marvin.services.integrations import INTEGRATIONS_AVAILABLE

    assert INTEGRATIONS_AVAILABLE is True
    assert hasattr(sdk, "resolve_policy")  # error policies, SDK 0.5.0+
