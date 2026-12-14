"""Which AI provider and MCP server addresses a workspace may point Marvin at.

Production connects for a workspace only to public addresses, by the rule the guarded HTTP client uses, plus the hosts and
networks the operator names in ``AI_ALLOWED_PRIVATE_HOSTS``. Development isn't restricted, as for outgoing webhooks.
Addresses from the server's own settings (``OLLAMA_BASE_URL``…) never come here.

The name is looked up here and again by the library that connects, so this does not pin the connection to the address
it checked.
"""

import ipaddress
import socket

import httpx

from marvin.core.config import get_app_settings
from marvin.schemas.group.webhook import private_destinations_blocked
from marvin.services.integrations.http_client import _is_public_ip

from .base import AIConfigError

ALLOW_SETTING = "AI_ALLOWED_PRIVATE_HOSTS"

_Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class AddressRefusedError(AIConfigError):
    """A workspace's address that this deployment won't connect to."""


def _allowed() -> tuple[set[str], list[_Network]]:
    """The operator's list, split into host names and networks (a single IP address is a network of one)."""
    names: set[str] = set()
    networks: list[_Network] = []
    for entry in str(getattr(get_app_settings(), ALLOW_SETTING) or "").split(","):
        entry = entry.strip().strip("[]").rstrip(".").lower()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            names.add(entry)
    return names, networks


def _may_connect(url: str) -> bool:
    try:
        parsed = httpx.URL(url)  # read as the clients that connect read it
    except httpx.InvalidURL:
        return False
    host = parsed.raw_host.decode("ascii")
    if parsed.scheme not in ("http", "https") or not host:
        return False
    names, networks = _allowed()
    if host.rstrip(".").lower() in names:
        return True
    try:
        addresses = [info[4][0] for info in socket.getaddrinfo(host, parsed.port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        return False
    return bool(addresses) and all(
        _is_public_ip(address) or any(ipaddress.ip_address(address.split("%")[0]) in network for network in networks) for address in addresses
    )


def check_workspace_address(url: str, what: str = "AI provider") -> None:
    """Raise ``AddressRefusedError`` unless Marvin may connect to ``url`` for a workspace. ``what`` names it in the message,
    which quotes only the host: a URL can carry credentials, and what a name resolved to is not the workspace's to know."""
    if not private_destinations_blocked() or _may_connect(url):
        return
    try:
        host = httpx.URL(url).host
    except httpx.InvalidURL:
        host = ""
    target = f"{what} host {host!r}" if host else f"{what} address"
    raise AddressRefusedError(
        f"Marvin won't connect to the {target}: it must be an http(s) URL that resolves to a public address. "
        f"For a server on a private network, the platform operator can allow its host name or network with {ALLOW_SETTING}."
    )


def check_provider_addresses(base_url: str | None, metadata: dict | None) -> None:
    """Every address a workspace's provider settings hold: the base URL, and any URL among the other credentials a
    plugin reads from the metadata (``base_url`` there is overridden by the column, so it is never used)."""
    others = [value for key, value in (metadata or {}).items() if key != "base_url" and isinstance(value, str) and "://" in value]
    for url in [base_url, *others]:
        if url:
            check_workspace_address(url)
