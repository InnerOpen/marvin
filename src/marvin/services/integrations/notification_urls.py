"""The SSRF guard for Apprise notification URLs.

Apprise sends through its own HTTP, SMTP and XMPP stacks, not the pinned-IP client (``http_client``) every other provider is
handed, so a URL an admin saves as the credential (``json://10.0.0.5/…``, ``mailto://…?smtp=169.254.169.254``) would otherwise
make the server call internal addresses. This checks the URLs before they are saved and before every send: each host the
URL would connect to must resolve, and only to public addresses (``http_client._is_public_ip``). Chat and mail services that
Apprise reaches at a fixed public endpoint (Slack, Discord, Telegram…) carry tokens where a host would be and are not checked.

A name is resolved here and again by Apprise when it connects, so DNS that changes in between is not caught, and nor is a
redirect: closing that needs Apprise itself to connect through the pinned client.
"""

import re
from urllib.parse import parse_qs, unquote

from .http_client import SsrfError, _host_is_public

GUARDED_PROVIDERS = frozenset({"apprise"})
"""Provider slugs whose credential is a list of notification URLs."""

GENERIC_SCHEMES = frozenset({"json", "jsons", "form", "forms", "xml", "xmls", "http", "https"})
"""Always a host the admin names: the generic webhook senders, and a plain web URL."""

# Apprise's own URL splitter (apprise/utils/parse.py URL_DETECTION_RE): a credential holds several URLs split by whitespace or
# commas, and a URL may itself contain the other separators, so split exactly as Apprise will.
_URL_RE = re.compile(r"([a-z0-9]+?:\/\/.*?)(?=$|[\s,]{1,32}[a-z0-9]{1,32}?:\/\/)", re.I)
_QUERY_HOSTS = ("smtp", "xmpp")  # query arguments that name the server to connect to (mailto://…?smtp=host, xmpp://…?xmpp=host)
_PLUGIN_HOSTS = ("host", "smtp_host", "xmpp_host")


class UnsafeNotificationUrlError(SsrfError):
    """A notification URL would connect to a host that is not a public address."""


def split_urls(secret: str | None) -> list[str]:
    """The URLs in a credential, as Apprise will read them."""
    return _URL_RE.findall((secret or "").rstrip())


def _name(position: int, url: str) -> str:
    """Name a URL in an error without repeating it: an Apprise URL is the credential."""
    scheme = url.split("://", 1)[0].lower()
    return f"URL {position} ({scheme}://...)"


def _bare_host(candidate: str) -> str:
    """``host`` from ``host``, ``host:port`` or ``[v6]:port``."""
    candidate = unquote(candidate).strip()
    if candidate.startswith("["):
        return candidate[1:].split("]", 1)[0]
    return candidate.split(":", 1)[0]


def _url_hosts(url: str) -> list[str]:
    """Every host the URL's text can be read as naming. Wider than what Apprise reads: ``json://u@127.0.0.1@a.com`` is
    ``a.com`` to urllib and ``127.0.0.1`` to Apprise, ``json:///127.0.0.1`` has its host in the path, so all are candidates."""
    rest, _, tail = url.split("://", 1)[1].partition("?")
    authority = re.split(r"[/#]", rest, maxsplit=1)[0] or re.split(r"[/#]", rest.lstrip("/"), maxsplit=1)[0]
    segments = authority.split("@")
    hosts = [_bare_host(s) for s in (segments[1:] or segments)]  # userinfo ends at the first "@"
    query = parse_qs(tail.split("#", 1)[0])
    hosts += [_bare_host(v) for key, values in query.items() if key.lower() in _QUERY_HOSTS for v in values]
    return [h for h in hosts if h]


def _looks_like_host(host: str) -> bool:
    return host.lower() == "localhost" or "." in host or ":" in host  # a name, an address or an IPv6 literal; not a bare token


def _apprise_takes_host(scheme: str) -> bool | None:
    """Whether Apprise's plugin for ``scheme`` connects to a host the URL names (its URL template has a ``{host}``), or None
    when Apprise is not here to say."""
    try:
        from apprise import NotificationManager

        manager = NotificationManager()
        return any("{host}" in t for t in manager[scheme].templates) if scheme in manager else None
    except Exception:  # noqa: BLE001 — Apprise missing or changed: fall back to what the text looks like
        return None


def _plugin_hosts(url: str) -> list[str]:
    """The hosts Apprise itself reads out of the URL, which is the address it will connect to (``_url_hosts`` is the text's
    reading). Only for a plugin that connects to a host the URL names."""
    try:
        import apprise

        client = apprise.Apprise()
        client.add(url)
        return [
            _bare_host(host)
            for plugin in client
            if any("{host}" in t for t in getattr(type(plugin), "templates", ()))
            for attr in _PLUGIN_HOSTS
            if isinstance(host := getattr(plugin, attr, None), str) and host
        ]
    except Exception:  # noqa: BLE001 — Apprise missing: the text's reading above still stands
        return []


def _public(host: str) -> bool:
    try:
        return _host_is_public(host)
    except (UnicodeError, ValueError):  # a label too long or malformed for the resolver: not a host to call
        return False


def check_notification_urls(secret: str | None) -> None:
    """Raise ``UnsafeNotificationUrlError`` if a URL in the credential would connect to anything but a public address."""
    for position, url in enumerate(split_urls(secret), 1):
        scheme = url.split("://", 1)[0].lower()
        takes_host = GENERIC_SCHEMES.__contains__(scheme) or _apprise_takes_host(scheme)
        hosts = _url_hosts(url) + (_plugin_hosts(url) if takes_host is not False else [])
        for host in hosts:
            if takes_host or (takes_host is None and _looks_like_host(host)):
                if not _public(host):
                    raise UnsafeNotificationUrlError(
                        f"{_name(position, url)} points at a host that is not a public address, or does not resolve. "
                        "Notification URLs must reach public hosts only."
                    )


def check_credential(provider_slug: str | None, secret: str | None) -> None:
    """``check_notification_urls`` for a provider whose credential is notification URLs; any other provider is not checked."""
    if provider_slug in GUARDED_PROVIDERS:
        check_notification_urls(secret)
