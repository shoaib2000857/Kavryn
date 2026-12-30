"""The ``kavryn`` command."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["hook"]:
        # Hooks run before every shell command, so skip everything they don't need.
        raw = None
        if args[2:] == ["command"]:
            from kavryn.quick import certainly_allowed

            raw = sys.stdin.buffer.read()
            if certainly_allowed(raw):
                if args[1] == "cursor":
                    print('{"permission": "allow"}')
                return 0
        from kavryn.harness.hook import main as hook

        return hook(args[1:], raw)
    from kavryn.commands import main as commands

    return commands(args)
