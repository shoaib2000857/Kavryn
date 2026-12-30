"""One regression test per engine defect reproduced before the 0.2 redesign."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Thread
from typing import Any

import pytest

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
    ActionResources,
    ActionSideEffect,
    VerificationContract,
)
from kavryn.engine.core.coordinator import (
    ActionTransactionCoordinator,
    VerificationCheck,
    VerificationOutcome,
)
from kavryn.engine.core.transaction import ActionTransaction, TransactionState
from kavryn.engine.domain import (
    ActionsPolicy,
    Authorization,
    Budgets,
    Case,
    FilesystemPolicy,
    NetworkPolicy,
    ScopePolicy,
    ServiceTarget,
    Targets,
    ToolsPolicy,
)
from kavryn.engine.domain.action import ActionRequest
from kavryn.engine.domain.base import ActorRole
from kavryn.engine.domain.policy import RiskTier
from kavryn.engine.domain.scope import scope_policy_digest
from kavryn.engine.evidence.audit import InMemoryAuditSink
from kavryn.engine.evidence.store import InMemoryArtifactStore

OK = AdapterResult(exit_status="success", duration_seconds=0)


class World:
    def __init__(
        self,
        behaviour: Callable[[dict[str, Any]], AdapterResult],
        *,
        action: str = "contain.edit",
        timeout: int = 30,
        budget: int = 10,
    ) -> None:
        self.now = datetime.now(UTC)
        self.state: dict[str, Any] = {"value": "original", "runs": 0}
        limits = AdapterLimits(timeout_seconds=timeout, cpu=1, memory_mb=64)
        do = ActionDefinition(
            action_type=action,
            version=1,
            adapter_id="probe.a",
            description="probe",
            risk_tier=RiskTier.R3_REVERSIBLE_RESPONSE,
            filesystem="none",
            side_effects=(ActionSideEffect.WRITE,),
            reversible=True,
            rollback_action_type="contain.undo",
            resources=ActionResources(timeout_seconds=timeout, cpu=1, memory_mb=64),
            verification=VerificationContract(required=True, verifier_id="verifier:p"),
        )
        undo = do.model_copy(
            update={
                "action_type": "contain.undo",
                "reversible": False,
                "rollback_action_type": None,
            }
        )
        world = self

        class Probe:
            descriptor = AdapterDescriptor(
                id="probe.a",
                version=1,
                category="probe",
                permissions=AdapterPermissions(filesystem="none"),
                risk_tier=RiskTier.R3_REVERSIBLE_RESPONSE,
                limits=limits,
                parser="p",
            )
            allowed_parameter_keys: frozenset[str] = frozenset()
            action_definitions: tuple[ActionDefinition, ...] = (do, undo)

            def run(self, request: ActionRequest, *, capability_ref: str) -> AdapterResult:
                if request.action_type == "contain.undo":
                    world.state["value"] = "original"
                    return OK
                world.state["runs"] += 1
                return behaviour(world.state)

        registry = AdapterRegistry()
        registry.register(Probe())
        self.broker = ActionBroker(
            registry=registry, audit=InMemoryAuditSink(), artifacts=InMemoryArtifactStore()
        )
        self.scope = ScopePolicy(
            case_id="AGE-0001",
            version=1,
            authorization=Authorization(expires_at=self.now + timedelta(minutes=10)),
            targets=Targets(services=(ServiceTarget(id="s", network="n"),)),
            network=NetworkPolicy(),
            filesystem=FilesystemPolicy(),
            tools=ToolsPolicy(allow=("probe.a",)),
            actions=ActionsPolicy(auto=(action, "contain.undo")),
            budgets=Budgets(tool_calls=budget, model_tokens=1, wall_time_seconds=60, spend_usd=1),
        )
        self.case = Case(
            id="AGE-0001",
            title="t",
            created_at=self.now,
            created_by="operator:p",
            scope_ref="scope://AGE-0001/1",
            scope_digest=scope_policy_digest(self.scope),
        )
        self.request = ActionRequest(
            id="r1",
            case_id="AGE-0001",
            actor_id="reasoning_runtime:p",
            role=ActorRole.REASONING_RUNTIME,
            action_type=action,
            target_ref="service://s",
            adapter="probe.a",
            reason="probe",
            requested_at=self.now,
        )

    def _verify(self, _tx: ActionTransaction, _result: AdapterResult) -> VerificationOutcome:
        check = VerificationCheck(
            id="c",
            verifier_id="verifier:p",
            passed=True,
            evidence_ref="evidence://AGE-0001/c",
            detail="ok",
        )
        return VerificationOutcome(verifier_id="verifier:p", checked_at=self.now, checks=(check,))

    def execute(self, scope: ScopePolicy | None = None) -> TransactionState:
        tx, _receipt, _outcome = ActionTransactionCoordinator(self.broker).execute(
            self.request,
            case=self.case,
            scope=scope or self.scope,
            now=self.now,
            policy_version="v",
            verifier=self._verify,
            rollback_request=self.request.model_copy(
                update={"id": "r1u", "action_type": "contain.undo"}
            ),
            rollback_verifier=self._verify,
        )
        return tx.state


def _half_write_then_fail(state: dict[str, Any]) -> AdapterResult:
    state["value"] = "half-written"
    return AdapterResult(exit_status="failure", duration_seconds=0)


def _half_write_then_raise(state: dict[str, Any]) -> AdapterResult:
    state["value"] = "half-written"
    raise OSError("boom")


@pytest.mark.parametrize("behaviour", [_half_write_then_fail, _half_write_then_raise])
def test_partial_failure_is_undone(
    behaviour: Callable[[dict[str, Any]], AdapterResult],
) -> None:
    world = World(behaviour)
    assert world.execute() is TransactionState.ROLLED_BACK
    assert world.state["value"] == "original"


def test_action_that_overruns_its_timeout_is_not_committed() -> None:
    def slow(state: dict[str, Any]) -> AdapterResult:
        time.sleep(1.2)
        state["value"] = "late"
        return OK

    world = World(slow, timeout=1)
    assert world.execute() is TransactionState.ROLLED_BACK
    assert world.state["value"] == "original"


def test_concurrent_requests_cannot_overrun_the_call_budget() -> None:
    def slow(_state: dict[str, Any]) -> AdapterResult:
        time.sleep(0.2)
        return OK

    world = World(slow, budget=1)

    def submit(index: int) -> None:
        world.broker.submit(
            world.request.model_copy(update={"id": f"q{index}"}),
            case=world.case,
            scope=world.scope,
            now=world.now,
            decision_id=f"d{index}",
            policy_version="v",
        )

    threads = [Thread(target=submit, args=(i,)) for i in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert world.state["runs"] == 1
    assert world.broker.usage_for("AGE-0001").tool_calls == 1


def test_scope_that_differs_from_the_case_fingerprint_is_denied() -> None:
    world = World(lambda _s: OK)
    swapped = world.scope.model_copy(update={"version": 99})
    assert world.execute(swapped) is TransactionState.DENIED
    assert world.state["runs"] == 0


def test_declared_action_outside_the_builtin_namespaces_can_run() -> None:
    assert World(lambda _s: OK, action="files.write").execute() is TransactionState.COMMITTED


def test_network_use_can_be_declared() -> None:
    assert AdapterPermissions(filesystem="none", network="declared").network == "declared"


def test_transitions_carry_real_time() -> None:
    def slow(_state: dict[str, Any]) -> AdapterResult:
        time.sleep(0.05)
        return OK

    world = World(slow)
    world.execute()
    tx = world.broker._transactions["r1"]
    assert tx.updated_at - tx.created_at >= timedelta(milliseconds=40)
