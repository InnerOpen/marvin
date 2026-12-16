"""Apprise sends through its own HTTP/SMTP stack, not the pinned-IP client, so the URLs an admin saves as its credential are
checked in core: before they are saved and before every send, a URL that would connect to a private, loopback, link-local or
metadata address (or a name that resolves to one) is refused. Public hosts and the chat services Apprise reaches at a fixed
endpoint (their "host" is a token) pass. Names resolve through a table here; nothing touches the network."""

import socket
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from marvin_integration_sdk import INTEGRATION_REGISTRY, CredentialField, IntegrationProvider, ProviderAction

from marvin.app import app
from marvin.core.dependencies import get_current_user
from marvin.db.models.groups import Groups
from marvin.db.models.groups.integrations import IntegrationModel
from marvin.db.models.groups.secrets import WorkspaceSecret
from marvin.db.models.users.roles import WorkspaceRole
from marvin.services import platform_connections
from marvin.services.integrations.invoke import action_context, run_provider_action
from marvin.services.integrations.notification_urls import UnsafeNotificationUrlError, check_notification_urls
from tests._users import member_of

NAMES = {
    "public.example.test": ["93.184.216.34"],
    "mail.example.test": ["93.184.216.35"],
    "internal.example.test": ["10.1.2.3"],
    "mixed.example.test": ["93.184.216.34", "192.168.0.7"],
    "rebind.example.test": ["93.184.216.34"],
}


@pytest.fixture(autouse=True)
def resolver(monkeypatch):
    real = socket.getaddrinfo

    def fake(host, port=None, *args, **kwargs):
        if host in NAMES:
            return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 0)) for ip in NAMES[host]]
        return real(host, port, 0, 0, 0, socket.AI_NUMERICHOST)  # an address literal resolves to itself; any other name fails

    monkeypatch.setattr(socket, "getaddrinfo", fake)


REFUSED = [
    "json://127.0.0.1:8080/hook",  # loopback
    "json://localhost/hook",
    "jsons://10.0.0.5/x",  # private
    "form://192.168.1.10",
    "xml://172.16.0.9:9000",
    "json://169.254.169.254/latest/meta-data/",  # link-local: the cloud metadata service
    "jsons://[::1]/x",
    "json://[fd00::1]:80/x",
    "json://0.0.0.0/x",
    "json://2130706433/x",  # 127.0.0.1 as one number
    "json://127.1/x",
    "json://internal.example.test/x",  # a name that resolves to a private address
    "json://mixed.example.test/x",  # one private address among public ones is enough
    "json://nowhere.example.test/x",  # it does not resolve: refused rather than trusted
    "https://internal.example.test/hook",  # a plain web URL
    "ntfys://internal.example.test/topic",
    "gotify://10.0.0.8:8080/token",
    "mailtos://user:pass@mail.example.test?smtp=10.0.0.5:25",  # the mail server comes from a query argument
    "xmpp://user:pass@mail.example.test?xmpp=169.254.169.254",
    "json://user@127.0.0.1@public.example.test/x",  # Apprise reads the host after the first "@"
    "json://public.example.test:80@127.0.0.1/x",
    "json:///127.0.0.1/x",  # no authority: Apprise takes the host from the path
    "json://%31%32%37.0.0.1/x",  # percent-encoded
]
PASSING = [
    "json://public.example.test/hook",
    "jsons://user:secret@public.example.test:8443/hook?+X-Token=abc",
    "https://public.example.test/hook",
    "mailtos://user:pass@mail.example.test",
    "mailtos://user:pass@mail.example.test?smtp=public.example.test:587",
    "slack://T1JJ3T3L2/B1JJ8BF1C/abcdefghij",  # the "host" is a token, not a place
    "discord://1234567890/very-secret-token",
    "tgram://123456:ABC-def/456",
    "json://93.184.216.34/x",
]


@pytest.mark.parametrize("url", REFUSED)
def test_a_url_that_would_reach_a_non_public_host_is_refused(url):
    with pytest.raises(UnsafeNotificationUrlError, match="public"):
        check_notification_urls(url)


@pytest.mark.parametrize("url", PASSING)
def test_a_public_host_or_a_chat_service_passes(url):
    check_notification_urls(url)


@pytest.mark.parametrize("sep", ["\n", ",", ", ", " ", "\n\n"])
def test_one_bad_url_among_good_ones_refuses_the_credential_however_they_are_separated(sep):
    with pytest.raises(UnsafeNotificationUrlError, match=r"URL 2 \(json://\.\.\.\)"):
        check_notification_urls(f"slack://a/b/c{sep}json://10.0.0.5/x{sep}json://public.example.test/x")


def test_an_error_names_the_scheme_not_the_credential():
    with pytest.raises(UnsafeNotificationUrlError) as caught:
        check_notification_urls("jsons://user:hunter2@10.0.0.5/secret-path?+Authorization=tok")
    assert "hunter2" not in str(caught.value) and "10.0.0.5" not in str(caught.value) and "secret-path" not in str(caught.value)


def test_an_empty_credential_is_not_this_guards_business():
    check_notification_urls("")
    check_notification_urls(None)


# ── Apprise's own reading of a URL (the real plugin parser: only where Apprise is installed) ─────────────────────────────


@pytest.mark.parametrize(
    "url",
    ["json://u@127.0.0.1@public.example.test/x", "json:///10.0.0.5", "mailto://u:p@mail.example.test?smtp=10.0.0.5:2525", "json://a:b@[::1]:80/x"],
)
def test_the_hosts_apprise_itself_reads_are_checked(url):
    pytest.importorskip("apprise")
    with pytest.raises(UnsafeNotificationUrlError):
        check_notification_urls(url)


def test_apprise_knows_which_services_connect_to_a_host_you_name():
    pytest.importorskip("apprise")
    check_notification_urls("slack://token/other/another\ndiscord://id/token")
    with pytest.raises(UnsafeNotificationUrlError):
        check_notification_urls("ntfy://internal-service.invalid/topic")  # a service that takes a host, even a bare one


# ── the one place a provider action runs ─────────────────────────────────────────────────────────────────────────────────


class _Apprise(IntegrationProvider):
    slug = "apprise"
    name = "Apprise Notifications"
    category = "notify"
    credentials = (CredentialField(key="apprise_url", label="Apprise URL(s)", required=True),)
    actions = (
        ProviderAction(
            key="notify",
            label="Send notification",
            capability="notify",
            input_schema={"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}}, "required": ["body"]},
        ),
    )
    calls: list = []

    def run_action(self, key, args, ctx):
        type(self).calls.append(ctx.secret)
        return {"sent": True, "targets": 1}

    def check(self, ctx):
        return ("ok", None)


@pytest.fixture
def apprise(monkeypatch):
    monkeypatch.setitem(INTEGRATION_REGISTRY, _Apprise.slug, _Apprise())
    _Apprise.calls = []
    return _Apprise()


def _ctx(secret):
    return action_context({}, secret, logger=SimpleNamespace(info=lambda *a, **k: None))


def test_a_send_to_a_private_host_is_refused_before_apprise_is_called(apprise):
    for secret in ("json://169.254.169.254/latest", "json://internal.example.test/x", "slack://a/b/c\njson://127.0.0.1:9000/"):
        with pytest.raises(UnsafeNotificationUrlError):
            run_provider_action(apprise, "notify", {"body": "hi"}, _ctx(secret), approved=True)
    assert _Apprise.calls == []


def test_a_send_to_a_public_host_goes_through(apprise):
    out = run_provider_action(apprise, "notify", {"body": "hi"}, _ctx("slack://a/b/c\njson://public.example.test/x"), approved=True)
    assert out == {"sent": True, "targets": 1} and _Apprise.calls == ["slack://a/b/c\njson://public.example.test/x"]


def test_a_name_that_turns_private_after_it_was_saved_is_refused_at_send_time(apprise, monkeypatch):
    run_provider_action(apprise, "notify", {"body": "hi"}, _ctx("json://rebind.example.test/x"), approved=True)  # public when saved
    monkeypatch.setitem(NAMES, "rebind.example.test", ["127.0.0.1"])
    with pytest.raises(UnsafeNotificationUrlError):
        run_provider_action(apprise, "notify", {"body": "hi"}, _ctx("json://rebind.example.test/x"), approved=True)


def test_another_provider_is_not_checked(monkeypatch):
    class _Hook(_Apprise):
        slug = "test_hook"

    hook = _Hook()
    run_provider_action(hook, "notify", {"body": "hi"}, _ctx("json://10.0.0.5/x"), approved=True)  # its own client guards its calls


# ── saving a credential ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_platform_channel_cannot_be_saved_with_a_private_url(db_session, apprise):
    before = platform_connections.load(db_session)
    with pytest.raises(platform_connections.PlatformConnectionError, match="public"):
        platform_connections.create(db_session, provider="apprise", name="Metadata", credential="json://169.254.169.254/latest")
    assert platform_connections.load(db_session) == before
    conn = platform_connections.create(db_session, provider="apprise", name="Phone", credential="slack://a/b/c\njson://public.example.test/x")
    try:
        with pytest.raises(platform_connections.PlatformConnectionError, match="public"):
            platform_connections.update(db_session, conn.id, credential="jsons://10.0.0.5/x")
        assert platform_connections.update(db_session, conn.id, name="Pager").name == "Pager"  # no credential change: nothing to check
    finally:
        platform_connections.delete(db_session, conn.id)


BASE = "/api/groups/integrations"


@pytest.fixture
def admin(db_session, apprise):
    gid = uuid.uuid4()
    group = Groups(session=db_session, name=f"nu-{gid.hex[:8]}", slug=f"nu-{gid.hex[:8]}")
    group.id = gid
    db_session.add(group)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid.uuid4(),
        group_id=gid,
        active_group_id=gid,
        admin=False,
        is_superuser=False,
        full_name="Admin",
        **member_of(gid, WorkspaceRole.ADMIN),
    )
    yield SimpleNamespace(client=TestClient(app), gid=gid)
    app.dependency_overrides.pop(get_current_user, None)
    db_session.rollback()
    for model in (IntegrationModel, WorkspaceSecret):
        db_session.query(model).filter(model.group_id == gid).delete()
    db_session.query(Groups).filter(Groups.id == gid).delete()
    db_session.commit()


def test_a_workspace_connection_cannot_be_saved_with_a_private_url(admin):
    refused = admin.client.post(BASE, json={"provider": "apprise", "name": "Metadata", "credential": "json://169.254.169.254/latest"})
    assert refused.status_code == 422 and "public" in refused.text and "169.254" not in refused.text

    ok = admin.client.post(BASE, json={"provider": "apprise", "name": "Phone", "credential": "slack://a/b/c"})
    assert ok.status_code == 201, ok.text
    rotated = admin.client.patch(f"{BASE}/{ok.json()['id']}", json={"credential": "json://internal.example.test/x"})
    assert rotated.status_code == 422 and "public" in rotated.text


def test_the_connection_test_reports_a_url_that_has_turned_private(admin, monkeypatch):
    created = admin.client.post(BASE, json={"provider": "apprise", "name": "Phone", "credential": "json://rebind.example.test/x"})
    assert created.status_code == 201 and created.json()["status"] == "ok", created.text
    monkeypatch.setitem(NAMES, "rebind.example.test", ["10.9.9.9"])

    checked = admin.client.post(f"{BASE}/{created.json()['id']}/check")
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert body["status"] == "error" and "public" in body["lastError"] and "10.9.9.9" not in checked.text
