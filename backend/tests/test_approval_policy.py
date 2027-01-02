"""Parked-call approve/reject policy: roles alone cannot express person-only rules."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm
from app.services.authz import Action, AuthorizationService, ParkedCallTarget
from app.services.authz.approval_policy import (
    can_remember_in_run,
    can_remember_run,
    described_for,
    may_approve,
    may_decide,
    may_decide_workflow_step,
    may_read_workflow_approvals,
    may_resume_parked,
    personal_session,
)
from app.services.authz.types import Credential, Execution, Principal, Reason
from app.services.workflow_execution.approvals import WorkflowApprovalService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORG = uuid4()
_PERSON = uuid4()
_OTHER = uuid4()


def _ctx(
    *,
    user_id=_PERSON,
    role: str = OrgRoleName.MEMBER.value,
    app_admin: bool = False,
    api_key_id=None,
    key_scopes: frozenset[Perm] | None = None,
    subject_is_publisher_fallback: bool = False,
) -> Principal:
    credential = Credential.API_KEY if api_key_id is not None else Credential.SESSION
    return Principal(
        user_id=user_id,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        api_key_id=api_key_id,
        key_scopes=key_scopes,
        subject_is_publisher_fallback=subject_is_publisher_fallback,
        credential=credential,
        execution=Execution.REQUEST,
        impersonator_id=None,
        deployment_admin_granted=False,
    )


def _principal(
    *,
    subject_id=_PERSON,
    role: str | None = OrgRoleName.MEMBER.value,
    app_admin: bool = False,
    credential: Credential = Credential.SESSION,
    impersonator_id=None,
    key_scopes: frozenset[Perm] | None = None,
) -> Principal:
    return Principal(
        user_id=subject_id,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=credential,
        impersonator_id=impersonator_id,
        key_scopes=key_scopes,
        deployment_admin_granted=False,
    )


def _person_only(**overrides) -> ParkedCallTarget:
    base = {
        "organization_id": _ORG,
        "acts_for_user_id": _PERSON,
        "tool_id": "agenticos_publish_agent",
        "always_asks": True,
        "platform_call": True,
        "content_hidden": False,
    }
    base.update(overrides)
    return ParkedCallTarget(**base)


async def test_member_may_approve_and_reject_own_person_only_call() -> None:
    ctx = _ctx()
    assert may_decide(
        ctx, always_asks=True, platform_call=True, person_may_answer=False, person_id=_PERSON
    )
    assert may_approve(
        ctx,
        tool_id="agenticos_publish_agent",
        always_asks=True,
        platform_call=True,
        person_may_answer=False,
        person_id=_PERSON,
        content_hidden=False,
    )
    engine = AuthorizationService(MagicMock())
    target = _person_only()
    approve = await engine.authorize(_principal(), Action.APPROVALS_APPROVE, target)
    reject = await engine.authorize(_principal(), Action.APPROVALS_REJECT, target)
    assert approve.allowed and reject.allowed


async def test_owner_may_reject_but_not_approve_another_persons_call() -> None:
    ctx = _ctx(user_id=_OTHER, role=OrgRoleName.OWNER.value)
    assert may_decide(
        ctx, always_asks=True, platform_call=True, person_may_answer=False, person_id=_PERSON
    )
    assert not may_approve(
        ctx,
        tool_id="agenticos_publish_agent",
        always_asks=True,
        platform_call=True,
        person_may_answer=False,
        person_id=_PERSON,
        content_hidden=False,
    )
    engine = AuthorizationService(MagicMock())
    principal = _principal(subject_id=_OTHER, role=OrgRoleName.OWNER.value)
    target = _person_only()
    approve = await engine.authorize(principal, Action.APPROVALS_APPROVE, target)
    reject = await engine.authorize(principal, Action.APPROVALS_REJECT, target)
    assert not approve.allowed and approve.reason is Reason.PERSON_ONLY
    assert reject.allowed


async def test_member_key_cannot_decide_own_person_only_call() -> None:
    ctx = _ctx(api_key_id=uuid4(), key_scopes=frozenset(Perm))
    assert not may_decide(
        ctx, always_asks=True, platform_call=True, person_may_answer=False, person_id=_PERSON
    )
    engine = AuthorizationService(MagicMock())
    principal = _principal(credential=Credential.API_KEY, key_scopes=frozenset(Perm))
    target = _person_only()
    assert not (await engine.authorize(principal, Action.APPROVALS_APPROVE, target)).allowed
    assert not (await engine.authorize(principal, Action.APPROVALS_REJECT, target)).allowed


async def test_impersonator_cannot_answer_as_the_person() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal(impersonator_id=uuid4())
    target = _person_only()
    assert not (await engine.authorize(principal, Action.APPROVALS_APPROVE, target)).allowed
    assert not (await engine.authorize(principal, Action.APPROVALS_REJECT, target)).allowed


@pytest.mark.parametrize(
    ("impersonator", "allowed"), [(None, True), (_OTHER, False)], ids=["own", "impersonated"]
)
def test_only_the_person_can_answer_and_remember_a_personal_call(
    impersonator: UUID | None, allowed: bool
) -> None:
    ctx = _ctx()
    assert (
        may_approve(
            ctx,
            tool_id="share_memory",
            always_asks=True,
            platform_call=True,
            person_may_answer=False,
            person_id=_PERSON,
            content_hidden=False,
            impersonator_id=impersonator,
        )
        is allowed
    )
    assert (
        can_remember_in_run(
            ctx,
            run_user_id=_PERSON,
            run_surface="web",
            parent_run_id=None,
            conversation_id=uuid4(),
            agent_version_id=uuid4(),
            test_spec=None,
            impersonator_id=impersonator,
        )
        is allowed
    )


def test_a_key_or_other_person_cannot_read_the_platform_call_description() -> None:
    assert described_for(_ctx(), _PERSON, platform_call=True)
    assert not described_for(_ctx(api_key_id=uuid4()), _PERSON, platform_call=True)
    assert not described_for(_ctx(user_id=_OTHER), _PERSON, platform_call=True)


async def test_hidden_content_blocks_approve_but_not_reject() -> None:
    ctx = _ctx(role=OrgRoleName.OPERATOR.value)
    assert may_decide(
        ctx, always_asks=True, platform_call=False, person_may_answer=False, person_id=_OTHER
    )
    assert not may_approve(
        ctx,
        tool_id="send_email",
        always_asks=True,
        platform_call=False,
        person_may_answer=False,
        person_id=_OTHER,
        content_hidden=True,
    )
    engine = AuthorizationService(MagicMock())
    principal = _principal(role=OrgRoleName.OPERATOR.value)
    target = ParkedCallTarget(
        organization_id=_ORG,
        acts_for_user_id=_OTHER,
        tool_id="send_email",
        always_asks=True,
        platform_call=False,
        content_hidden=True,
    )
    approve = await engine.authorize(principal, Action.APPROVALS_APPROVE, target)
    reject = await engine.authorize(principal, Action.APPROVALS_REJECT, target)
    assert not approve.allowed and approve.reason is Reason.CONTENT_HIDDEN
    assert reject.allowed


async def test_deployment_change_needs_app_admin() -> None:
    engine = AuthorizationService(MagicMock())
    target = ParkedCallTarget(
        organization_id=_ORG,
        acts_for_user_id=_PERSON,
        tool_id="agenticos_change_deployment",
        always_asks=False,
        platform_call=False,
    )
    assert not may_approve(
        _ctx(role=OrgRoleName.OPERATOR.value),
        tool_id="agenticos_change_deployment",
        always_asks=False,
        platform_call=False,
        person_may_answer=False,
        person_id=_PERSON,
        content_hidden=False,
    )
    operator = _principal(role=OrgRoleName.OPERATOR.value)
    admin = _principal(role=OrgRoleName.OPERATOR.value, app_admin=True)
    refused = await engine.authorize(operator, Action.APPROVALS_APPROVE, target)
    allowed = await engine.authorize(admin, Action.APPROVALS_APPROVE, target)
    assert not refused.allowed and refused.reason is Reason.DEPLOYMENT_ADMIN
    assert allowed.allowed


async def test_principal_drives_the_same_person_only_rule() -> None:
    ctx = _ctx(role=OrgRoleName.OWNER.value, user_id=_OTHER)
    principal = ctx
    decision = await AuthorizationService(MagicMock()).authorize(
        principal, Action.APPROVALS_APPROVE, _person_only()
    )
    assert not decision.allowed and decision.reason is Reason.PERSON_ONLY


def test_personal_session_refuses_keys_and_impersonation() -> None:
    assert personal_session(_ctx(), impersonator_id=None)
    assert not personal_session(_ctx(api_key_id=uuid4()), impersonator_id=None)
    assert not personal_session(_ctx(), impersonator_id=uuid4())


def test_workflow_queue_admits_deciders_or_personal_sessions() -> None:
    assert may_read_workflow_approvals(_ctx(role=OrgRoleName.OPERATOR.value))
    assert may_read_workflow_approvals(_ctx(), impersonator_id=None)
    assert not may_read_workflow_approvals(
        _ctx(api_key_id=uuid4(), key_scopes=frozenset()), impersonator_id=None
    )


@pytest.mark.parametrize(
    ("groups", "eligible", "allowed"),
    [([], [], True), ([str(uuid4())], [], False), ([str(uuid4())], [_PERSON], True)],
)
async def test_group_only_approvals_do_not_become_unassigned_when_a_group_is_empty(
    groups: list[str], eligible: list[UUID], allowed: bool
) -> None:
    approval = MagicMock(approver_user_ids=[], approver_group_ids=groups)
    ctx = _ctx(role=OrgRoleName.OPERATOR.value)
    with patch(
        "app.services.workflow_execution.approvals.group_approvers",
        AsyncMock(return_value=eligible),
    ):
        assert await WorkflowApprovalService(MagicMock())._eligible(ctx, approval) is allowed


def test_workflow_step_names_constrain_deciders() -> None:
    named = {str(_PERSON)}
    assert may_decide_workflow_step(
        holds_approvals_decide=True,
        personal_session=True,
        subject_id=_PERSON,
        named_user_ids=named,
        named_via_groups=set(),
    )
    assert not may_decide_workflow_step(
        holds_approvals_decide=True,
        personal_session=True,
        subject_id=_OTHER,
        named_user_ids=named,
        named_via_groups=set(),
    )
    assert may_decide_workflow_step(
        holds_approvals_decide=False,
        personal_session=True,
        subject_id=_PERSON,
        named_user_ids=named,
        named_via_groups=set(),
    )
    assert not may_decide_workflow_step(
        holds_approvals_decide=False,
        personal_session=False,
        subject_id=_PERSON,
        named_user_ids=named,
        named_via_groups=set(),
    )


def test_resume_needs_decide_or_own_platform_call() -> None:
    assert may_resume_parked(holds_approvals_decide=True, past_own_call=False)
    assert may_resume_parked(holds_approvals_decide=False, past_own_call=True)
    assert not may_resume_parked(holds_approvals_decide=False, past_own_call=False)


def test_remember_needs_own_top_level_web_chat() -> None:
    assert can_remember_run(
        user_id=_PERSON,
        run_user_id=_PERSON,
        run_surface="web",
        credential_is_key=False,
        subject_is_publisher_fallback=False,
        impersonator_id=None,
        parent_run_id=None,
        conversation_id=uuid4(),
        agent_version_id=uuid4(),
        test_spec=None,
    )
    assert not can_remember_run(
        user_id=_PERSON,
        run_user_id=_PERSON,
        run_surface="web",
        credential_is_key=True,
        subject_is_publisher_fallback=False,
        impersonator_id=None,
        parent_run_id=None,
        conversation_id=uuid4(),
        agent_version_id=uuid4(),
        test_spec=None,
    )


def test_a_missing_run_cannot_remember_an_approval() -> None:
    from app.services.approvals import ApprovalService

    assert not ApprovalService.can_remember_in_run(_ctx(), None)


@pytest.mark.parametrize("always_asks", [False, True])
async def test_the_person_answers_a_call_through_their_own_account(always_asks: bool) -> None:
    facts = {
        "always_asks": always_asks,
        "platform_call": False,
        "person_may_answer": True,
        "person_id": _PERSON,
    }

    def approves(ctx) -> bool:
        return may_approve(ctx, tool_id="jira_create_issue", content_hidden=False, **facts)

    person = _ctx()
    assert may_decide(person, **facts) and approves(person)
    # An approver keeps their say; anybody else, and the person's own key, has none.
    owner = _ctx(user_id=_OTHER, role=OrgRoleName.OWNER.value)
    assert may_decide(owner, **facts) and approves(owner)
    for refused in (_ctx(user_id=_OTHER), _ctx(api_key_id=uuid4())):
        assert not may_decide(refused, **facts) and not approves(refused)

    engine = AuthorizationService(MagicMock())
    target = _person_only(
        tool_id="jira_create_issue",
        always_asks=always_asks,
        platform_call=False,
        person_may_answer=True,
    )
    for action in (Action.APPROVALS_APPROVE, Action.APPROVALS_REJECT):
        assert (await engine.authorize(_principal(), action, target)).allowed
        assert not (await engine.authorize(_principal(subject_id=_OTHER), action, target)).allowed
