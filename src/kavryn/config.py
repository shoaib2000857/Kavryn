"""Load and validate ``kavryn.toml``.

This module is imported by the pre-command hook on every shell command, so it
depends only on the standard library.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from kavryn.errors import ConfigError

CONFIG_NAME = "kavryn.toml"
MAX_CONFIG_BYTES = 1024 * 1024

_ACTION_NAME = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*")
_PARAM_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
_TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,120}")
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_DURATION = re.compile(r"(\d+)(ms|s|m|h)")
_UNIT_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
# The engine refuses these names so a raw command can never pass as a parameter.
_RESERVED_PARAMS = {"command", "cmd", "shell", "argv", "exec", "script", "raw_command"} | {
    "json",
    "help",
}
APPROVALS = ("auto", "always", "never")

Argv = tuple[str, ...]


@dataclass(frozen=True)
class Param:
    name: str
    pattern: str
    default: str | None = None
    allow_leading_dash: bool = False
    description: str = ""


@dataclass(frozen=True)
class Check:
    """One independent test of the real result: a command or an HTTP request."""

    name: str
    command: Argv | None = None
    http: str | None = None
    expect: int = 200
    contains: str | None = None
    within: float = 0.0
    timeout: float = 300.0


@dataclass(frozen=True)
class Action:
    name: str
    summary: str
    target: str
    run: Argv
    checks: tuple[Check, ...]
    match: tuple[tuple[str, ...], ...] = ()
    capture: Argv | None = None
    capture_files: tuple[str, ...] = ()
    undo: Argv | None = None
    undo_checks: tuple[Check, ...] = ()
    params: dict[str, Param] = field(default_factory=dict)
    timeout: float = 600.0
    undo_timeout: float = 600.0
    approval: str = "auto"
    network: bool = False
    record_output: bool = True

    @property
    def undoable(self) -> bool:
        return self.undo is not None or bool(self.capture_files)

    @property
    def needs_approval(self) -> bool:
        if self.approval == "auto":
            return not self.undoable
        return self.approval == "always"

    @property
    def longest(self) -> float:
        """The longest a full run can take, used to tell agents how long to wait."""
        checks = sum(max(c.within, 0) + c.timeout for c in self.checks if c.command)
        checks += sum(max(c.within, 0) + min(c.timeout, 30) for c in self.checks if c.http)
        undo = self.undo_timeout if self.undoable else 0
        return self.timeout + min(checks, 1800) + undo


@dataclass(frozen=True)
class Config:
    root: Path
    actions: dict[str, Action]
    done_checks: tuple[Check, ...]
    done_always: bool
    raw: bytes

    def commands(self) -> list[Argv]:
        """Every declared command, for fingerprinting the files they name."""
        found: list[Argv] = [c.command for c in self.done_checks if c.command]
        for action in self.actions.values():
            found += [a for a in (action.run, action.capture, action.undo) if a]
            found += [c.command for c in (*action.checks, *action.undo_checks) if c.command]
        return found


def find_root(start: Path) -> Path | None:
    """Return the nearest directory at or above ``start`` that has a config."""
    start = start.resolve()
    for folder in (start, *start.parents):
        if (folder / CONFIG_NAME).is_file():
            return folder
    return None


def load(root: Path) -> Config:
    path = root / CONFIG_NAME
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror}") from exc
    if len(raw) > MAX_CONFIG_BYTES:
        raise ConfigError(f"{path} is larger than 1 MiB")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{CONFIG_NAME} is not valid TOML: {exc}") from exc
    return parse(data, root=root, raw=raw)


def parse(data: dict[str, Any], *, root: Path, raw: bytes = b"") -> Config:
    top = _Table(data, "")
    if top.take("version", int, required=True) != 1:
        raise ConfigError("version must be 1")
    actions_raw = top.take("actions", dict, default={})
    done = _Table(top.take("done", dict, default={}), "done")
    top.finish()
    actions: dict[str, Action] = {}
    for name, body in actions_raw.items():
        if not _ACTION_NAME.fullmatch(name) or len(name) > 60:
            raise ConfigError(f"actions.{name}: use lowercase words joined by '-' or '_'")
        if not isinstance(body, dict):
            raise ConfigError(f"actions.{name} must be a table")
        actions[name] = _action(name, body)
    done_checks = _checks(done.take("checks", list, default=[]), "done.checks", {})
    done_always = done.take("always", bool, default=False)
    done.finish()
    return Config(
        root=root.resolve(),
        actions=actions,
        done_checks=done_checks,
        done_always=done_always,
        raw=raw,
    )


def config_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def parse_duration(value: object, where: str) -> float:
    if isinstance(value, str) and (m := _DURATION.fullmatch(value.strip())):
        seconds = int(m[1]) * _UNIT_SECONDS[m[2]]
        if 0 < seconds <= 24 * 3600:
            return seconds
    raise ConfigError(f'{where} must be a duration such as "30s", "5m" or "1h" (up to 24h)')


def resolve_params(action: Action, given: dict[str, str]) -> dict[str, str]:
    """Validate agent-supplied values against the owner's declared patterns."""
    unknown = sorted(set(given) - set(action.params))
    if unknown:
        known = ", ".join(sorted(action.params)) or "none"
        raise ConfigError(f"unknown parameter {', '.join(unknown)} (declared: {known})")
    resolved: dict[str, str] = {}
    for name, param in action.params.items():
        value = given.get(name, param.default)
        if value is None:
            raise ConfigError(f"parameter --{name} is required")
        if "\0" in value or len(value) > 4096:
            raise ConfigError(f"parameter --{name} is too long or contains a null byte")
        if value.startswith("-") and not param.allow_leading_dash:
            raise ConfigError(f"parameter --{name} may not start with '-'")
        if not re.fullmatch(param.pattern, value):
            raise ConfigError(f"parameter --{name} does not match its pattern {param.pattern}")
        resolved[name] = value
    return resolved


def fill(argv: Argv, params: dict[str, str]) -> Argv:
    """Substitute whole-argument placeholders. There is never a shell to escape."""
    return tuple(
        params[m[1]] if (m := _PLACEHOLDER.fullmatch(arg)) and m[1] in params else arg
        for arg in argv
    )


class _Table:
    """A dict reader that reports unknown keys, so typos never pass silently."""

    def __init__(self, data: dict[str, Any], where: str) -> None:
        self._data = dict(data)
        self._where = where

    def path(self, key: str) -> str:
        return f"{self._where}.{key}" if self._where else key

    def take(self, key: str, kind: type, *, required: bool = False, default: Any = None) -> Any:
        if key not in self._data:
            if required:
                raise ConfigError(f"{self.path(key)} is required")
            return default
        value = self._data.pop(key)
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise ConfigError(f"{self.path(key)} must be a {_KIND_NAMES[kind]}")
        return value

    def raw(self, key: str) -> Any:
        return self._data.pop(key, None)

    def duration(self, key: str, default: float) -> float:
        value = self.raw(key)
        return default if value is None else parse_duration(value, self.path(key))

    def finish(self) -> None:
        if self._data:
            raise ConfigError(f"unknown setting: {self.path(sorted(self._data)[0])}")


_KIND_NAMES = {str: "string", int: "number", bool: "true/false value", dict: "table", list: "list"}


def _argv(value: object, where: str, params: dict[str, Param]) -> Argv:
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(v, str) and v and "\0" not in v for v in value)
    ):
        raise ConfigError(f'{where} must be a list of words, such as ["alembic", "upgrade"]')
    for index, arg in enumerate(value):
        for name in _PLACEHOLDER.findall(arg):
            if name not in params:
                continue
            if index == 0:
                raise ConfigError(f"{where}: a parameter cannot choose the program to run")
            if arg != f"{{{name}}}":
                raise ConfigError(f"{where}: {{{name}}} must be a whole argument on its own")
    return tuple(value)


def _checks(items: list[Any], where: str, params: dict[str, Param]) -> tuple[Check, ...]:
    found: list[Check] = []
    for index, item in enumerate(items):
        at = f"{where}[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{at} must be a table")
        table = _Table(item, at)
        name = table.take("name", str, required=True)
        command, http = table.raw("command"), table.take("http", str)
        if (command is None) == (http is None):
            raise ConfigError(f"{at} needs exactly one of command or http")
        if http is not None and (
            urlsplit(http).scheme not in ("http", "https") or not urlsplit(http).hostname
        ):
            raise ConfigError(f"{at}.http must be an http:// or https:// address")
        expect, contains = table.take("expect", int), table.take("contains", str)
        if http is None and (expect is not None or contains is not None):
            raise ConfigError(f"{at}: expect and contains only apply to http checks")
        found.append(
            Check(
                name=name.strip()[:120],
                command=None if command is None else _argv(command, f"{at}.command", params),
                http=http,
                expect=200 if expect is None else expect,
                contains=contains,
                within=table.duration("within", 0.0),
                timeout=table.duration("timeout", 300.0 if http is None else 10.0),
            )
        )
        table.finish()
        if not found[-1].name:
            raise ConfigError(f"{at}.name must not be empty")
    if len({c.name for c in found}) != len(found):
        raise ConfigError(f"{where}: each check needs its own name")
    return tuple(found)


def _params(raw: dict[str, Any], where: str) -> dict[str, Param]:
    params: dict[str, Param] = {}
    for name, body in raw.items():
        at = f"{where}.{name}"
        if not _PARAM_NAME.fullmatch(name) or name in _RESERVED_PARAMS:
            raise ConfigError(f"{at}: this parameter name is not allowed")
        if not isinstance(body, dict):
            raise ConfigError(f"{at} must be a table with a pattern")
        table = _Table(body, at)
        pattern = table.take("pattern", str, required=True)
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"{at}.pattern is not a valid pattern: {exc}") from exc
        default = table.take("default", str)
        param = Param(
            name=name,
            pattern=pattern,
            default=default,
            allow_leading_dash=table.take("allow_leading_dash", bool, default=False),
            description=table.take("description", str, default=""),
        )
        table.finish()
        if default is not None and not compiled.fullmatch(default):
            raise ConfigError(f"{at}.default does not match its own pattern")
        params[name] = param
    return params


def _action(name: str, body: dict[str, Any]) -> Action:
    where = f"actions.{name}"
    table = _Table(body, where)
    params = _params(table.take("params", dict, default={}), f"{where}.params")
    target = table.take("target", str, required=True)
    if not _TARGET.fullmatch(target):
        raise ConfigError(f'{where}.target must be a short name such as "db:staging"')

    capture_raw, capture, files = table.raw("capture"), None, ()
    if isinstance(capture_raw, dict):
        capture_table = _Table(capture_raw, f"{where}.capture")
        listed = capture_table.take("files", list, required=True)
        capture_table.finish()
        if not listed or not all(isinstance(p, str) and p for p in listed):
            raise ConfigError(f"{where}.capture.files must be a list of paths")
        for pattern in listed:
            parts = pattern.replace("\\", "/").split("/")
            if Path(pattern).is_absolute() or ".." in parts or ":" in parts[0] or not parts[0]:
                raise ConfigError(f"{where}.capture.files must stay inside the project")
        files = tuple(p.replace("\\", "/") for p in listed)
    elif capture_raw is not None:
        capture = _argv(capture_raw, f"{where}.capture", params)

    undo_raw = table.raw("undo")
    undo = None if undo_raw is None else _argv(undo_raw, f"{where}.undo", params)
    checks = _checks(table.take("check", list, default=[]), f"{where}.check", params)
    undo_checks = _checks(table.take("undo_check", list, default=[]), f"{where}.undo_check", params)
    if not checks:
        raise ConfigError(
            f"{where} needs at least one [[{where}.check]]: an exit code does not prove the result"
        )
    if undo and files:
        raise ConfigError(f"{where}: file capture has its own undo; remove undo")
    if undo and not undo_checks:
        raise ConfigError(f"{where} has an undo but no [[{where}.undo_check]] to prove it worked")
    if undo_checks and not undo:
        raise ConfigError(f"{where} has an undo_check but no undo")
    if capture and not undo:
        raise ConfigError(f"{where} has a capture command but no undo that uses it")

    match: list[tuple[str, ...]] = []
    for item in table.take("match", list, default=[]):
        words = tuple(item.split()) if isinstance(item, str) else ()
        if not words:
            raise ConfigError(f'{where}.match must list commands such as "alembic upgrade"')
        match.append(words)
    approval = table.take("approval", str, default="auto")
    if approval not in APPROVALS:
        raise ConfigError(f"{where}.approval must be one of {', '.join(APPROVALS)}")
    network = table.take("network", bool, default=False)
    action = Action(
        name=name,
        summary=table.take("summary", str, default=name).strip()[:200] or name,
        target=target,
        run=_argv(table.raw("run"), f"{where}.run", params),
        checks=checks,
        match=tuple(match),
        capture=capture,
        capture_files=files,
        undo=undo,
        undo_checks=undo_checks,
        params=params,
        timeout=table.duration("timeout", 600.0),
        undo_timeout=table.duration("undo_timeout", 600.0),
        approval=approval,
        network=network or any(_is_remote(c) for c in (*checks, *undo_checks)),
        record_output=table.take("record_output", bool, default=True),
    )
    table.finish()
    return action


def _is_remote(check: Check) -> bool:
    return check.http is not None
