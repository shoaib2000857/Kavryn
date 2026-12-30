"""Entry point for hooks: ``kavryn hook <harness> <start|command|stop>``.

This runs before every shell command, so it imports as little as possible.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from kavryn import guard
from kavryn.harness.formats import FORMATS, Format, Payload

EVENTS = ("start", "command", "stop")


def main(args: list[str], raw: bytes | None = None) -> int:
    if len(args) != 2 or args[0] not in FORMATS or args[1] not in EVENTS:
        print(f"usage: kavryn hook <{'|'.join(FORMATS)}> <{'|'.join(EVENTS)}>", file=sys.stderr)
        return 2
    adapter, event = FORMATS[args[0]], args[1]
    try:
        # utf-8-sig: Windows shells may add a byte order mark.
        data = json.loads((sys.stdin.buffer.read() if raw is None else raw).decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        response = respond(adapter, event, data)
    except Exception as exc:
        # A guard that breaks must not quietly let a risky command through.
        problem = f"Kavryn's hook failed ({type(exc).__name__}: {exc}). Run `kavryn doctor`"
        response = adapter.deny(problem) if event == "command" else adapter.notice(problem)
    if response is not None:
        sys.stdout.write(json.dumps(response) + "\n")
    return 0


def respond(adapter: Format, event: str, data: Payload) -> Payload | None:
    call = adapter.read(data)
    if event == "command":
        reason = guard.check_command(call.command, call.cwd, powershell=call.powershell)
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if reason is None and project and not call.cwd.is_relative_to(project):
            # The shell wandered out of the project, but its actions still apply.
            reason = guard.check_command(call.command, Path(project), powershell=call.powershell)
        return adapter.allow() if reason is None else adapter.deny(reason)
    if event == "start":
        guard.begin_session(call.cwd, call.session, adapter.name)
        text = guard.session_context(call.cwd)
        return adapter.context(text) if text else {}
    verdict = guard.may_finish(
        call.cwd,
        call.session,
        continued=call.continued,
        background_tasks=call.background_tasks,
    )
    if verdict.feedback:
        return adapter.keep_working(verdict.feedback)
    return adapter.notice(verdict.notice) if verdict.notice else {}
