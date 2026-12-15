# ruff: noqa: F811 — the `client` / `on` / `ws` fixtures are imported, then named as parameters
"""Fixtures and helpers that several test modules share, first written for ``test_remote_mcp_server``."""

import json

from tests._remote_mcp_oauth import _mcp, _rpc_body, client  # noqa: F401


def _call(client, token, session, method, params=None, rpc_id=2) -> dict:
    return _rpc_body(_mcp(client, token, method, params, session=session, rpc_id=rpc_id))


def _tools(client, token, session) -> list[dict]:
    return _call(client, token, session, "tools/list")["result"]["tools"]


def _tool(client, token, session, name, args=None) -> tuple[bool, dict]:
    result = _call(client, token, session, "tools/call", {"name": name, "arguments": args or {}})["result"]
    return result.get("isError", False), json.loads(result["content"][0]["text"])
