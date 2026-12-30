"""Map an engine approval to this example's workflow triggers."""

from __future__ import annotations

from datetime import datetime

from aegis.workflow.states import Trigger
from kavryn.engine.policy.approval import Approval, ApprovalDecision

__all__ = ["resolve_approval"]


def resolve_approval(approval: Approval | None, *, now: datetime) -> Trigger | None:
    """Return the workflow trigger for this approval gate.

    ``None`` means genuinely still pending (no decision yet, not
    expired) — the caller must not transition. Every other case is
    unambiguous: no approval request at all, an explicit denial, or a
    timeout with no decision all fail closed to ``DENIED_OR_EXPIRED``;
    only an explicit ``APPROVED`` decision (regardless of how close to
    or past its own expiry the check happens) resolves to ``APPROVED``
    — expiry bounds how long a decision may be *awaited*, not how long
    an already-granted decision remains valid.
    """
    if approval is None:
        return None
    if approval.decision is ApprovalDecision.APPROVED:
        return Trigger.APPROVED
    if approval.decision is ApprovalDecision.DENIED:
        return Trigger.DENIED_OR_EXPIRED
    if now >= approval.expires_at:
        return Trigger.DENIED_OR_EXPIRED
    return None
