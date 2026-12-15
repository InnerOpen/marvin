"""Handlers that only do blocking work run on worker threads, not on the event loop."""

import asyncio
import inspect

import pytest

from marvin.app import app
from tests._routes import api_routes


def test_publishing_reads_are_not_coroutines():
    reads = [r for r in api_routes(app) if r.path.startswith("/api/publish/{workspace_slug}") and "GET" in r.methods]

    assert len(reads) >= 7  # the router really was walked
    assert [r.path for r in reads if inspect.iscoroutinefunction(r.endpoint)] == []


@pytest.mark.parametrize(
    "name", ["import_workspace", "import_workspace_bundle", "upload_asset", "check_email_config", "submit_form", "refresh_token"]
)
def test_blocking_uploads_and_checks_are_not_coroutines(name):
    routes = [r for r in api_routes(app) if r.endpoint.__name__ == name]

    assert routes
    assert not any(inspect.iscoroutinefunction(r.endpoint) for r in routes)


def test_inline_webhook_subscribers_run_off_the_event_loop(client, db_session, monkeypatch):
    import uuid

    from marvin.db.models.groups import Groups
    from marvin.db.models.groups.incoming_webhooks import WorkspaceIncomingWebhookModel
    from marvin.routes.hooks import hooks_controller
    from marvin.services.event_bus_service.event_bus_service import EventBusService

    on_loop = []

    def note_where(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)

    monkeypatch.setattr(EventBusService, "dispatch", note_where)
    monkeypatch.setattr(hooks_controller, "_check_signature", note_where)  # and so is what comes before them
    tag = uuid.uuid4().hex[:8]
    group = Groups(session=db_session, name=f"hook-{tag}", slug=f"hook-{tag}")
    db_session.add(group)
    db_session.flush()
    hook = WorkspaceIncomingWebhookModel(
        session=db_session, group_id=group.id, name="h", slug=f"h-{tag}", token=f"tok-{uuid.uuid4().hex}", enabled=True
    )
    db_session.add(hook)
    db_session.commit()
    try:
        res = client.post(f"/api/hooks/{hook.token}?wait=1", json={"a": 1})

        assert res.status_code == 202, res.text
        assert on_loop == [False, False]
    finally:
        db_session.rollback()
        db_session.query(WorkspaceIncomingWebhookModel).filter_by(group_id=group.id).delete()
        db_session.query(Groups).filter_by(id=group.id).delete()
        db_session.commit()


def test_a_form_captcha_is_verified_from_the_worker_thread(monkeypatch):
    import anyio

    from marvin.routes.publish import forms_controller
    from marvin.services.security.captcha_service import CaptchaService

    async def verify(self, token, provider, secret):
        return (token, provider, secret) == ("tok", "hcaptcha", "s")

    monkeypatch.setattr(CaptchaService, "verify", verify)

    async def submit():
        return await anyio.to_thread.run_sync(forms_controller._captcha_passes, "tok", "hcaptcha", "s")

    assert anyio.run(submit) is True
