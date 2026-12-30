"""Verified, undoable actions for coding agents.

Names load on first use, so the hook that runs before every shell command does
not pay for the engine.
"""

from __future__ import annotations

from kavryn._version import __version__

# Importing typing here would slow every hook call.
TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

    from kavryn.engine.broker.adapter import AdapterDescriptor as AdapterDescriptor
    from kavryn.engine.broker.adapter import AdapterLimits as AdapterLimits
    from kavryn.engine.broker.adapter import AdapterPermissions as AdapterPermissions
    from kavryn.engine.broker.adapter import AdapterResult as AdapterResult
    from kavryn.engine.broker.adapter import ToolAdapter as ToolAdapter
    from kavryn.engine.broker.broker import ActionBroker as ActionBroker
    from kavryn.engine.broker.registry import AdapterRegistry as AdapterRegistry
    from kavryn.engine.core.actions import ActionDefinition as ActionDefinition
    from kavryn.engine.core.actions import ActionParameter as ActionParameter
    from kavryn.engine.core.actions import ActionResources as ActionResources
    from kavryn.engine.core.actions import ActionSideEffect as ActionSideEffect
    from kavryn.engine.core.actions import ActionValueType as ActionValueType
    from kavryn.engine.core.actions import VerificationContract as VerificationContract
    from kavryn.engine.core.coordinator import (
        ActionTransactionCoordinator as ActionTransactionCoordinator,
    )
    from kavryn.engine.core.coordinator import ReceiptPersistenceError as ReceiptPersistenceError
    from kavryn.engine.core.coordinator import VerificationCheck as VerificationCheck
    from kavryn.engine.core.coordinator import VerificationOutcome as VerificationOutcome
    from kavryn.engine.core.coordinator import Verifier as Verifier
    from kavryn.engine.core.receipt import ExecutionReceipt as ExecutionReceipt
    from kavryn.engine.core.receipt import verify_execution_receipt as verify_execution_receipt
    from kavryn.engine.core.transaction import ActionTransaction as ActionTransaction
    from kavryn.engine.core.transaction import TransactionState as TransactionState
    from kavryn.engine.demo import run_transaction_demo as run_transaction_demo
    from kavryn.engine.domain.action import ActionRequest as ActionRequest
    from kavryn.engine.domain.case import Case as Case
    from kavryn.engine.domain.scope import ScopePolicy as ScopePolicy
    from kavryn.engine.evidence.sqlite_store import SQLiteEvidenceStore as SQLiteEvidenceStore
    from kavryn.engine.policy.approval import Approval as Approval
    from kavryn.errors import ConfigError as ConfigError
    from kavryn.errors import KavrynError as KavrynError
    from kavryn.runner import Outcome as Outcome
    from kavryn.sdk import ActionContext as ActionContext
    from kavryn.sdk import Blocked as Blocked
    from kavryn.sdk import NeedsAttention as NeedsAttention
    from kavryn.sdk import NotVerified as NotVerified
    from kavryn.sdk import Undone as Undone
    from kavryn.sdk import action as action

_EXPORTS = {
    "ActionBroker": "kavryn.engine.broker.broker",
    "ActionContext": "kavryn.sdk",
    "ActionDefinition": "kavryn.engine.core.actions",
    "ActionParameter": "kavryn.engine.core.actions",
    "ActionRequest": "kavryn.engine.domain.action",
    "ActionResources": "kavryn.engine.core.actions",
    "ActionSideEffect": "kavryn.engine.core.actions",
    "ActionTransaction": "kavryn.engine.core.transaction",
    "ActionTransactionCoordinator": "kavryn.engine.core.coordinator",
    "ActionValueType": "kavryn.engine.core.actions",
    "AdapterDescriptor": "kavryn.engine.broker.adapter",
    "AdapterLimits": "kavryn.engine.broker.adapter",
    "AdapterPermissions": "kavryn.engine.broker.adapter",
    "AdapterRegistry": "kavryn.engine.broker.registry",
    "AdapterResult": "kavryn.engine.broker.adapter",
    "Approval": "kavryn.engine.policy.approval",
    "Blocked": "kavryn.sdk",
    "Case": "kavryn.engine.domain.case",
    "ConfigError": "kavryn.errors",
    "ExecutionReceipt": "kavryn.engine.core.receipt",
    "KavrynError": "kavryn.errors",
    "NeedsAttention": "kavryn.sdk",
    "NotVerified": "kavryn.sdk",
    "Outcome": "kavryn.runner",
    "ReceiptPersistenceError": "kavryn.engine.core.coordinator",
    "SQLiteEvidenceStore": "kavryn.engine.evidence.sqlite_store",
    "ScopePolicy": "kavryn.engine.domain.scope",
    "ToolAdapter": "kavryn.engine.broker.adapter",
    "TransactionState": "kavryn.engine.core.transaction",
    "Undone": "kavryn.sdk",
    "VerificationCheck": "kavryn.engine.core.coordinator",
    "VerificationContract": "kavryn.engine.core.actions",
    "VerificationOutcome": "kavryn.engine.core.coordinator",
    "Verifier": "kavryn.engine.core.coordinator",
    "action": "kavryn.sdk",
    "run_transaction_demo": "kavryn.engine.demo",
    "verify_execution_receipt": "kavryn.engine.core.receipt",
}

__all__ = ["__version__", *_EXPORTS]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module 'kavryn' has no attribute {name!r}")
    from importlib import import_module

    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
