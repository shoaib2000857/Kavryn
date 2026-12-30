"""Verified, undoable actions for Python agents.

    @kavryn.action(target="crm:contacts", capture=read, check=is_updated,
                   undo=restore, undo_check=is_restored)
    def update_contact(contact_id: str, email: str) -> Contact: ...

Calling the function saves the state, runs it, checks the real result, and undoes
it if the check fails. It returns only when the result was verified.
"""

from __future__ import annotations

import functools
import hashlib
import inspect
import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, ParamSpec, TypeVar

from kavryn.checks import CheckResult
from kavryn.config import find_root, parse_duration
from kavryn.errors import ConfigError, KavrynError
from kavryn.runner import Outcome, execute
from kavryn.steps import StepContext, StepResult
from kavryn.store import Store

__all__ = ["ActionContext", "Blocked", "NeedsAttention", "NotVerified", "Undone", "action"]

P = ParamSpec("P")
R = TypeVar("R")


@dataclass
class ActionContext:
    """What a capture, check or undo function can see."""

    args: dict[str, Any]
    before: Any = None
    result: Any = None


Hook = Callable[[ActionContext], Any]
Checks = Hook | dict[str, Hook]


class NotVerified(KavrynError):  # noqa: N818
    """The action was not verified. ``outcome`` holds the full record."""

    def __init__(self, outcome: Outcome) -> None:
        where = f" (run {outcome.id})" if outcome.id else ""
        super().__init__(f"{outcome.action}: {outcome.result}: {outcome.reason}{where}")
        self.outcome = outcome


class Undone(NotVerified):
    """It failed, and the undo was checked."""


class NeedsAttention(NotVerified):
    """The real state is uncertain."""


class Blocked(NotVerified):
    """Nothing was run, including while a person's approval is awaited."""


_ERRORS = {"undone": Undone, "needs_attention": NeedsAttention}


def action(
    *,
    target: str,
    check: Checks,
    capture: Hook | None = None,
    undo: Hook | None = None,
    undo_check: Checks | None = None,
    name: str | None = None,
    timeout: str | None = None,
    approval: Literal["auto", "always", "never"] = "auto",
    network: bool = False,
    root: Path | str | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Make a function verified and undoable. See the module documentation.

    With ``timeout`` the function runs in another thread. Python cannot stop it
    safely, so an overrun is reported as ``NeedsAttention`` and never undone while
    it may still be working. Use a command in ``kavryn.toml`` for a hard limit.
    """
    if (undo is None) != (undo_check is None):
        raise ConfigError("undo and undo_check must be given together")
    if capture is not None and undo is None:
        raise ConfigError("capture is only useful with undo")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,120}", target):
        raise ConfigError('target must be a short name such as "crm:contacts"')
    if approval not in ("auto", "always", "never"):
        raise ConfigError("approval must be auto, always or never")
    limit = None if timeout is None else parse_duration(timeout, "timeout")
    checks, undo_checks = _named(check, "result"), _named(undo_check, "undo")

    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        for part in (function, capture, undo, *checks.values(), *undo_checks.values()):
            if part is not None and inspect.iscoroutinefunction(part):
                raise ConfigError(
                    f"{part.__name__} is async. Wrap a normal function and call it with "
                    "asyncio.to_thread"
                )
        label = re.sub(r"[^a-z0-9]+", "-", (name or function.__name__).lower()).strip("-")
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,59}", label):
            raise ConfigError(f"{label!r} is not a usable action name; pass name=")
        signature = inspect.signature(function)
        identity = f"sdk:{function.__module__}.{function.__qualname__}:{target}"
        needs_approval = approval == "always" or (approval == "auto" and undo is None)

        @functools.wraps(function)
        def perform(*args: P.args, **kwargs: P.kwargs) -> R:
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            steps = _CallableSteps(
                run=lambda: function(*args, **kwargs),
                capture=capture,
                checks=checks,
                undo=undo,
                undo_checks=undo_checks,
                limit=limit,
                network=network,
                context=ActionContext(args=dict(bound.arguments)),
            )
            folder = Path(root) if root else find_root(Path.cwd()) or Path.cwd()
            with Store(folder.resolve()) as store:
                outcome = execute(
                    store,
                    root=folder.resolve(),
                    name=label,
                    target=target,
                    steps=steps,
                    # Arguments may be private, so records hold only their hash.
                    params={"args_sha256": _digest(bound.arguments)},
                    source="python",
                    fingerprint=hashlib.sha256(identity.encode()).hexdigest(),
                    needs_approval=needs_approval,
                )
            if outcome.result == "verified":
                return steps.context.result  # type: ignore[no-any-return]
            raise _ERRORS.get(outcome.result, Blocked)(outcome) from steps.error

        return perform

    return decorate


def _named(checks: Checks | None, default: str) -> dict[str, Hook]:
    if checks is None:
        return {}
    if isinstance(checks, dict):
        if not checks:
            raise ConfigError("at least one check is required")
        return checks
    return {getattr(checks, "__name__", default).strip("<>").replace("_", " "): checks}


def _digest(arguments: dict[str, Any]) -> str:
    text = json.dumps(arguments, sort_keys=True, default=repr)
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class _CallableSteps:
    run_: Callable[[], Any] = field(init=False)
    record_output = False

    def __init__(
        self,
        *,
        run: Callable[[], Any],
        capture: Hook | None,
        checks: dict[str, Hook],
        undo: Hook | None,
        undo_checks: dict[str, Hook],
        limit: float | None,
        network: bool,
        context: ActionContext,
    ) -> None:
        self.run_ = run
        self._capture = capture
        self._checks = checks
        self._undo = undo
        self._undo_checks = undo_checks
        self._limit = limit
        self._worker: threading.Thread | None = None
        self.undoable = undo is not None
        self.network = network
        self.timeout = limit or 24 * 3600.0
        self.context = context
        self.error: BaseException | None = None

    def preflight(self, ctx: StepContext) -> str | None:
        del ctx
        return None

    def capture(self, ctx: StepContext) -> StepResult | None:
        del ctx
        if self._capture is None:
            return None

        def save() -> None:
            assert self._capture is not None
            self.context.before = self._capture(self.context)

        return self._step("current state", save)

    def run(self, ctx: StepContext) -> StepResult:
        del ctx

        def call() -> None:
            self.context.result = self.run_()

        if self._limit is None:
            return self._step("function", call)
        done: list[StepResult] = []
        self._worker = threading.Thread(
            target=lambda: done.append(self._step("function", call)), daemon=True
        )
        self._worker.start()
        self._worker.join(self._limit)
        if done:
            return done[0]
        return StepResult(
            "timeout", "function", f"still running after its {self._limit:.0f}s limit", self._limit
        )

    def check(self, ctx: StepContext) -> list[CheckResult]:
        del ctx
        return [self._check(name, function) for name, function in self._checks.items()]

    def undo(self, ctx: StepContext) -> StepResult:
        del ctx
        if self._worker is not None and self._worker.is_alive():
            return StepResult("failed", "undo", "not attempted while the function may be running")
        return self._step("undo", lambda: self._undo and self._undo(self.context))

    def check_undo(self, ctx: StepContext) -> list[CheckResult]:
        del ctx
        return [self._check(name, function) for name, function in self._undo_checks.items()]

    def _step(self, label: str, function: Callable[[], Any]) -> StepResult:
        started = time.monotonic()
        try:
            function()
        except Exception as exc:
            self.error = self.error or exc
            # Only the type: messages can contain private values.
            detail = f"raised {type(exc).__name__}"
            return StepResult("failed", label, detail, time.monotonic() - started)
        return StepResult("ok", label, "done", time.monotonic() - started)

    def _check(self, name: str, function: Hook) -> CheckResult:
        started = time.monotonic()
        try:
            answer = function(self.context)
        except Exception as exc:
            seconds = time.monotonic() - started
            return CheckResult(name, "could_not_run", f"raised {type(exc).__name__}", seconds)
        seconds = time.monotonic() - started
        # Requiring exactly True catches a check that forgot to return anything.
        if answer is True:
            return CheckResult(name, "passed", "returned True", seconds)
        return CheckResult(name, "failed", f"returned {type(answer).__name__}, not True", seconds)
