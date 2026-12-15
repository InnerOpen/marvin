"""The client IP rate limits and spam checks see: uvicorn reads X-Forwarded-For only from TRUSTED_PROXIES, from its right-hand end."""

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from marvin.services.security.client_info import CLOUDFLARE_RANGES, get_client_ip, trusted_proxy_hosts

POD = "10.129.1.35"  # the tunnel or UI pod that connects to the API
CLOUDFLARE = "104.16.1.1"  # inside 104.16.0.0/13
VISITOR = "198.51.100.7"


def _app(setting: str) -> FastAPI:
    """The real app's wiring: the resolver uvicorn is configured with, in front of a handler that reports the address."""
    app = FastAPI()

    @app.get("/ip")
    def ip(request: Request) -> str:
        return get_client_ip(request)

    return ProxyHeadersMiddleware(app, trusted_hosts=trusted_proxy_hosts(setting))  # type: ignore[return-value]


def _seen(setting: str, peer: str, forwarded: str | None) -> str:
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    return TestClient(_app(setting), client=(peer, 50000)).get("/ip", headers=headers).json()


def test_nothing_is_trusted_by_default_so_a_caller_cannot_choose_its_address():
    assert _seen("", VISITOR, "1.2.3.4") == VISITOR
    assert _seen("", POD, "1.2.3.4") == POD


def test_a_trusted_proxy_passes_the_visitor_on():
    assert _seen("10.128.0.0/14", POD, VISITOR) == VISITOR


def test_an_untrusted_peer_cannot_pass_one_on():
    assert _seen("10.128.0.0/14", "192.0.2.50", "1.2.3.4") == "192.0.2.50"


def test_a_forged_first_entry_does_not_win_when_the_proxy_appends_the_real_address():
    # Cloudflare appends the connecting address; the walk starts at the right and stops at the first address it does not trust.
    assert _seen("10.128.0.0/14", POD, f"1.2.3.4, {VISITOR}") == VISITOR


def test_a_site_proxy_on_cloudflare_passes_its_visitor_when_cloudflare_is_trusted():
    forwarded = f"{VISITOR}, {CLOUDFLARE}"
    assert _seen("10.128.0.0/14,cloudflare", POD, forwarded) == VISITOR
    assert _seen("10.128.0.0/14", POD, forwarded) == CLOUDFLARE  # without it, the proxy's own address is what counts


def test_the_setting_is_cleaned_up_before_uvicorn_sees_it():
    assert trusted_proxy_hosts("") == "127.0.0.1"
    assert trusted_proxy_hosts("not-an-ip, 10.0.0.0/8 ,203.0.113.4") == "10.0.0.0/8,203.0.113.4"
    assert trusted_proxy_hosts("Cloudflare").split(",") == list(CLOUDFLARE_RANGES)


@pytest.mark.parametrize("ip", CLOUDFLARE_RANGES)
def test_every_cloudflare_range_is_a_valid_network(ip):
    import ipaddress

    ipaddress.ip_network(ip)
