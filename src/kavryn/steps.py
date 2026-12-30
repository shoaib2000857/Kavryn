"""How one action captures, runs, checks and undoes itself."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from kavryn import proc, snapshot
from kavryn.checks import CheckResult, run_check
from kavryn.config import Action, Check, fill
from kavryn.errors import KavrynError


@dataclass(frozen=True)
class StepResult:
    """The outcome of a capture, run or undo step."""

    status: Literal["ok", "failed", "timeout"]
    label: str
    detail: str
    seconds: float = 0.0
    output_sha256: str | None = None
    output: bytes = b""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass(frozen=True)
class StepContext:
    root: Path
    folder: Path
    env: dict[str, str] = field(default_factory=dict)
    on_start: Callable[[int], None] | None = None


class Steps(Protocol):
    """What the runner needs from an action, however it was declared."""

    undoable: bool
    network: bool
    record_output: bool
    timeout: float

    def preflight(self, ctx: StepContext) -> str | None: ...
    def capture(self, ctx: StepContext) -> StepResult | None: ...
    def run(self, ctx: StepContext) -> StepResult: ...
    def check(self, ctx: StepContext) -> list[CheckResult]: ...
    def undo(self, ctx: StepContext) -> StepResult: ...
    def check_undo(self, ctx: StepContext) -> list[CheckResult]: ...


class CommandSteps:
    """Steps for an action declared in ``kavryn.toml``."""

    def __init__(self, action: Action, params: dict[str, str]) -> None:
        self._action = action
        self._params = params
        self.undoable = action.undoable
        self.network = action.network
        self.record_output = action.record_output
        self.timeout = max(action.timeout, action.undo_timeout)

    def preflight(self, ctx: StepContext) -> str | None:
        """Find missing programs before touching anything."""
        action = self._action
        commands = [action.capture, action.run, action.undo]
        commands += [c.command for c in (*action.checks, *action.undo_checks)]
        for command in commands:
            if command and proc.resolve_program(command[0], ctx.root) is None:
                return f"{command[0]} was not found, so the action could not be completed safely"
        return None

    def capture(self, ctx: StepContext) -> StepResult | None:
        if self._action.capture_files:
            manifest = snapshot.save(ctx.root, self._action.capture_files, ctx.folder)
            return StepResult("ok", "project files", f"{len(manifest)} files saved")
        if self._action.capture is None:
            return None
        return self._command(self._action.capture, ctx, self._action.timeout)

    def run(self, ctx: StepContext) -> StepResult:
        result = self._command(self._action.run, ctx, self._action.timeout)
        if self._action.capture_files:
            after = snapshot.scan(ctx.root, self._action.capture_files)
            snapshot.write_manifest(ctx.folder / "after.json", after)
        return result

    def check(self, ctx: StepContext) -> list[CheckResult]:
        return self._checks(self._action.checks, ctx, interruptible=True)

    def undo(self, ctx: StepContext) -> StepResult:
        files = self._action.capture_files
        if files:
            changed = snapshot.conflicts(ctx.root, files, ctx.folder)
            if changed:
                shown = ", ".join(changed[:3])
                return StepResult(
                    "failed", "restore files", f"changed by something else since: {shown}"
                )
            snapshot.restore(ctx.root, files, ctx.folder)
            return StepResult("ok", "restore files", "done")
        if self._action.undo is None:
            raise KavrynError("this action has no undo")
        return self._command(self._action.undo, ctx, self._action.undo_timeout, interruptible=False)

    def check_undo(self, ctx: StepContext) -> list[CheckResult]:
        files = self._action.capture_files
        if files:
            different = snapshot.differences(ctx.root, files, ctx.folder)
            if different:
                shown = ", ".join(different[:3])
                return [CheckResult("files match the saved copy", "failed", f"differs: {shown}")]
            return [CheckResult("files match the saved copy", "passed", "all hashes match")]
        # Once an undo has started, a second Ctrl-C must not leave it unproven.
        return self._checks(self._action.undo_checks, ctx, interruptible=False)

    def _checks(
        self, checks: tuple[Check, ...], ctx: StepContext, *, interruptible: bool
    ) -> list[CheckResult]:
        return [
            run_check(
                check,
                root=ctx.root,
                params=self._params,
                env=ctx.env,
                interruptible=interruptible,
            )
            for check in checks
        ]

    def _command(
        self,
        template: tuple[str, ...],
        ctx: StepContext,
        timeout: float,
        *,
        interruptible: bool = True,
    ) -> StepResult:
        argv = fill(template, self._params)
        result = proc.run(
            argv,
            cwd=ctx.root,
            timeout=timeout,
            env=ctx.env,
            untrusted=frozenset(self._params.values()),
            on_start=ctx.on_start,
            interruptible=interruptible,
        )
        return StepResult(
            "ok" if result.ok else "timeout" if result.status == "timeout" else "failed",
            " ".join(argv)[:200],
            result.describe(),
            result.seconds,
            result.output_sha256,
            result.output,
        )
