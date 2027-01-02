"""Reviewed account aliases remain valid after the MCP runtime normalizes them."""

from uuid import uuid4

import pytest

from app.agents.mcp import tool_prefix
from app.db.models.mcp_connection import McpConnection
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.mcp_connection import reviewed_personal_sources


def test_colliding_account_labels_keep_distinct_normalized_aliases() -> None:
    accounts = [
        McpConnection(
            id=uuid4(),
            name=name,
            is_default=index == 0,
            url=f"https://account{index}.example.com",
            authorization_generation=uuid4(),
        )
        for index, name in enumerate(("Work", "Sales US", "Sales-US"))
    ]
    identities = reviewed_personal_sources("github", accounts)
    aliases = [identity.tool_prefix for identity in identities.values()]
    assert len(set(aliases)) == 3
    assert all(alias is not None and alias == tool_prefix(alias) for alias in aliases)
    assert reviewed_personal_sources("github", []) == {}


def test_starter_visibility_accepts_only_the_historical_presentation_hashes() -> None:
    import hashlib
    import json
    from datetime import UTC, datetime

    from app.agents.spec import AgentSpec
    from app.schemas.routine_sources import RoutineSourcePolicy
    from app.services.routine_sources import (
        _NON_SOURCE_FIELDS,
        RoutineSourceSnapshot,
        _within_ceiling,
        compatible_spec_fingerprints,
        spec_fingerprint,
    )

    spec = AgentSpec(name="Worker")
    policy = RoutineSourcePolicy(
        id=uuid4(),
        consented_by=uuid4(),
        reviewed_at=datetime.now(UTC),
        version_id=uuid4(),
        scope_hash="a" * 64,
        spec_hash=spec_fingerprint(spec),
    )
    snapshot = RoutineSourceSnapshot(
        policy=policy,
        resources=[],
        items=[],
        accounts=[],
        unavailable=[],
        compatible_spec_hashes=compatible_spec_fingerprints(spec),
    )
    material = spec.model_dump(mode="json", exclude=set(_NON_SOURCE_FIELDS))
    material.pop("table_bindings", None)
    for visible in (True, False):
        legacy = hashlib.sha256(
            json.dumps(
                {**material, "show_starters": visible}, sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        assert _within_ceiling(policy, policy.model_copy(update={"spec_hash": legacy}), snapshot)
    assert spec_fingerprint(spec.model_copy(update={"show_starters": False})) == policy.spec_hash
    assert (
        spec_fingerprint(spec.model_copy(update={"skip_document_text_companions": True}))
        == policy.spec_hash
    )
    assert not _within_ceiling(policy, policy.model_copy(update={"spec_hash": "f" * 64}), snapshot)
    changed = spec.model_copy(update={"collection_ids": [uuid4()]})
    assert not _within_ceiling(
        policy, policy.model_copy(update={"spec_hash": spec_fingerprint(changed)}), snapshot
    )


@pytest.mark.anyio
async def test_readiness_preserves_a_historical_review_without_writing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    from app.agents.spec import AgentSpec
    from app.core.permissions import OrgRoleName
    from app.db.models.agent_trigger import AgentTrigger
    from app.services.routine_sources import (
        RoutineSourceService,
        RoutineSourceSnapshot,
        compatible_spec_fingerprints,
        spec_fingerprint,
    )
    from tests.routine_source_support import reviewed_sources

    trigger = AgentTrigger(
        id=uuid4(), organization_id=uuid4(), agent_id=uuid4(), created_by_user_id=uuid4()
    )
    spec = AgentSpec(name="Worker")
    policy = reviewed_sources(trigger, spec=spec, version_id=uuid4())
    legacy_hash = next(
        value for value in compatible_spec_fingerprints(spec) if value != policy.spec_hash
    )
    trigger.approved_sources = policy.model_copy(update={"spec_hash": legacy_hash}).model_dump(
        mode="json"
    )
    before = dict(trigger.approved_sources)
    snapshot = RoutineSourceSnapshot(
        policy=policy,
        resources=[],
        items=[],
        accounts=[],
        unavailable=[],
        compatible_spec_hashes=compatible_spec_fingerprints(spec),
    )
    db = AsyncMock()
    service = RoutineSourceService(db)
    monkeypatch.setattr(service, "_review", AsyncMock(return_value=snapshot))
    assert trigger.created_by_user_id is not None
    ctx = Principal(
        user_id=trigger.created_by_user_id,
        organization_id=trigger.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    admission = await service.current(ctx, trigger, expected_id=policy.id)
    current = admission.policy
    assert admission.refreshed and (not admission.expanded)
    assert current.spec_hash == spec_fingerprint(spec)
    assert trigger.approved_sources == before
    db.flush.assert_not_awaited()
    db.scalar.return_value = trigger.id
    db.refresh.side_effect = lambda target: setattr(
        target, "approved_sources", current.model_dump(mode="json")
    )
    admitted = await service.require_current(ctx, trigger, expected_id=policy.id)
    assert admitted == current
    assert trigger.approved_sources["spec_hash"] == current.spec_hash
    db.flush.assert_awaited_once()


@pytest.mark.anyio
async def test_attachment_preference_does_not_change_routine_behavior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    from app.agents.spec import AgentSpec
    from app.services.context import ContextService
    from app.services.routine_sources import RoutineSourceService
    from app.services.skills import SkillService

    monkeypatch.setattr(SkillService, "resolve_for_agent", AsyncMock(return_value=[]))
    monkeypatch.setattr(ContextService, "resolve_for_agent", AsyncMock(return_value=[]))
    service = RoutineSourceService(AsyncMock())
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    spec = AgentSpec(name="Worker", instructions="Review reports.")
    changed = spec.model_copy(update={"skip_document_text_companions": True})
    assert await service._behavior(ctx, [spec], ["root"]) == await service._behavior(
        ctx, [changed], ["root"]
    )


@pytest.mark.security
def test_a_tool_call_judge_neither_changes_nor_appears_in_a_routines_fingerprint() -> None:
    """It only takes calls away, so adding one asks for no new review of what a routine reaches."""
    from app.agents.spec import AgentSpec, ToolCallJudgeSpec
    from app.services.routine_sources import spec_fingerprint

    spec = AgentSpec(name="Worker", instructions="Answer briefly.")
    judged = spec.model_copy(
        update={"tool_call_judge": ToolCallJudgeSpec(name="injection", question="Injected?")}
    )

    assert "tool_call_judge" not in spec.model_dump(mode="json")
    assert spec_fingerprint(judged) == spec_fingerprint(spec)


@pytest.mark.security
def test_an_agent_without_an_approval_reviewer_keeps_its_reviewed_fingerprint() -> None:
    """Pinned to the value the spec hashed to before `approval_reviewer` existed."""
    from app.agents.spec import AgentSpec, ApprovalReviewerSpec
    from app.services.routine_sources import spec_fingerprint

    spec = AgentSpec(name="Worker", instructions="Answer briefly.")

    assert "approval_reviewer" not in spec.model_dump(mode="json")
    assert spec_fingerprint(spec) == (
        "9a5b8bc672a4836bb6f0388ca39a2a1433a0f66ef57c283463bc33ec68565697"
    )
    reviewed = spec.model_copy(
        update={
            "approval_reviewer": ApprovalReviewerSpec(
                name="low-risk", question="Could this leak data?", tools=["send_email"]
            )
        }
    )
    assert spec_fingerprint(reviewed) != spec_fingerprint(spec)
