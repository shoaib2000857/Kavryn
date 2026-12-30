"""Human approval records: identity, decision, expiry and subject."""

from __future__ import annotations

from enum import StrEnum
from typing import Final, Literal

from pydantic import model_validator

from kavryn.engine.domain.base import ActorId, AegisModel, AwareDatetime, CaseId, RecordId, Uri

__all__ = ["Approval", "ApprovalDecision"]

APPROVAL_SCHEMA_VERSION: Final[Literal["aegis.approval/v1"]] = "aegis.approval/v1"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"


class Approval(AegisModel):
    schema_version: Literal["aegis.approval/v1"] = APPROVAL_SCHEMA_VERSION
    id: RecordId
    case_id: CaseId
    subject_ref: Uri
    requested_at: AwareDatetime
    expires_at: AwareDatetime
    decision: ApprovalDecision | None = None
    decided_by: ActorId | None = None
    decided_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _decision_fields_are_consistent(self) -> Approval:
        if self.expires_at <= self.requested_at:
            raise ValueError("approval expiry must be after its request time")
        decided_fields = (self.decided_by, self.decided_at)
        if self.decision is None and any(f is not None for f in decided_fields):
            raise ValueError("decided_by/decided_at must be unset when there is no decision")
        if self.decision is not None and any(f is None for f in decided_fields):
            raise ValueError("decided_by and decided_at are required once a decision is recorded")
        if (
            self.decided_at is not None
            and not self.requested_at <= self.decided_at < self.expires_at
        ):
            raise ValueError("approval decision time must fall within its validity window")
        return self
