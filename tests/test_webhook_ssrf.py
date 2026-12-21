"""Outgoing webhooks in production connect to public addresses only, whatever the host name says and wherever a redirect
points. Real sockets on the loopback: 127.0.0.2 stands in for a public address, 127.0.0.1 is the private one."""

import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from pydantic import AnyHttpUrl, TypeAdapter

from marvin.core.config import get_app_settings
from marvin.services.automation.actions.webhook import run_webhook
from marvin.services.automation.authz import ROLE_ADMIN
from marvin.services.automation.runner import AutomationActionError
from marvin.services.event_bus_service import publisher
from marvin.services.event_bus_service.event_types import Event, EventBusMessage, EventTypes

PUBLIC, PRIVATE = "127.0.0.2", "127.0.0.1"
HOSTS = {"public.example.test": PUBLIC, "internal.example.test": PRIVATE}


class _Server:
    """A loopback server that records what reaches it; ``redirect`` makes it answer 302/307 instead of 200."""

    def __init__(self, address: str):
        self.seen: list[SimpleNamespace] = []
        self.redirect: tuple[int, str] | None = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                server.seen.append(SimpleNamespace(method=self.command, path=self.path, headers=dict(self.headers), body=body))
                status, location = server.redirect or (200, None)
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            do_GET = do_POST = do_PUT = do_DELETE = _answer

            def log_message(self, *args): ...

        self.http = ThreadingHTTPServer((address, 0), Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def url(self, host: str, path: str = "/hook") -> str:
        return f"http://{host}:{self.port}{path}"


@pytest.fixture
def net(monkeypatch):
    """Production, two servers, and names that resolve to them. ``logged`` is the delivery log."""
    from marvin.services.integrations import http_client

    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kwargs: real(HOSTS.get(host, host), *args, **kwargs))
    monkeypatch.setattr(http_client, "_is_public_ip", lambda address: address == PUBLIC)
    monkeypatch.setattr(get_app_settings(), "PRODUCTION", True)
    logged: list[dict] = []
    monkeypatch.setattr(publisher, "_log_webhook_execution", lambda *args, **kwargs: logged.append(kwargs))
    monkeypatch.setattr(publisher, "_announce_delivery_failure", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher.time, "sleep", lambda _s: None)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    public, private = _Server(PUBLIC), _Server(PRIVATE)
    yield SimpleNamespace(public=public, private=private, logged=logged)
    for server in (public, private):
        server.http.shutdown()
        server.http.server_close()


def _deliver(net, url: str, method: str = "POST", headers: dict | None = None) -> str:
    """Deliver an event to ``url`` as the event bus does; returns the delivery's final status."""
    et = EventTypes.webhook_triggered
    event = Event(message=EventBusMessage.from_type(et), event_type=et, integration_id="t", document_data=None, workspace_id=uuid.uuid4())
    publisher.WebhookPublisher().publish(event, [url], method=method, webhook_id=uuid.uuid4(), group_id=uuid.uuid4(), headers=headers)
    return net.logged[-1]["status"]


def _step(url: str, method: str = "POST") -> dict:
    """The workflow `webhook` step with a raw URL."""
    return run_webhook(None, "G", {"kind": "webhook", "url": url, "method": method}, {"event": {}, "depth": 0}, authorizer_role=ROLE_ADMIN)


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_a_name_that_resolves_to_a_private_address_is_not_delivered_to(net, method):
    assert _deliver(net, net.private.url("internal.example.test"), method) == "failed"

    assert net.private.seen == []
    assert "non-public host" in net.logged[-1]["error_message"]


@pytest.mark.parametrize("status", [302, 307])
def test_a_redirect_to_a_private_address_is_not_followed(net, status):
    net.public.redirect = (status, net.private.url("internal.example.test", "/metadata"))

    assert _deliver(net, net.public.url("public.example.test")) == "failed"
    assert net.private.seen == []


def test_a_workflow_webhook_step_is_refused_a_private_address(net):
    with pytest.raises(AutomationActionError, match="non-public host"):
        _step(net.private.url("internal.example.test"))

    assert net.private.seen == []


def test_a_workflow_webhook_step_still_follows_no_redirect(net):
    net.public.redirect = (302, net.public.url("public.example.test", "/elsewhere"))

    with pytest.raises(AutomationActionError, match="302"):
        _step(net.public.url("public.example.test"))

    assert [r.path for r in net.public.seen] == ["/hook"]


def test_a_public_delivery_sends_its_body_headers_and_the_urls_credentials(net):
    url = f"http://user:pa%40ss@public.example.test:{net.public.port}/hook"

    assert _deliver(net, url, headers={"X-Key": "k"}) == "success"

    (request,) = net.public.seen
    assert request.headers["X-Key"] == "k" and request.headers["Content-Type"] == "application/json"
    assert request.headers["Authorization"] == "Basic dXNlcjpwYUBzcw=="  # user:pa@ss
    assert b'"integration_id"' in request.body or b'"integrationId"' in request.body


def test_a_redirect_to_another_host_is_followed_without_the_authorization_header(net, monkeypatch):
    other = _Server(PUBLIC)
    monkeypatch.setitem(HOSTS, "other.example.test", PUBLIC)
    net.public.redirect = (302, other.url("other.example.test", "/moved"))
    try:
        assert _deliver(net, net.public.url("public.example.test"), headers={"Authorization": "Bearer t"}) == "success"
        assert net.public.seen[0].headers["Authorization"] == "Bearer t"
        assert "Authorization" not in other.seen[0].headers
    finally:
        other.http.shutdown()
        other.http.server_close()


def test_a_dev_install_still_delivers_to_its_own_machine(net, monkeypatch):
    monkeypatch.setattr(get_app_settings(), "PRODUCTION", False)

    assert _deliver(net, net.private.url("internal.example.test")) == "success"
    assert _step(net.private.url("internal.example.test"))["status_code"] == 200
    assert len(net.private.seen) == 2


def test_a_delivery_to_a_webhooks_stored_url_object_is_sent(net):
    """The event bus hands the publisher a webhook's pydantic URL, not a string; production delivered none of them
    (`'HttpUrl' object has no attribute 'split'`) until the publisher took the text of each address."""
    url = TypeAdapter(AnyHttpUrl).validate_python(net.public.url("public.example.test"))

    assert _deliver(net, url) == "success"
    assert [r.path for r in net.public.seen] == ["/hook"]
