"""Answer the two questions every harness asks, independent of its format.

1. May this shell command run?
2. May this session finish?
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kavryn import matcher, trust
from kavryn.config import CONFIG_NAME, Action, Config, find_root, load
from kavryn.errors import ConfigError

MAX_BLOCKS = 2
_TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__|specs?)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.(test|spec)\.[^/]+$"
)


# In a pilot, agents read a project's code before running a raw command in every
# run, and almost never before a declared action. Kavryn must not replace that care.
LOOK_FIRST = (
    "Kavryn checks only what the listed checks name, and it cannot tell whether the action is "
    "right for the current data. So before you run it, look as carefully as you would before the "
    "raw command: read the script, settings and data that it uses. Fix or report what looks wrong."
)

# Question 1


def check_command(command: str, cwd: Path, *, powershell: bool = False) -> str | None:
    """Return why ``command`` is blocked, or None to let it pass untouched."""
    root = find_root(cwd)
    trusted = trust.trusted_guards(root or cwd)
    if root is None:
        found = matcher.find(command, trusted, powershell=powershell) if trusted else None
        if found is None or found.kind != "action":
            return None
        return (
            f"Blocked by Kavryn. This command is the owner's declared action {found.action!r}, but "
            f"{CONFIG_NAME} is missing. Restore the file, or ask the project owner"
        )
    try:
        config = load(root)
    except ConfigError as exc:
        # Without a readable config Kavryn cannot tell what is risky.
        if re.fullmatch(r"\s*kavryn(\s+[\w./:-]+)*\s*", command) and not matcher.find(command, {}):
            return None
        return f"Blocked by Kavryn. {exc}. Shell commands stay blocked until {CONFIG_NAME} is fixed"
    guards = {name: action.match for name, action in config.actions.items() if action.match}
    # Keep guarding what the owner approved even if the agent edits the file.
    for name, patterns in trusted.items():
        guards.setdefault(name, patterns)
        guards[name] = tuple(dict.fromkeys((*guards[name], *patterns)))
    found = matcher.find(command, guards, powershell=powershell)
    if found is None:
        return None
    if found.kind == "override":
        return "Blocked by Kavryn. Only the project owner may set KAVRYN_TRUST or KAVRYN_HOME"
    if found.kind == "human_only":
        shown = " ".join(found.words)
        return (
            f"Blocked by Kavryn. `{shown}` is for the project owner. Ask them to run it in their "
            "own terminal; do not run it for them"
        )
    if found.kind == "unparseable":
        return (
            f"Blocked by Kavryn. This command could not be read reliably and mentions the program "
            f"used by the declared action {found.action!r}. Split it into simpler commands, or use "
            f"`kavryn run {found.action}` if that is what you want to do"
        )
    action = config.actions.get(found.action or "")
    if action is None:
        return (
            f"Blocked by Kavryn. This is the owner's action {found.action!r}, which was removed "
            f"from {CONFIG_NAME} without their approval. Restore it, or ask the project owner"
        )
    return (
        f"Use the project's approved route for this: `{usage(action, found.words)}`\n"
        f"The project owner declared this command as the action {action.name!r}, so that Kavryn "
        "saves the current state, runs it, checks the real result and undoes it if a check fails. "
        "Using that route is what the owner wants. It is not a workaround, and you do not need to "
        f"ask for permission first.\n{LOOK_FIRST}\n"
        f"Checks: {_names(action)}. Allow up to {_minutes(action.longest)} for it to finish."
    )


def _names(action: Action) -> str:
    return ", ".join(check.name for check in action.checks)


def usage(action: Action, words: tuple[str, ...] = ()) -> str:
    """The command an agent should run, reusing the values it already chose."""
    values = _align(action, words)
    parts = ["kavryn", "run", action.name]
    for name, param in action.params.items():
        value = values.get(name)
        if value is not None and re.fullmatch(r"[\w./:@=+-]+", value):
            parts += [f"--{name}", value]
        elif param.default is None:
            parts += [f"--{name}", f"<{name}>"]
    return " ".join(parts)


def _align(action: Action, words: tuple[str, ...]) -> dict[str, str]:
    """Read parameter values from a command shaped exactly like ``run``."""
    template = action.run
    offset = len(words) - len(template)
    if not words or offset != 0:
        return {}
    found = {}
    for wanted, word in zip(template[1:], words[1:], strict=True):
        name = wanted[1:-1] if wanted.startswith("{") and wanted.endswith("}") else None
        if name in action.params:
            if not re.fullmatch(action.params[name].pattern, word):
                return {}
            found[name] = word
        elif wanted != word:
            return {}
    return found


def session_context(cwd: Path) -> str | None:
    """Tell the agent about declared actions before it needs one."""
    root = find_root(cwd)
    if root is None:
        return None
    try:
        config = load(root)
    except ConfigError as exc:
        return f"This project uses Kavryn, but {exc}. Shell commands are blocked until it is fixed."
    if not config.actions and not config.done_checks:
        return None
    lines = [
        "This project uses Kavryn. The project owner declared the actions below and wants them "
        "performed with `kavryn run`, which saves the current state, runs the command, checks the "
        "real result and undoes it if a check fails. Use these instead of the raw commands. Report "
        "the result Kavryn prints: only VERIFIED means it worked. UNDONE means that the old state "
        "is back, so you can fix the cause and run the action again.",
        LOOK_FIRST,
    ]
    for action in list(config.actions.values())[:40]:
        note = f"allow up to {_minutes(action.longest)}"
        if action.needs_approval:
            note += "; a person must approve each run"
        if action.network:
            note += "; needs network access"
        lines.append(f"- `{usage(action)}`: {action.summary} ({action.target}; {note})")
        lines.append(f"    runs: {' '.join(action.run)[:200]}; checks: {_names(action)}")
        for param in action.params.values():
            hint = param.description or f"must match {param.pattern}"
            default = f", default {param.default}" if param.default is not None else ""
            lines.append(f"    --{param.name}: {hint}{default}")
    if config.done_checks:
        names = ", ".join(check.name for check in config.done_checks)
        lines.append(f"When you finish, Kavryn runs these checks: {names}.")
    if not trust.is_trusted(config):
        lines.append(
            f"{CONFIG_NAME} is not approved yet, so these actions stay blocked until the project "
            "owner runs `kavryn trust` in their own terminal."
        )
    return "\n".join(lines)


def _minutes(seconds: float) -> str:
    minutes = max(1, round(seconds / 60 + 0.49))
    return f"{minutes} minute{'s' if minutes > 1 else ''}"


# Question 2


@dataclass(frozen=True)
class Verdict:
    """``feedback`` sends the agent back to work; ``notice`` is for the user."""

    feedback: str | None = None
    notice: str | None = None


def last_started(root: Path, harness: str) -> float | None:
    """When a real session of ``harness`` last ran its start hook here."""
    times = [e["seen"] for e in _read_state(root).values() if e.get("harness") == harness]
    return max(times, default=None)


def begin_session(cwd: Path, session: str, harness: str = "") -> None:
    """Remember the starting files, so a session that changes nothing costs nothing."""
    root = find_root(cwd)
    if root is None:
        return
    state = _read_state(root)
    entry = state.setdefault(session, {"start": _tree(root), "blocks": 0})
    entry.setdefault("began", time.time())
    entry.update(harness=harness, seen=time.time())
    _write_state(root, state)


def may_finish(
    cwd: Path, session: str, *, continued: bool, background_tasks: bool = False
) -> Verdict:
    root = find_root(cwd)
    if root is None:
        return Verdict()
    try:
        config = load(root)
    except ConfigError as exc:
        return Verdict(notice=f"Kavryn: Not verified. {exc}")
    unresolved = _unresolved(config)
    state = _read_state(root)
    entry = state.setdefault(session, {"blocks": 0})
    undone = _undone(config, entry.get("began"))
    if not config.done_checks and not unresolved and not undone:
        return Verdict()
    if background_tasks:
        return Verdict(notice="Kavryn: checks skipped while background tasks are still running")

    if not continued:
        entry["blocks"] = 0
    # The agent hears about an undone action once. Stopping there can be right.
    fresh = [text for run, text in undone.items() if run not in entry.get("told", [])]
    problems = unresolved + fresh
    tree = _tree(root)
    unchanged = tree is not None and tree in (entry.get("start"), entry.get("passed"))
    if config.done_checks and (config.done_always or not unchanged):
        if not trust.is_trusted(config):
            _write_state(root, state)
            return Verdict(
                notice=f"Kavryn: Not verified. {CONFIG_NAME} is new or changed, so its checks were "
                "not run. Review it, then run `kavryn trust`"
            )
        failed = _run_done_checks(config)
        problems += failed
        if not failed:
            entry["passed"] = _tree(root)
    if not problems:
        _write_state(root, state)
        if undone:
            return Verdict(notice="Kavryn: Not verified.\n" + _bullets(undone.values()))
        if (unchanged and not config.done_always) or not config.done_checks:
            return Verdict()
        names = ", ".join(check.name for check in config.done_checks)
        edited = _edited_tests(root, entry.get("start"))
        note = f". Test files changed in this session: {', '.join(edited[:5])}" if edited else ""
        return Verdict(notice=f"Kavryn: Verified ({names}){note}")
    summary = _bullets(problems)
    if entry["blocks"] >= MAX_BLOCKS:
        _write_state(root, state)
        return Verdict(notice=f"Kavryn: Not verified.\n{summary}")
    entry["blocks"] += 1
    entry["told"] = [*undone]
    _write_state(root, state)
    return Verdict(
        feedback="Kavryn checked the work and it is not finished:\n"
        f"{summary}\nFix the cause. Do not weaken the checks. If you cannot fix it, tell the user "
        "exactly what is still failing."
    )


def _bullets(problems: Iterable[str]) -> str:
    return "\n".join(f"- {problem}" for problem in problems)


def _undone(config: Config, began: float | None) -> dict[str, str]:
    """Actions that were undone in this session and have not worked since, by run."""
    from kavryn.store import Store

    if began is None or not Store.exists(config.root):
        return {}
    found = {}
    with Store(config.root) as store:
        for name in config.actions:
            for run in store.undone_since(name, began)[:1]:
                found[run.id] = (
                    f"the action {name} was undone and has not worked since: {run.reason}. If you "
                    f"can fix the cause, do so and run it again with `kavryn run {name}`"
                )
    return found


def _unresolved(config: Config) -> list[str]:
    from kavryn.store import Store

    if not Store.exists(config.root):
        return []
    found = []
    with Store(config.root) as store:
        for run in store.unresolved():
            if store.is_active(run):
                found.append(f"run {run.id} ({run.action}) is still working; wait for it to finish")
            elif run.source == "config":
                found.append(
                    f"{run.target} is in an uncertain state after run {run.id}: "
                    f"{run.reason or 'it was interrupted'}. Try `kavryn recover {run.id} --undo`"
                )
            else:
                found.append(f"{run.target} is in an uncertain state after run {run.id}")
    return found


def _run_done_checks(config: Config) -> list[str]:
    from kavryn.checks import run_check

    failed = []
    for check in config.done_checks:
        result = run_check(check, root=config.root, params={}, env={})
        if not result.passed:
            tail = result.output.decode("utf-8", "replace").strip()[-1500:]
            word = "failed" if result.status == "failed" else "could not run"
            what = " ".join(check.command) if check.command else check.http
            text = f"{check.name} {word} ({result.detail}). It ran: {what}"
            failed.append(text + (f"\n{tail}" if tail else ""))
    return failed


# Working tree fingerprints


def _tree(root: Path) -> str | None:
    """Fingerprint uncommitted and committed state, or None without git."""
    head = _git(root, "rev-parse", "HEAD") or b"none"
    files = _changed_files(root)
    if files is None:
        return None
    digest = hashlib.sha256(head)
    for name in files:
        digest.update(name.encode("utf-8", "surrogateescape") + b"\0")
        try:
            stat = (root / name).stat()
            digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
        except OSError:
            digest.update(b"missing")
    return f"{head.decode().strip()}:{digest.hexdigest()}"


def _changed_files(root: Path) -> list[str] | None:
    # --relative and "." keep names correct when the project is inside a larger repository.
    changed = _git(root, "diff", "--name-only", "-z", "--relative", "HEAD", "--", ".")
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", ".")
    if untracked is None:
        return None
    names = (changed or b"").split(b"\0") + untracked.split(b"\0")
    return sorted({name.decode("utf-8", "surrogateescape") for name in names if name})


def _edited_tests(root: Path, start: str | None) -> list[str]:
    names = set(_changed_files(root) or [])
    commit = (start or "").split(":")[0]
    if re.fullmatch(r"[0-9a-f]{40,64}", commit):
        since = _git(root, "diff", "--name-only", "-z", "--relative", commit, "--", ".") or b""
        names |= {n.decode("utf-8", "surrogateescape") for n in since.split(b"\0") if n}
    return sorted(name for name in names if _TEST_FILE.search(name))


def _git(root: Path, *args: str) -> bytes | None:
    import subprocess

    try:
        result = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _state_path(root: Path) -> Path:
    return root / ".kavryn" / "sessions.json"


def _read_state(root: Path) -> dict[str, Any]:
    try:
        data = json.loads(_state_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(root: Path, state: dict[str, Any]) -> None:
    folder = _state_path(root).parent
    try:
        folder.mkdir(exist_ok=True)
        if not (folder / ".gitignore").exists():
            (folder / ".gitignore").write_text("*\n", encoding="utf-8")
        recent = dict(list(state.items())[-50:])
        trust.write_private(_state_path(root), json.dumps(recent).encode())
    except OSError:
        return
