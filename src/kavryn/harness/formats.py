"""One small translator per harness: its JSON in, its JSON out."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

Payload = dict[str, Any]


@dataclass(frozen=True)
class Event:
    """The parts of a hook call Kavryn needs, whatever the harness calls them."""

    cwd: Path
    session: str
    command: str = ""
    powershell: bool = False
    continued: bool = False
    background_tasks: bool = False


class Format(Protocol):
    name: str

    def read(self, data: Payload) -> Event: ...
    def allow(self) -> Payload | None: ...
    def deny(self, reason: str) -> Payload: ...
    def context(self, text: str) -> Payload: ...
    def keep_working(self, feedback: str) -> Payload: ...
    def notice(self, text: str) -> Payload: ...


class ClaudeCode:
    name = "claude-code"

    def read(self, data: Payload) -> Event:
        tool = data.get("tool_input")
        command = tool.get("command", "") if isinstance(tool, dict) else ""
        return Event(
            cwd=Path(data.get("cwd") or "."),
            session=str(data.get("session_id") or "unknown"),
            command=_as_text(command),
            powershell=data.get("tool_name") == "PowerShell",
            continued=bool(data.get("stop_hook_active")),
            background_tasks=bool(data.get("background_tasks")),
        )

    def allow(self) -> Payload | None:
        return None

    def deny(self, reason: str) -> Payload:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }

    def context(self, text: str) -> Payload:
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}

    def keep_working(self, feedback: str) -> Payload:
        return {"decision": "block", "reason": feedback}

    def notice(self, text: str) -> Payload:
        return {"systemMessage": text}


class Codex(ClaudeCode):
    """Codex uses the same JSON shapes for the events Kavryn needs."""

    name = "codex"


class Gemini(ClaudeCode):
    name = "gemini"

    def deny(self, reason: str) -> Payload:
        return {"decision": "deny", "reason": reason}

    def keep_working(self, feedback: str) -> Payload:
        return {"decision": "deny", "reason": feedback}


class Cursor:
    name = "cursor"

    def read(self, data: Payload) -> Event:
        roots = data.get("workspace_roots")
        fallback = roots[0] if isinstance(roots, list) and roots else "."
        return Event(
            cwd=Path(data.get("cwd") or fallback),
            session=str(data.get("conversation_id") or data.get("session_id") or "unknown"),
            command=_as_text(data.get("command", "")),
            continued=int(data.get("loop_count") or 0) > 0,
        )

    def allow(self) -> Payload | None:
        return {"permission": "allow"}

    def deny(self, reason: str) -> Payload:
        first = reason.splitlines()[0]
        return {"permission": "deny", "user_message": first, "agent_message": reason}

    def context(self, text: str) -> Payload:
        return {"additional_context": text}

    def keep_working(self, feedback: str) -> Payload:
        return {"followup_message": feedback}

    def notice(self, text: str) -> Payload:
        # Cursor's stop hook has no field for a message to the user.
        del text
        return {}


FORMATS: dict[str, Format] = {f.name: f for f in (ClaudeCode(), Codex(), Gemini(), Cursor())}


def _as_text(command: object) -> str:
    if isinstance(command, list):
        import shlex

        return shlex.join(str(word) for word in command)
    return command if isinstance(command, str) else ""
