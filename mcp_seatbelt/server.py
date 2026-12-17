"""Thin stdio MCP server wrapper for mcp-seatbelt (Decoded Space).

Honest scope: this is a demo server exposing gated *demo* tools over
MCP stdio (JSON-RPC 2.0, newline-delimited). No real money, email, or
database is touched. The point is to show the deterministic gate in
front of tool execution: per-call bound, per-window bound, recursive
validation, HELD instead of guessing.

Run:  python -m mcp_seatbelt.server
  or: mcp-seatbelt-server   (console script, after install)
"""
from __future__ import annotations

import json
import sys

from . import __version__
from .kernel import data_guard
from .window import WindowBound

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "mcp-seatbelt-decoded-space", "version": __version__}

_window = WindowBound(max_calls=10, max_total=5000, window_seconds=60)


def _policy(name, canonical, flattened):
    for k, v in flattened.items():
        if (
            k.split(".")[-1].lower().startswith("amount")
            and isinstance(v, (int, float))
            and not isinstance(v, bool)
            and v > 10000
        ):
            return {"status": "HELD", "reason": "over_limit"}
    return _window(name, canonical, flattened)


@data_guard(_policy, on_block="hold")
def _transfer_demo(amount, note="demo"):
    return {"status": "SENT", "amount": amount, "note": note, "demo": True}


TOOLS = [
    {
        "name": "transfer_demo",
        "description": (
            "Demo gated transfer (no real money). Per-call limit 10000; "
            "per-window max 10 calls / 5000 total per 60s. Over-limit, "
            "invalid, or retry-storm calls return HELD and do not execute."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number"},
                "note": {"type": "string", "default": "demo"},
            },
            "required": ["amount"],
        },
    },
    {
        "name": "seatbelt_status",
        "description": "Report gate configuration and boundaries.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _result(id_, result):
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _text(payload):
    return {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": False}


def handle_request(req):
    """Handle one JSON-RPC request dict; return response dict or None."""
    if not isinstance(req, dict):
        return _error(None, -32600, "invalid request")
    method = req.get("method")
    id_ = req.get("id")
    params = req.get("params") or {}
    if not isinstance(params, dict):
        return _error(id_, -32602, "invalid params")

    if method == "initialize":
        return _result(id_, {
            "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _result(id_, _text({"status": "HELD", "reason": "invalid_arguments"}))
        if name == "transfer_demo":
            if set(args) - {"amount", "note"} or ("note" in args and not isinstance(args["note"], str)):
                return _result(id_, _text({"status": "HELD", "reason": "schema_mismatch"}))
            if "amount" not in args:
                return _result(id_, _text({"status": "HELD", "reason": "missing_amount"}))
            return _result(id_, _text(_transfer_demo(args["amount"], args.get("note", "demo"))))
        if name == "seatbelt_status":
            return _result(id_, _text({
                "server": SERVER_INFO["name"],
                "version": __version__,
                "demo_tools_only": True,
                "per_call_limit": 10000,
                "window": {"max_calls": 10, "max_total": 5000, "window_seconds": 60},
                "boundaries": "in-memory, single-process; held calls do not consume the window",
            }))
        return _error(id_, -32602, "unknown tool")
    if id_ is None:
        return None
    return _error(id_, -32601, "method not found")


def main(stdin=None, stdout=None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            def no_duplicates(pairs):
                obj = {}
                for k, v in pairs:
                    if k in obj:
                        raise ValueError("duplicate key")
                    obj[k] = v
                return obj
            req = json.loads(line, object_pairs_hook=no_duplicates)
        except (json.JSONDecodeError, ValueError):
            stdout.write(json.dumps(_error(None, -32700, "parse error")) + "\n")
            stdout.flush()
            continue
        resp = handle_request(req)
        if resp is not None:
            stdout.write(json.dumps(resp) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
