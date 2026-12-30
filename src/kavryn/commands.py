"""Command-line commands other than hooks."""

from __future__ import annotations

import argparse
import contextlib
import difflib
import json
import shutil
import signal
import sys
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any

from kavryn import proc, trust
from kavryn._version import __version__
from kavryn.config import CONFIG_NAME, Action, Config, find_root, load
from kavryn.errors import KavrynError
from kavryn.runner import EXIT_CODES, Line, Outcome, recover, run_declared
from kavryn.store import Run, Store, local_user

TEMPLATE = """\
# Actions your coding agent may perform through Kavryn.
# Guide: https://github.com/shoaib2000857/Kavryn/blob/main/docs/CONFIG.md
# After editing this file, run `kavryn trust`.
version = 1

# [actions.migrate]
# summary = "Upgrade the development database"
# target  = "db:dev"
# match   = ["alembic upgrade"]          # raw commands to redirect here
# capture = ["python", "ops/db.py", "dump"]
# run     = ["alembic", "upgrade", "{revision}"]
# undo    = ["python", "ops/db.py", "restore"]
# timeout = "5m"
# params.revision = { pattern = "[a-z0-9_]+", default = "head" }
#
# [[actions.migrate.check]]
# name    = "schema matches models"
# command = ["alembic", "check"]
#
# [[actions.migrate.undo_check]]
# name    = "restored data matches the dump"
# command = ["python", "ops/db.py", "compare"]

# Checks to run when the agent says it is finished.
# [done]
# checks = [{ name = "tests", command = ["pytest", "-q"] }]
"""

HEADLINES = {
    "verified": "VERIFIED. It ran and the checks above passed.",
    "undone": "UNDONE. It did not work, and the undo was checked.",
    "needs_attention": "NEEDS ATTENTION. The real state is uncertain.",
    "blocked": "BLOCKED. The action did not run.",
    "waiting": "WAITING FOR APPROVAL. Nothing has run.",
}


def main(args: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    try:
        if args[:1] == ["run"]:
            return _run(args[1:])
        parsed = _parser().parse_args(args)
        result: int = parsed.handler(parsed)
        return result
    except KavrynError as exc:
        print(f"kavryn: {exc}", file=sys.stderr)
        return EXIT_CODES["blocked"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kavryn", description="Verified, undoable actions for coding agents."
    )
    parser.add_argument("--version", action="version", version=f"kavryn {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, handler: Any, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(handler=handler)
        return command

    init = add("init", _init, "add Kavryn to this project")
    init.add_argument("--harness", action="append", help="claude-code, codex, gemini or cursor")
    init.add_argument("--yes", action="store_true", help="apply without asking")
    init.add_argument(
        "--local", action="store_true", help="Claude Code: use your personal settings file"
    )
    add("uninstall", _uninstall, "remove Kavryn's hooks from this project")
    add("doctor", _doctor, "test that the setup works").add_argument("--json", action="store_true")
    trusting = add("trust", _trust, "approve the current kavryn.toml (people only)")
    trusting.add_argument("--print", action="store_true", help="only print the fingerprint")
    add("run", None, "perform an action: kavryn run <action> [--parameter value] [--json]")
    status = add("status", _status, "list recent runs")
    status.add_argument("--json", action="store_true")
    show = add("show", _show, "show one run")
    show.add_argument("id")
    show.add_argument("--json", action="store_true")
    show.add_argument("--output", action="store_true", help="include saved command output")
    add("approve", _approve, "approve one waiting run (people only)").add_argument("id")
    recovering = add("recover", _recover, "settle an interrupted or uncertain run")
    recovering.add_argument("id")
    recovering.add_argument("--json", action="store_true")
    how = recovering.add_mutually_exclusive_group(required=True)
    how.add_argument("--undo", action="store_true", help="run the undo and check it")
    how.add_argument(
        "--mark-resolved", action="store_true", help="confirm you fixed it by hand (people only)"
    )
    drill = add("drill", _drill, "perform an action, then prove its undo works (people only)")
    drill.add_argument("action")
    drill.add_argument("params", nargs=argparse.REMAINDER)
    receipt = add("receipt", _receipt, "check a receipt's signature")
    receipt.add_argument("verb", choices=["verify"])
    receipt.add_argument("file", type=Path)
    receipt.add_argument("--key", help="the key ID it must be signed by")
    receipt.add_argument("--json", action="store_true")
    add("mcp", _mcp, "serve this project's actions as MCP tools over stdio")
    add("hook", None, "called by coding agents, not by people")
    return parser


# Running


def _run(args: list[str]) -> int:
    as_json = "--json" in args
    args = [arg for arg in args if arg != "--json"]
    config = _config()
    if not args or args[0] in ("-h", "--help"):
        print("usage: kavryn run <action> [--parameter value] [--json]\n")
        for action in config.actions.values():
            print(f"  {action.name:<20} {action.summary}")
        return 0
    given = _parameters(args[1:])
    _handle_signals()
    reporter = None if as_json else _print_line
    outcome = run_declared(config, args[0], given, report=reporter)
    return _finish(outcome, as_json)


def _parameters(args: list[str]) -> dict[str, str]:
    given: dict[str, str] = {}
    index = 0
    while index < len(args):
        name, separator, value = args[index].partition("=")
        if not name.startswith("--") or len(name) < 3:
            raise KavrynError(f"expected --parameter value, got {args[index]!r}")
        if not separator:
            index += 1
            if index >= len(args):
                raise KavrynError(f"{name} needs a value")
            value = args[index]
        key = name[2:].replace("-", "_")
        if key in given:
            raise KavrynError(f"{name} was given twice")
        given[key] = value
        index += 1
    return given


def _handle_signals() -> None:
    """Turn Ctrl-C and termination into an orderly undo."""

    def stop(_number: int, _frame: object) -> None:
        proc.interrupted.set()

    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        if (number := getattr(signal, name, None)) is not None:
            signal.signal(number, stop)


def _print_line(line: Line) -> None:
    detail = line.detail if line.ok or line.kind != "check" else f"FAILED ({line.detail})"
    print(f"  {line.kind:<8}  {line.label:<44}  {detail}", flush=True)


def _finish(outcome: Outcome, as_json: bool) -> int:
    if as_json:
        print(json.dumps(outcome.to_dict()))
        return outcome.exit_code
    if outcome.lines:
        print()
    print(HEADLINES[outcome.result])
    if outcome.reason:
        print(f"Reason: {outcome.reason}")
    if outcome.output:
        print("Output:\n" + textwrap.indent(outcome.output, "  "))
    if outcome.result == "needs_attention" and outcome.id:
        print(
            f"Next: `kavryn show {outcome.id} --output`, then `kavryn recover {outcome.id} --undo`"
        )
    if outcome.id:
        print(f"Run: {outcome.id}")
    if outcome.next:
        print(f"Next: {outcome.next}")
    return outcome.exit_code


def _drill(args: argparse.Namespace) -> int:
    config = _config()
    action = config.actions.get(args.action)
    if action is None:
        raise KavrynError(f"no action called {args.action}")
    if not action.undoable:
        raise KavrynError(f"{action.name} has no undo to test")
    print(f"This really performs {action.name!r} on {action.target}, then undoes it.")
    if not _confirm("Continue?"):
        return EXIT_CODES["blocked"]
    _handle_signals()
    outcome = run_declared(
        config, action.name, _parameters(args.params), report=_print_line, drill=True
    )
    forced = any(line.label == "drill" for line in outcome.lines)
    if outcome.result == "undone" and forced:
        print(f"\nDRILL PASSED. {action.name} ran, and its undo was checked.")
        return 0
    if outcome.result == "undone":
        print("\nThe undo works, but the action itself failed its checks.")
    return _finish(outcome, False) or 1


def _recover(args: argparse.Namespace) -> int:
    root = _root()
    with Store(root) as store:
        if args.mark_resolved:
            run = store.get(args.id)
            if not run.unresolved:
                raise KavrynError(f"{run.id} is already settled")
            if store.is_active(run):
                raise KavrynError(f"{run.id} is still running")
            _describe(run)
            if not _confirm(f"Have you confirmed that {run.target} is in the state you want?"):
                return EXIT_CODES["blocked"]
            store.resolve(run.id, local_user())
            print(f"{run.id} is resolved. {run.target} can be used again.")
            return 0
        _handle_signals()
        outcome = recover(_config(), store, args.id, report=None if args.json else _print_line)
    return _finish(outcome, args.json)


# People only


def _confirm(question: str) -> bool:
    """Ask a person. Agents have no terminal, so this refuses for them."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise KavrynError("this needs a person at a terminal")
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        raise KavrynError("this needs a person at a terminal") from None


def _trust(args: argparse.Namespace) -> int:
    config = _config()
    if args.print:
        print(trust.fingerprint(config))
        return 0
    for action in config.actions.values():
        _describe_action(action)
    for check in config.done_checks:
        print(f"when finished: {' '.join(check.command or ()) or check.http}")
    files = trust.named_files(config)
    if files:
        print(f"\nAlso approves the current contents of: {', '.join(files)}")
        print("Files that those load are not covered.")
    if trust.is_trusted(config):
        print("\nThis version is already trusted.")
        return 0
    if not _confirm("\nLet agents run these commands as you?"):
        return EXIT_CODES["blocked"]
    from kavryn.receipts import load_key

    trust.trust(config)
    load_key(create=True)
    print("Trusted. Any change to these files needs your approval again.")
    return 0


def _describe_action(action: Action) -> None:
    print(f"\n{action.name}: {action.summary}  [{action.target}]")
    rows = [("capture", action.capture), ("run", action.run)]
    rows += [("check", c.command or (str(c.http),)) for c in action.checks]
    rows += [("undo", action.undo)]
    rows += [("undo check", c.command or (str(c.http),)) for c in action.undo_checks]
    for label, command in rows:
        if command:
            print(f"  {label:<11} {' '.join(command)}")
    if action.capture_files:
        print(f"  {'saves':<11} {', '.join(action.capture_files)} (restored if a check fails)")
    if not action.undoable:
        print(f"  {'undo':<11} none")
    print(f"  {'approval':<11} {'you approve each run' if action.needs_approval else 'not needed'}")


def _approve(args: argparse.Namespace) -> int:
    with Store(_root()) as store:
        run = store.get(args.id)
        if run.stage != "waiting":
            raise KavrynError(f"{run.id} is not waiting for approval")
        _describe(run)
        if run.source == "config":
            action = _config().actions.get(run.action)
            if action is not None:
                _describe_action(action)
        if not _confirm("\nApprove this one run?"):
            return EXIT_CODES["blocked"]
        store.approve(run.id, local_user())
    print("Approved for one run. The agent can now repeat its command.")
    return 0


# Reading


def _status(args: argparse.Namespace) -> int:
    root = _root()
    runs: list[Run] = []
    active: set[str] = set()
    if Store.exists(root):
        with Store(root) as store:
            recent = store.recent()
            shown = {run.id for run in recent}
            runs = [r for r in store.unresolved() if r.id not in shown] + recent
            active = {run.id for run in runs if store.is_active(run)}
    if args.json:
        rows = [{**_run_dict(run), "active": run.id in active} for run in runs]
        print(json.dumps({"schema": "kavryn.status/v1", "runs": rows}))
        return 0
    if not runs:
        print("No runs yet.")
    for run in runs:
        note = "  <- needs a decision" if run.unresolved and run.id not in active else ""
        when = datetime.fromtimestamp(run.created).strftime("%Y-%m-%d %H:%M")
        print(f"{run.id}  {when}  {_state(run, active):<16} {run.action} on {run.target}{note}")
    return 0


def _state(run: Run, active: set[str]) -> str:
    if run.resolved_by:
        return "fixed by hand"
    if run.result:
        return run.result.replace("_", " ")
    return run.stage if run.id in active or run.stage in ("waiting", "approved") else "interrupted"


def _run_dict(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "action": run.action,
        "target": run.target,
        "params": run.params,
        "stage": run.stage,
        "result": run.result,
        "reason": run.reason,
        "unresolved": run.unresolved,
        "resolved_by": run.resolved_by,
        "created": run.created,
        "receipt": run.detail.get("receipt"),
        "lines": run.detail.get("lines", []),
    }


def _describe(run: Run) -> None:
    values = " ".join(f"--{k} {v}" for k, v in run.params.items())
    print(f"{run.id}: {run.action} {values}".rstrip() + f"  [{run.target}]")
    print(f"State: {_state(run, set())}" + (f". {run.reason}" if run.reason else ""))


def _show(args: argparse.Namespace) -> int:
    root = _root()
    with Store(root) as store:
        run = store.get(args.id)
        active = store.is_active(run)
        folder = store.run_folder(run.id)
    if args.json:
        print(json.dumps({**_run_dict(run), "active": active}))
        return 0
    _describe(run)
    if active:
        print("It is still running.")
    for line in run.detail.get("lines", []):
        _print_line(Line(**line))
    if run.detail.get("receipt"):
        print(f"Receipt: {run.detail['receipt']}")
    if args.output:
        for log in sorted(folder.glob("*.log")):
            print(f"\n--- {log.name}\n{log.read_text(encoding='utf-8', errors='replace').rstrip()}")
    return 0


def _receipt(args: argparse.Namespace) -> int:
    from kavryn.receipts import verify

    try:
        envelope = json.loads(args.file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KavrynError(f"cannot read {args.file}: {exc}") from exc
    found = verify(envelope, expected_key=args.key)
    if args.json:
        print(json.dumps({"valid": found.valid, "reason": found.reason, "key_id": found.key_id}))
        return 0 if found.valid else 1
    if not found.valid:
        print(f"NOT VALID: {found.reason}")
        return 1
    content = found.content or {}
    print(f"Valid. {content.get('action')} on {content.get('target')}: {content.get('result')}")
    print(f"Signed by {found.key_id}" + (" (this computer's key)" if found.own_key else ""))
    if not found.own_key and args.key is None:
        print("This key is not yours. Pass --key to require one you know.")
    print("A signature shows the receipt was not altered, not that its signer was honest.")
    return 0


# Setup


def _init(args: argparse.Namespace) -> int:
    from kavryn.harness import setup

    root = find_root(Path.cwd()) or Path.cwd()
    if args.harness:
        unknown = sorted(set(args.harness) - setup.HARNESSES.keys())
        if unknown:
            raise KavrynError(f"unknown harness {unknown[0]}. Use {', '.join(setup.HARNESSES)}")
        chosen = [setup.HARNESSES[name] for name in dict.fromkeys(args.harness)]
    else:
        chosen = setup.detect(root)
    print(f"Project: {root}")
    print(f"Found: {', '.join(h.title for h in chosen) or 'no supported coding agents'}")
    changes: list[tuple[Path, str]] = []
    if not (root / CONFIG_NAME).exists():
        changes.append((root / CONFIG_NAME, TEMPLATE))
    for harness in chosen:
        path = setup.settings_path(root, harness, personal=args.local)
        updated = setup.render(setup.with_hooks(setup.read(path), harness))
        if not path.exists() or setup.read(path) != json.loads(updated):
            changes.append((path, updated))
    if not changes:
        print("Already set up. `kavryn doctor` tests it.")
        return 0
    _show_changes(root, changes)
    if not args.yes and not _confirm("Make these changes?"):
        return EXIT_CODES["blocked"]
    _apply(changes)
    print(
        "Done.\nNext: declare an action in kavryn.toml, run `kavryn trust`, then `kavryn doctor`."
    )
    if shutil.which("kavryn") is None:
        print("Warning: `kavryn` is not on PATH, so the hooks cannot start. See `kavryn doctor`.")
    for harness in chosen:
        if harness.after_install:
            print(harness.after_install + ".")
    return 0


def _uninstall(_args: argparse.Namespace) -> int:
    from kavryn.harness import setup

    root = _root()
    changes = []
    for harness in setup.HARNESSES.values():
        for path in {setup.settings_path(root, harness, personal=p) for p in (False, True)}:
            if path.is_file():
                current = setup.read(path)
                updated = setup.without_hooks(current)
                if updated != current:
                    changes.append((path, setup.render(updated)))
    if changes:
        _show_changes(root, changes)
        if not _confirm("Remove these hooks?"):
            return EXIT_CODES["blocked"]
        _apply(changes)
    trust.forget(root)
    print(
        f"Hooks and trust removed. {CONFIG_NAME} and .kavryn/ were kept; delete them if unwanted."
    )
    return 0


def _show_changes(root: Path, changes: list[tuple[Path, str]]) -> None:
    for path, content in changes:
        before = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
        name = path.relative_to(root).as_posix()
        for line in difflib.unified_diff(before, content.splitlines(), name, name, lineterm=""):
            print(f"  {line}")


def _apply(changes: list[tuple[Path, str]]) -> None:
    for path, content in changes:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def _doctor(args: argparse.Namespace) -> int:
    from kavryn.doctor import examine

    found = examine(Path.cwd())
    if args.json:
        print(json.dumps([{"status": f.status, "text": f.text} for f in found]))
    else:
        for finding in found:
            print(f"{finding.status.upper():<5} {finding.text}")
    return 1 if any(f.status == "fail" for f in found) else 0


def _mcp(_args: argparse.Namespace) -> int:
    from kavryn.mcp import serve

    return serve(Path.cwd())


def _root() -> Path:
    root = find_root(Path.cwd())
    if root is None and Store.exists(Path.cwd()):
        return Path.cwd()  # runs made by the Python SDK need no kavryn.toml
    if root is None:
        raise KavrynError(f"no {CONFIG_NAME} here or in a parent folder. Run `kavryn init`")
    return root


def _config() -> Config:
    root = find_root(Path.cwd())
    if root is None:
        raise KavrynError(f"no {CONFIG_NAME} here or in a parent folder. Run `kavryn init`")
    return load(root)
