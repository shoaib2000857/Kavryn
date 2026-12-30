"""Typed domain schemas for Aegis Defender (Change 1: foundation and schemas).

Every model here is immutable (frozen) and rejects unrecognized fields.
See docs/EVIDENCE_AND_ASSURANCE.md and docs/CONTROL_PLANE.md for the
conceptual schemas this module implements.
"""

from kavryn.engine.domain.action import ActionRequest
from kavryn.engine.domain.audit import AuditEvent, AuditEventType
from kavryn.engine.domain.base import (
    ActorRole,
    Digest,
    Producer,
    ProducerType,
)
from kavryn.engine.domain.case import Case, CaseStatus
from kavryn.engine.domain.evidence import Classification, EvidenceEnvelope
from kavryn.engine.domain.policy import PolicyDecision, PolicyOutcome, RiskTier
from kavryn.engine.domain.registry import SCHEMA_REGISTRY, UnknownSchemaVersionError, parse_record
from kavryn.engine.domain.scope import (
    ActionsPolicy,
    Authorization,
    Budgets,
    FilesystemPolicy,
    NetworkAllowRule,
    NetworkPolicy,
    RepositoryTarget,
    ScopePolicy,
    ServiceTarget,
    Targets,
    ToolsPolicy,
)

__all__ = [
    "SCHEMA_REGISTRY",
    "ActionRequest",
    "ActionsPolicy",
    "ActorRole",
    "AuditEvent",
    "AuditEventType",
    "Authorization",
    "Budgets",
    "Case",
    "CaseStatus",
    "Classification",
    "Digest",
    "EvidenceEnvelope",
    "FilesystemPolicy",
    "NetworkAllowRule",
    "NetworkPolicy",
    "PolicyDecision",
    "PolicyOutcome",
    "Producer",
    "ProducerType",
    "RepositoryTarget",
    "RiskTier",
    "ScopePolicy",
    "ServiceTarget",
    "Targets",
    "ToolsPolicy",
    "UnknownSchemaVersionError",
    "parse_record",
]
