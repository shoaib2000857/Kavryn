from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from kavryn.engine.domain import (
    ActionsPolicy,
    Authorization,
    Budgets,
    Case,
    FilesystemPolicy,
    NetworkPolicy,
    RepositoryTarget,
    ScopePolicy,
    ServiceTarget,
    Targets,
    ToolsPolicy,
)
from kavryn.engine.domain.scope import scope_policy_digest

CASE_ID = "AGE-0001"


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 9, 3, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def scope_policy_kwargs(now: datetime) -> dict[str, Any]:
    return {
        "case_id": CASE_ID,
        "version": 1,
        "authorization": Authorization(expires_at=now + timedelta(days=7)),
        "targets": Targets(
            repositories=(RepositoryTarget(id="demo-api", commit="a" * 40),),
            services=(ServiceTarget(id="demo-api-range", network=f"range-{CASE_ID}"),),
        ),
        "network": NetworkPolicy(),
        "filesystem": FilesystemPolicy(
            read=(f"artifact://{CASE_ID}/source",),
            write=(f"workspace://{CASE_ID}/candidate",),
        ),
        "tools": ToolsPolicy(allow=("semgrep.scan", "pytest.run", "http.replay")),
        "actions": ActionsPolicy(
            auto=("evidence.read", "scan.run", "test.run", "patch.propose"),
            approval=("contain.rate_limit", "deployment.rollout"),
            deny=("host.shell", "iam.admin", "audit.modify"),
        ),
        "budgets": Budgets(
            tool_calls=100, model_tokens=100_000, wall_time_seconds=3600, spend_usd=20
        ),
    }


@pytest.fixture
def scope_policy(scope_policy_kwargs: dict[str, Any]) -> ScopePolicy:
    return ScopePolicy(**scope_policy_kwargs)


@pytest.fixture
def case(now: datetime, scope_policy: ScopePolicy) -> Case:
    return Case(
        id=CASE_ID,
        title="Path traversal in demo-api",
        created_at=now,
        created_by="operator:alice",
        scope_ref=f"scope://{CASE_ID}/1",
        scope_digest=scope_policy_digest(scope_policy),
    )


def bind(case: Case, scope: ScopePolicy) -> Case:
    """Return ``case`` bound to a different scope, as opening a new case would."""
    return case.model_copy(update={"scope_digest": scope_policy_digest(scope)})
