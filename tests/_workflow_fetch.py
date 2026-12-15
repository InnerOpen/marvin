# ruff: noqa: F811 — `ws` is a fixture, not a redefinition
"""Fixtures and helpers that several test modules share, first written for ``test_workflow_fetch``."""

import urllib.error


def _web(monkeypatch, pages: dict) -> list:
    """Answer GET/HEAD from ``pages`` {url: (status | {method: status}, content type, body)}; any other address gives
    no answer. Returns the (method, url) calls made."""
    from marvin.services.integrations import http_client

    calls: list[tuple[str, str]] = []

    def answering(method):
        def send(self, url, *, headers=None, timeout=15):
            calls.append((method, url))
            if url not in pages:
                raise urllib.error.URLError(ConnectionRefusedError("connection refused"))
            status, content_type, body = pages[url]
            status = status[method] if isinstance(status, dict) else status
            return http_client.Response(status_code=status, headers={"Content-Type": content_type}, content=body.encode())

        return send

    monkeypatch.setattr(http_client.MarvinHttpHelper, "get", answering("GET"))
    monkeypatch.setattr(http_client.MarvinHttpHelper, "head", answering("HEAD"))
    return calls
