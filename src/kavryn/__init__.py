"""Public Kavryn SDK facade; existing evidence/schema identifiers remain stable.

This exposes explicit broker/coordinator contracts, not a generic shell or an
agent loop. Authority is process-local and this alpha is not production hardened.
"""

from kavryn.engine.broker.adapter import (
    AdapterDescriptor,
    AdapterLimits,
    AdapterPermissions,
    AdapterResult,
    ToolAdapter,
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
    ReceiptPersistenceError,
    VerificationCheck,
    VerificationOutcome,
    Verifier,
)
from kavryn.engine.core.receipt import ExecutionReceipt, verify_execution_receipt
from kavryn.engine.core.transaction import ActionTransaction, TransactionState
from kavryn.engine.demo import run_transaction_demo
from kavryn.engine.domain.action import ActionRequest
from kavryn.engine.domain.case import Case
from kavryn.engine.domain.scope import ScopePolicy
from kavryn.engine.evidence.sqlite_store import SQLiteEvidenceStore
from kavryn.engine.policy.approval import Approval

__version__ = "0.1.0"

__all__ = [
    "ActionBroker",
    "ActionDefinition",
    "ActionParameter",
    "ActionRequest",
    "ActionResources",
    "ActionSideEffect",
    "ActionTransaction",
    "ActionTransactionCoordinator",
    "ActionValueType",
    "AdapterDescriptor",
    "AdapterLimits",
    "AdapterPermissions",
    "AdapterRegistry",
    "AdapterResult",
    "Approval",
    "Case",
    "ExecutionReceipt",
    "ReceiptPersistenceError",
    "SQLiteEvidenceStore",
    "ScopePolicy",
    "ToolAdapter",
    "TransactionState",
    "VerificationCheck",
    "VerificationContract",
    "VerificationOutcome",
    "Verifier",
    "run_transaction_demo",
    "verify_execution_receipt",
]
