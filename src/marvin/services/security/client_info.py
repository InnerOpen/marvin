"""Who is on the other end of a public request.

The API sits behind Cloudflare (and a site's own server-side form proxy in front of that), so the socket peer is often the last
hop, not the visitor. Uvicorn resolves that before the app runs: it reads ``X-Forwarded-For`` only when the connection comes from
one of ``TRUSTED_PROXIES`` and takes the right-most address that is not itself a trusted proxy, so a header the caller wrote
cannot name the address (Cloudflare appends the real connecting IP to the end of the list). By the time a handler runs,
``request.client.host`` is that address. This module never reads the forwarding headers itself.
"""

import ipaddress
from dataclasses import dataclass

from fastapi import Request

UNKNOWN_IP = "unknown"

# Cloudflare's published ranges (https://www.cloudflare.com/ips/). Trusting them lets a site's own server-side proxy, which runs
# on Cloudflare, pass the visitor's address along: the walk skips Cloudflare's hop and stops at the visitor it reported.
CLOUDFLARE_RANGES = (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
)  # fmt: skip


def trusted_proxy_hosts(setting: str) -> str:
    """The ``TRUSTED_PROXIES`` setting as the comma-separated list uvicorn's ``forwarded_allow_ips`` takes. ``cloudflare`` expands
    to its ranges; anything that is not an address or a range is dropped, and an empty result trusts loopback only."""
    hosts: list[str] = []
    for item in (part.strip() for part in setting.split(",")):
        if item.lower() == "cloudflare":
            hosts.extend(CLOUDFLARE_RANGES)
            continue
        try:
            ipaddress.ip_network(item, strict=False)
        except ValueError:
            continue
        hosts.append(item)
    return ",".join(hosts) or "127.0.0.1"


def get_client_ip(request: Request) -> str:
    """The visitor's address, as uvicorn resolved it from the trusted proxies (the socket peer when none applies)."""
    if request.client and request.client.host:
        return request.client.host
    return UNKNOWN_IP


@dataclass(frozen=True)
class ClientInfo:
    """The submitter's network fingerprint, as far as the headers tell us."""

    ip_address: str
    user_agent: str | None
    referer: str | None

    @classmethod
    def from_request(cls, request: Request) -> "ClientInfo":
        return cls(
            ip_address=get_client_ip(request),
            user_agent=request.headers.get("user-agent"),
            referer=request.headers.get("referer"),
        )

    def as_metadata(self) -> dict:
        return {"ip_address": self.ip_address, "user_agent": self.user_agent, "referer": self.referer}
