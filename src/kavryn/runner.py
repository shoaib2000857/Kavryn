"""Perform one action: save, run, check, and undo when a check fails."""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from kavryn import receipts, trust
from kavryn._version import __version__
from kavryn.checks import CheckResult
from kavryn.config import CONFIG_NAME, Config, resolve_params
from kavryn.engine.broker.adapter import (
    AdapterDescriptor,
    AdapterLimits,
    AdapterPermissions,
    AdapterResult,
)
from kavryn.engine.broker.broker import ActionBroker
from kavryn.engine.broker.registry import AdapterRegistry
from kavryn.engine.core.actions import (
    ActionDefinition,
    ActionParameter,
    ActionResources,
    ActionSideEffect,
    ActionValueType,
    VerificationContract,
)
from kavryn.engine.core.coordinator import (
    ActionTransactionCoordinator,
    VerificationCheck,
    VerificationOutcome,
)
from kavryn.engine.core.receipt import ExecutionReceipt
from kavryn.engine.core.transaction import ActionTransaction, TransactionState
from kavryn.engine.domain.action import ActionRequest
from kavryn.engine.domain.base import ActorRole, Digest
from kavryn.engine.domain.case import Case
from kavryn.engine.domain.policy import RiskTier
from kavryn.engine.domain.scope import (
    ActionsPolicy,
    Authorization,
    Budgets,
    FilesystemPolicy,
    NetworkPolicy,
    ScopePolicy,
    ServiceTarget,
    Targets,
    ToolsPolicy,
    scope_policy_digest,
)
from kavryn.engine.evidence.sqlite_store import SQLiteEvidenceStore
from kavryn.engine.policy.approval import Approval, ApprovalDecision
from kavryn.errors import BlockedError, ConfigError, KavrynError
from kavryn.steps import CommandSteps, StepContext, StepResult, Steps
from kavryn.store import APPROVAL_SECONDS, RISKY_STAGES, Run, Store

RESULT_SCHEMA = "kavryn.result/v1"
EXIT_CODES = {
    "verified": 0,
    "undone": 10,
    "needs_attention": 11,
    "blocked": 12,
    "waiting": 13,
}
MAX_ATTEMPTS = 3
_OUTPUT_LIMIT = 1500
_ADAPTER = "kavryn.runner"
_VERIFIER = "verifier:kavryn"
_POLICY = "kavryn-toml-v1"
_AGENT = "agent:local"

UNTRUSTED = (
    "kavryn.toml is new or has changed since the project owner approved it. "
    "The owner needs to review it and run `kavryn trust` in a terminal"
)


@dataclass(frozen=True)
class Line:
    """One line of the visible record, such as "check  app is healthy  FAILED"."""

    kind: str
    label: str
    ok: bool
    detail: str
    seconds: float = 0.0
    output_sha256: str | None = None


@dataclass
class Outcome:
    result: str
    action: str
    target: str
    reason: str
    id: str | None = None
    lines: list[Line] = field(default_factory=list)
    receipt: str | None = None
    # What the failed steps printed, and what to do now. Neither goes in a receipt.
    output: str = ""
    next: str = ""

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.result]

    def to_dict(self) -> dict[str, Any]:
        return {"schema": RESULT_SCHEMA, **asdict(self), "exit_code": self.exit_code}


Reporter = Callable[[Line], None]


def run_declared(
    config: Config,
    name: str,
    given: dict[str, str],
    *,
    report: Reporter | None = None,
    drill: bool = False,
) -> Outcome:
    """Run an action declared in a trusted ``kavryn.toml``."""
    action = config.actions.get(name)
    if action is None:
        known = ", ".join(sorted(config.actions)) or "none"
        return Outcome("blocked", name, "", f"no action called {name} (declared: {known})")
    # Nothing from an unapproved config may cause a write, not even a log entry.
    if not trust.is_trusted(config):
        return Outcome("blocked", name, action.target, UNTRUSTED)
    with Store(config.root) as store:
        try:
            params = resolve_params(action, given)
        except ConfigError as exc:
            return _blocked(store, config.root, name, action.target, "config", str(exc))
        outcome = execute(
            store,
            root=config.root,
            name=name,
            target=action.target,
            steps=CommandSteps(action, params),
            params=params,
            source="config",
            fingerprint=trust.fingerprint(config),
            needs_approval=action.needs_approval and not drill,
            report=report,
            drill=drill,
        )
        if outcome.result == "undone" and not drill:
            outcome.next = _next_step(config, len(store.undone_since(name, time.time() - 3600)))
        if outcome.result == "verified":
            names = ", ".join(check.name for check in action.checks)
            outcome.next = (
                f"Kavryn checked this and nothing else: {names}. If the request needs more than "
                "that to be true, check it yourself before you report success."
            )
        return outcome


def _next_step(config: Config, attempts: int) -> str:
    """An undone change is a safe place to try again, but not forever."""
    if attempts >= MAX_ATTEMPTS:
        return (
            f"this was undone {attempts} times in the last hour. Stop here. Tell the user what "
            "keeps failing, what you tried and what you think it needs."
        )
    approved = ", ".join([CONFIG_NAME, *trust.named_files(config)])
    return (
        "the undo was checked, so you can try again. Find the cause, fix it if that is within what "
        "the user asked for, and run the same kavryn command again. Without a fix it will probably "
        "fail the same way, unless the cause was temporary. Do not make the change by hand, "
        "because then nothing checks or undoes it. The project owner approved these files, and "
        f"editing one blocks every action until they approve it again: {approved}. If the fix "
        "belongs in one of them, tell the user what to change instead."
    )


def execute(
    store: Store,
    *,
    root: Path,
    name: str,
    target: str,
    steps: Steps,
    params: dict[str, str],
    source: str,
    fingerprint: str,
    needs_approval: bool,
    report: Reporter | None = None,
    drill: bool = False,
) -> Outcome:
    if steps.network and os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1":
        return _blocked(
            store,
            root,
            name,
            target,
            source,
            "this action needs the network, which this sandbox blocks. Ask for permission to run "
            "the same kavryn command outside the sandbox",
        )
    problem = steps.preflight(StepContext(root, store.folder))
    if problem:
        return _blocked(store, root, name, target, source, problem)
    try:
        run, may_proceed = store.begin(
            action=name,
            target=target,
            source=source,
            params=params,
            fingerprint=fingerprint,
            needs_approval=needs_approval,
        )
    except BlockedError as exc:
        return _blocked(store, root, name, target, source, str(exc))
    if not may_proceed:
        return Outcome(
            "waiting",
            name,
            target,
            f"a person must run `kavryn approve {run.id}` in their own terminal within 15 "
            "minutes. After that, repeat the same command",
            run.id,
        )
    session = _Session(store, root, run, steps, report, drill=drill)
    try:
        return session.perform()
    finally:
        store.release(run.id)


def recover(
    config: Config | None, store: Store, run_id: str, *, report: Reporter | None = None
) -> Outcome:
    """Undo a run whose Kavryn process died, or whose earlier undo failed."""
    run = store.get(run_id)
    if not run.unresolved:
        raise KavrynError(f"{run.id} is already settled")
    if store.is_active(run):
        raise KavrynError(f"{run.id} is still running")
    if run.source != "config":
        raise KavrynError(
            f"{run.id} came from Python code, so its undo is not available here. "
            f"Fix {run.target} by hand, then run `kavryn recover {run.id} --mark-resolved`"
        )
    if config is None or not trust.is_trusted(config):
        raise KavrynError(UNTRUSTED)
    from kavryn.proc import is_alive

    if run.child_pid is not None and is_alive(run.child_pid):
        raise KavrynError(
            f"process {run.child_pid} from {run.id} may still be running. Stop it first. If that "
            f"number now belongs to another program, fix {run.target} by hand and use "
            "--mark-resolved"
        )
    store.claim(run.id)
    try:
        run = store.get(run.id)
        if not run.unresolved:
            raise KavrynError(f"{run.id} is already settled")
        if run.result is None and run.stage not in RISKY_STAGES:
            reason = "it stopped while saving the current state, before the action ran"
            store.finish(run.id, "blocked", reason, {})
            return Outcome("blocked", run.action, run.target, reason, run.id)
        action = config.actions.get(run.action)
        if action is None or not action.undoable:
            raise KavrynError(f"{run.action} has no undo in kavryn.toml. Fix it by hand")
        steps = CommandSteps(action, run.params)
        return _Session(store, config.root, run, steps, report).undo_only()
    finally:
        store.release(run.id)


class _Session:
    """One run's steps, wired into the engine as a broker adapter and verifier."""

    allowed_parameter_keys: frozenset[str]
    descriptor: AdapterDescriptor
    action_definitions: tuple[ActionDefinition, ...]

    def __init__(
        self,
        store: Store,
        root: Path,
        run: Run,
        steps: Steps,
        report: Reporter | None,
        *,
        drill: bool = False,
    ) -> None:
        self._store = store
        self._root = root
        self._run = run
        self._steps = steps
        self._report = report
        self._drill = drill
        self._lines: list[Line] = []
        self._failed_output: list[str] = []
        self._folder = store.run_folder(run.id)
        state = self._folder / "state"
        state.mkdir(exist_ok=True)
        self._ctx = StepContext(
            root=root,
            folder=self._folder,
            env={
                "KAVRYN_STATE_DIR": str(state),
                "KAVRYN_RUN_ID": run.id,
                "KAVRYN_ACTION": run.action,
            },
            on_start=lambda pid: store.child(run.id, pid),
        )
        self._case_id = run.id
        self._declare()

    def perform(self) -> Outcome:
        try:
            captured = self._steps.capture(self._ctx)
        except (KavrynError, OSError) as exc:
            captured = StepResult("failed", "current state", str(exc))
        if captured is not None:
            self._log("saved", captured)
            if not captured.ok:
                return self._settle(
                    "blocked", f"the current state could not be saved ({captured.detail})", None
                )
        undoable = self._steps.undoable
        request = self._request("action", self._run.id)
        rollback = self._request("undo", f"{self._run.id}-undo", rollback_of=request.id)
        return self._transact(request, rollback if undoable else None)

    def undo_only(self) -> Outcome:
        """Run only the undo, as an engine transaction of its own."""
        suffix = len(self._run.detail.get("recoveries", [])) + 1
        # The engine quarantines a case that holds an interrupted transaction, so
        # each recovery is a case of its own that names the run it undoes.
        self._case_id = f"{self._run.id}-recover-{suffix}"
        request = self._request("undo", self._case_id, rollback_of=self._run.id)
        self._store.finish(
            self._run.id,
            "needs_attention",
            self._run.reason or "Kavryn was stopped before the run finished",
            {"recoveries": [*self._run.detail.get("recoveries", []), request.id]},
        )
        self._recovering = True
        return self._transact(request, None)

    _recovering = False

    def _transact(self, request: ActionRequest, rollback: ActionRequest | None) -> Outcome:
        now = datetime.now(UTC)
        scope, case = self._authority(request, now)
        try:
            with SQLiteEvidenceStore(self._store.folder / "evidence.sqlite3") as evidence:
                registry = AdapterRegistry()
                registry.register(self)
                broker = ActionBroker(
                    registry=registry, audit=evidence, artifacts=evidence, journal=evidence
                )
                tx, receipt, _ = ActionTransactionCoordinator(broker, receipts=evidence).execute(
                    request,
                    case=case,
                    scope=scope,
                    now=now,
                    policy_version=_POLICY,
                    verifier=self._verify,
                    approval=self._approval(request, now),
                    rollback_request=rollback,
                    rollback_verifier=self._verify if rollback else None,
                )
        except Exception as exc:
            # The step log says how far the action got; never guess that it is safe.
            touched = self._recovering or self._store.get(self._run.id).stage in RISKY_STAGES
            return self._settle(
                "needs_attention" if touched else "blocked",
                f"Kavryn had an internal error: {type(exc).__name__}: {exc}",
                None,
            )
        failures = [f"{x.label} ({x.detail})" for x in self._lines if not x.ok]
        reason = "; ".join(failures)[:900]
        if tx.state is TransactionState.COMMITTED:
            result, reason = ("undone", "recovered") if self._recovering else ("verified", "")
        elif tx.state is TransactionState.ROLLED_BACK:
            result = "undone"
        elif tx.state is TransactionState.DENIED:
            result, reason = "blocked", tx.transitions[-1].reason
        else:
            result = "needs_attention"
            if not self._steps.undoable:
                reason = f"{reason}. This action has no undo"
        return self._settle(result, reason, receipt)

    # Adapter

    def run(self, request: ActionRequest, *, capability_ref: str) -> AdapterResult:
        del capability_ref
        undoing = request.action_type.startswith("undo.")
        self._store.stage(self._run.id, "undoing" if undoing else "running")
        try:
            step = self._steps.undo(self._ctx) if undoing else self._steps.run(self._ctx)
        except (KavrynError, OSError) as exc:
            step = StepResult("failed", "undo" if undoing else "action", str(exc))
        self._store.child(self._run.id, None)
        self._log("undo" if undoing else "ran", step)
        return AdapterResult(
            exit_status="success"
            if step.ok
            else "timeout"
            if step.status == "timeout"
            else "failure",
            output={} if step.ok else {"error": step.detail[:500]},
            stdout_digest=Digest(digest=step.output_sha256) if step.output_sha256 else None,
            duration_seconds=max(0.0, step.seconds),
        )

    # Verifier

    def _verify(self, tx: ActionTransaction, _result: AdapterResult) -> VerificationOutcome:
        undoing = tx.action_request.action_type.startswith("undo.")
        self._store.stage(self._run.id, "undo_checking" if undoing else "checking")
        check = self._steps.check_undo if undoing else self._steps.check
        results = check(self._ctx)
        if self._drill and not undoing and all(r.passed for r in results):
            results.append(CheckResult("drill", "failed", "forced failure, to test the undo"))
        found = []
        for index, item in enumerate(results):
            self._log("check", item)
            found.append(
                VerificationCheck(
                    id=f"{index}-{item.name}"[:128],
                    verifier_id=_VERIFIER,
                    passed=item.passed,
                    evidence_ref=f"evidence://{tx.case_id}/{tx.id}/{index}",
                    detail=f"{item.status}: {item.detail}"[:1000],
                )
            )
        return VerificationOutcome(
            verifier_id=_VERIFIER, checked_at=datetime.now(UTC), checks=tuple(found)
        )

    # Records

    def _log(self, kind: str, item: StepResult | CheckResult) -> None:
        is_check = isinstance(item, CheckResult)
        label = item.name if isinstance(item, CheckResult) else item.label
        ok = item.passed if isinstance(item, CheckResult) else item.ok
        line = Line(kind, label, ok, item.detail, round(item.seconds, 3), item.output_sha256)
        self._lines.append(line)
        if self._steps.record_output and item.output:
            name = f"{len(self._lines):02d}-{'check' if is_check else kind}.log"
            with contextlib.suppress(OSError):
                (self._folder / name).write_bytes(item.output)
            if not ok:
                text = item.output.decode("utf-8", "replace").strip()
                self._failed_output.append(text[-_OUTPUT_LIMIT:])
        if self._report is not None:
            self._report(line)

    def _settle(self, result: str, reason: str, engine: ExecutionReceipt | None) -> Outcome:
        outcome = Outcome(
            result, self._run.action, self._run.target, reason, self._run.id, self._lines
        )
        outcome.output = "\n".join(text for text in self._failed_output if text)
        outcome.receipt = _write_receipt(
            self._store, self._root, self._run, outcome, engine, drill=self._drill
        )
        self._store.finish(
            self._run.id,
            result,
            reason,
            {
                "lines": [asdict(x) for x in self._lines],
                "receipt": outcome.receipt,
                "drill": self._drill,
            },
        )
        return outcome

    # Engine contracts

    def _declare(self) -> None:
        suffix = self._run.action.replace("-", "_")
        self._types = {"action": f"action.{suffix}", "undo": f"undo.{suffix}"}
        # The steps enforce their own limits; the engine's is a later backstop.
        limits = {"timeout_seconds": math.ceil(self._steps.timeout) + 60, "cpu": 1, "memory_mb": 1}
        network = "declared" if self._steps.network else "none"
        effects: tuple[ActionSideEffect, ...] = (ActionSideEffect.WRITE,)
        if self._steps.network:
            effects = (*effects, ActionSideEffect.NETWORK)
        undoable = self._steps.undoable
        risk = RiskTier.R3_REVERSIBLE_RESPONSE if undoable else RiskTier.R4_CHANGE
        inputs = tuple(
            ActionParameter(
                name=name, value_type=ActionValueType.STRING, description="Declared parameter."
            )
            for name in self._run.params
        )
        common: dict[str, Any] = {
            "version": 1,
            "adapter_id": _ADAPTER,
            "risk_tier": risk,
            "side_effects": effects,
            "filesystem": "none",
            "network": network,
            "resources": ActionResources(**limits),
            "verification": VerificationContract(required=True, verifier_id=_VERIFIER),
        }
        action = ActionDefinition(
            action_type=self._types["action"],
            description=f"Declared action {self._run.action}.",
            inputs=inputs,
            reversible=undoable,
            rollback_action_type=self._types["undo"] if undoable else None,
            **common,
        )
        undo = ActionDefinition(
            action_type=self._types["undo"],
            description=f"Undo for {self._run.action}.",
            inputs=(
                *inputs,
                ActionParameter(
                    name="rollback_of",
                    value_type=ActionValueType.STRING,
                    description="The run being undone.",
                ),
            ),
            **common,
        )
        self.action_definitions = (action, undo) if undoable else (action,)
        self.allowed_parameter_keys = frozenset({*self._run.params, "rollback_of"})
        self.descriptor = AdapterDescriptor(
            id=_ADAPTER,
            version=1,
            category="declared-command",
            permissions=AdapterPermissions(filesystem="none", network=network),
            risk_tier=risk,
            limits=AdapterLimits(**limits),
            parser="exit-status",
        )

    def _request(self, kind: str, request_id: str, **extra: str) -> ActionRequest:
        return ActionRequest(
            id=request_id,
            case_id=self._case_id,
            actor_id=_AGENT if kind == "action" else "control:kavryn",
            role=ActorRole.REASONING_RUNTIME if kind == "action" else ActorRole.CONTROL_PLANE,
            action_type=self._types[kind],
            target_ref=f"service://{self._run.target}",
            adapter=_ADAPTER,
            parameters={**self._run.params, **extra},
            reason=f"{kind} {self._run.action}",
            requested_at=datetime.now(UTC),
        )

    def _authority(self, request: ActionRequest, now: datetime) -> tuple[ScopePolicy, Case]:
        """Grant exactly this action and its undo, on this target, for this run."""
        approved = "approved_by" in self._run.detail and not self._recovering
        others = tuple(t for t in self._types.values() if t != request.action_type)
        scope = ScopePolicy(
            case_id=self._case_id,
            version=1,
            authorization=Authorization(expires_at=now + timedelta(days=4)),
            targets=Targets(services=(ServiceTarget(id=self._run.target, network="declared"),)),
            network=NetworkPolicy(),
            filesystem=FilesystemPolicy(),
            tools=ToolsPolicy(allow=(_ADAPTER,)),
            actions=ActionsPolicy(
                auto=others if approved else (request.action_type, *others),
                approval=(request.action_type,) if approved else (),
            ),
            budgets=Budgets(tool_calls=2, model_tokens=1, wall_time_seconds=1, spend_usd=1),
        )
        case = Case(
            id=self._case_id,
            title=f"Declared action {self._run.action}",
            created_at=now,
            created_by="operator:local",
            scope_ref=f"scope://{self._case_id}/1",
            scope_digest=scope_policy_digest(scope),
        )
        return scope, case

    def _approval(self, request: ActionRequest, now: datetime) -> Approval | None:
        approver = self._run.detail.get("approved_by")
        if approver is None or self._recovering:
            return None
        asked = datetime.fromtimestamp(self._run.created, UTC)
        return Approval(
            id=f"approval-{self._run.id}",
            case_id=self._case_id,
            subject_ref=f"action-request://{self._run.id}/{request.id}",
            requested_at=asked,
            # Expiry was enforced when the approval was used; capturing state may
            # legitimately have taken longer than what remained of it.
            expires_at=max(asked + timedelta(seconds=APPROVAL_SECONDS), now + timedelta(minutes=1)),
            decision=ApprovalDecision.APPROVED,
            decided_by=f"operator:{approver}",
            decided_at=datetime.fromtimestamp(self._run.detail["approved_at"], UTC),
        )


def _blocked(store: Store, root: Path, name: str, target: str, source: str, reason: str) -> Outcome:
    run = store.record_blocked(action=name, target=target, source=source, reason=reason)
    outcome = Outcome("blocked", name, target, reason, run.id)
    outcome.receipt = _write_receipt(store, root, run, outcome, None)
    return outcome


def _write_receipt(
    store: Store,
    root: Path,
    run: Run,
    outcome: Outcome,
    engine: ExecutionReceipt | None,
    *,
    drill: bool = False,
) -> str | None:
    content = {
        "id": run.id,
        "result": outcome.result,
        "reason": outcome.reason,
        "action": run.action,
        "target": run.target,
        "params": run.params,
        "source": run.source,
        "config_fingerprint": run.fingerprint or None,
        "approved_by": run.detail.get("approved_by"),
        "drill": drill,
        "steps": [asdict(line) for line in outcome.lines],
        "started_at": datetime.fromtimestamp(run.created, UTC).isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "engine_receipt": engine.model_dump(mode="json") if engine else None,
        "kavryn_version": __version__,
    }
    folder = store.folder / "receipts"
    count = len(list(folder.glob(f"{run.id}*.json"))) if folder.is_dir() else 0
    path = folder / (f"{run.id}.json" if not count else f"{run.id}-{count + 1}.json")
    envelope = receipts.seal(content, receipts.load_key(create=True))
    try:
        folder.mkdir(exist_ok=True)
        path.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    except OSError:
        return None
    return path.relative_to(root).as_posix()
