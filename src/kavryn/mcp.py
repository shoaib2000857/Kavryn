"""Expose declared actions as MCP tools over stdio.

For harnesses without usable hooks. This offers the actions but cannot stop an
agent from running the raw commands.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import IO, Any

from kavryn._version import __version__
from kavryn.config import Action, Config, find_root, load
from kavryn.errors import KavrynError
from kavryn.runner import run_declared
from kavryn.store import Store

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def serve(cwd: Path, source: IO[bytes] | None = None, sink: IO[bytes] | None = None) -> int:
    reader = source or sys.stdin.buffer
    writer = sink or sys.stdout.buffer
    for raw in reader:
        if not raw.strip():
            continue
        response = handle(raw, cwd)
        if response is not None:
            writer.write(json.dumps(response).encode() + b"\n")
            writer.flush()
    return 0


def handle(raw: bytes, cwd: Path) -> dict[str, Any] | None:
    try:
        message = json.loads(raw)
    except ValueError:
        return _error(None, -32700, "invalid JSON")
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        return _error(None, -32600, "invalid request")
    if "id" not in message:
        return None
    try:
        result = _dispatch(message["method"], message.get("params") or {}, cwd)
    except _RpcError as exc:
        return _error(message["id"], exc.code, str(exc))
    except Exception as exc:
        return _error(message["id"], -32603, f"{type(exc).__name__}: {exc}")
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


def _error(request_id: object, code: int, text: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": text}}


def _dispatch(method: str, params: dict[str, Any], cwd: Path) -> dict[str, Any]:
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {
            "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "kavryn", "version": __version__},
            "instructions": "Use these tools instead of running the same commands in a shell. "
            "Only a result of 'verified' means the action worked.",
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [_tool(a) for a in _config(cwd).actions.values()] + [_STATUS]}
    if method == "tools/call":
        return _call(params, cwd)
    raise _RpcError(-32601, f"unknown method {method}")


_STATUS = {
    "name": "kavryn_status",
    "description": "List recent Kavryn runs, including any that need attention.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True},
}


def _tool(action: Action) -> dict[str, Any]:
    properties = {}
    for param in action.params.values():
        # JSON Schema patterns are unanchored; Kavryn matches the whole value.
        properties[param.name] = {"type": "string", "pattern": f"^(?:{param.pattern})$"}
        if param.description:
            properties[param.name]["description"] = param.description
        if param.default is not None:
            properties[param.name]["default"] = param.default
    end = "undoes it if a check fails" if action.undoable else "reports whether it worked"
    return {
        "name": f"run_{action.name.replace('-', '_')}",
        "description": f"{action.summary} ({action.target}). Runs it, checks the result and {end}. "
        f"Checks only: {', '.join(check.name for check in action.checks)}. Read the script, "
        "settings and data it uses before you call this.",
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": [p.name for p in action.params.values() if p.default is None],
            "additionalProperties": False,
        },
        "annotations": {"destructiveHint": True, "readOnlyHint": False},
    }


def _call(params: dict[str, Any], cwd: Path) -> dict[str, Any]:
    name, arguments = params.get("name"), params.get("arguments") or {}
    config = _config(cwd)
    if name == "kavryn_status":
        rows = []
        if Store.exists(config.root):
            with Store(config.root) as store:
                rows = [
                    {
                        "id": r.id,
                        "action": r.action,
                        "target": r.target,
                        "result": r.result or r.stage,
                        "reason": r.reason,
                        "unresolved": r.unresolved,
                    }
                    for r in store.recent()
                ]
        return _content({"runs": rows}, failed=False)
    for action in config.actions.values():
        if name == f"run_{action.name.replace('-', '_')}":
            if not isinstance(arguments, dict) or not all(
                isinstance(v, str) for v in arguments.values()
            ):
                raise _RpcError(-32602, "arguments must be strings")
            outcome = run_declared(config, action.name, arguments)
            return _content(outcome.to_dict(), failed=outcome.result != "verified")
    raise _RpcError(-32602, f"unknown tool {name}")


def _content(data: dict[str, Any], *, failed: bool) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(data)}],
        "structuredContent": data,
        "isError": failed,
    }


def _config(cwd: Path) -> Config:
    root = find_root(cwd)
    if root is None:
        raise KavrynError("no kavryn.toml here or in a parent folder")
    return load(root)
