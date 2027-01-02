"""Parked tool-call approve/reject policy owned by the authorization engine.

Roles and grants alone cannot express these rules: a person-only platform call
that always asks may be approved only by that person in a personal session, while
operators with `approvals:decide` may still reject it, and a call through the
person's own MCP account may be answered by them as well as by those operators.
"""

from typing import Literal
from uuid import UUID

from app.core.permissions import Perm
from app.services.authz.personal_policy import in_person_for
from app.services.authz.principals import PrincipalService
from app.services.authz.types import Principal


def own_run(
    *,
    user_id: UUID | None,
    person_id: UUID | None,
    credential_is_key: bool,
) -> bool:
    """Whether the subject is `person_id` without presenting an API key."""
    return user_id is not None and not credential_is_key and person_id == user_id


def runs_as_its_person(*, always_asks: bool, platform_call: bool) -> bool:
    """Whether this is a call of the platform's own tools that always asks.

    Such a call runs with the platform authority of the person its run acts for,
    so only that person's answer may release it. `platform_call` is the mark the
    platform binding put on the tool and the call recorded when it parked, never
    a reading of its name, which a binding may rename to anything.
    """
    return always_asks and platform_call


def answerable_by_person(
    *, always_asks: bool, platform_call: bool, person_may_answer: bool
) -> bool:
    """Whether the run's own person may answer this call without `approvals:decide`.

    Their own platform call that always asks, or a call through their own account on
    an MCP server (`ToolApproval.person_may_answer`). The first is theirs alone to
    approve; the second an approver may still approve as well.
    """
    return person_may_answer or runs_as_its_person(
        always_asks=always_asks, platform_call=platform_call
    )


ApprovalAudience = Literal["approvers", "person", "person_or_approvers"]
"""Who may approve a parked call: whoever holds `approvals:decide`, only the person the
run acts for, or either of them."""


def approval_audience(
    *, always_asks: bool, platform_call: bool, person_may_answer: bool
) -> ApprovalAudience:
    """Who may approve this call, for a card that names them before anybody decides."""
    if runs_as_its_person(always_asks=always_asks, platform_call=platform_call):
        return "person"
    return "person_or_approvers" if person_may_answer else "approvers"


def answers_as_person(
    *,
    user_id: UUID | None,
    person_id: UUID | None,
    credential_is_key: bool,
    subject_is_publisher_fallback: bool,
    impersonator_id: UUID | None,
) -> bool:
    """Whether the subject is `person_id`, signed in as themselves.

    Neither a key, the person's own included, nor an administrator impersonating
    them gives the fresh answer a call that always asks waits for.
    """
    return (
        own_run(user_id=user_id, person_id=person_id, credential_is_key=credential_is_key)
        and not subject_is_publisher_fallback
        and impersonator_id is None
    )


def may_decide_call(
    *,
    holds_approvals_decide: bool,
    always_asks: bool,
    platform_call: bool,
    person_may_answer: bool,
    answers_as_person: bool,
) -> bool:
    """Whether the principal may answer this parked call at all (approve or reject)."""
    return holds_approvals_decide or (
        answerable_by_person(
            always_asks=always_asks,
            platform_call=platform_call,
            person_may_answer=person_may_answer,
        )
        and answers_as_person
    )


def may_approve_call(
    *,
    holds_approvals_decide: bool,
    is_app_admin: bool,
    tool_id: str,
    always_asks: bool,
    platform_call: bool,
    person_may_answer: bool,
    answers_as_person: bool,
    content_hidden: bool,
) -> bool:
    """Whether an approval would be accepted, so a surface offers Approve."""
    if always_asks and content_hidden:
        return False
    if tool_id == "agenticos_change_deployment" and not is_app_admin:
        return False
    if runs_as_its_person(always_asks=always_asks, platform_call=platform_call):
        return answers_as_person
    return holds_approvals_decide or (person_may_answer and answers_as_person)


def described_for_call(
    *,
    user_id: UUID | None,
    person_id: UUID | None,
    credential_is_key: bool,
    platform_call: bool,
) -> bool:
    """Whether the principal may read the stored description of a parked call."""
    return not platform_call or own_run(
        user_id=user_id, person_id=person_id, credential_is_key=credential_is_key
    )


def _own_run(ctx: Principal, run_user_id: UUID | None) -> bool:
    return own_run(
        user_id=ctx.user_id,
        person_id=run_user_id,
        credential_is_key=ctx.api_key_id is not None,
    )


def described_for(ctx: Principal, person_id: UUID | None, *, platform_call: bool) -> bool:
    """Whether `ctx` may read the stored description of a parked call.

    A platform call is described with the names its run's person may read - an
    agent, a skill, a dataset - so only that person reads them; everyone else
    decides from its arguments. Any other call's description has its own rule.
    """
    return described_for_call(
        user_id=ctx.user_id,
        person_id=person_id,
        credential_is_key=ctx.api_key_id is not None,
        platform_call=platform_call,
    )


def answers_for(
    ctx: Principal,
    person_id: UUID | None,
    *,
    impersonator_id: UUID | None = None,
) -> bool:
    """Whether `ctx` is `person_id`, signed in as themselves.

    When `impersonator_id` is omitted, the principal's own impersonator is used.
    """
    if impersonator_id is None:
        impersonator_id = ctx.impersonator_id
    return answers_as_person(
        user_id=ctx.user_id,
        person_id=person_id,
        credential_is_key=ctx.api_key_id is not None,
        subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
        impersonator_id=impersonator_id,
    )


def may_decide(
    ctx: Principal,
    *,
    always_asks: bool,
    platform_call: bool,
    person_may_answer: bool,
    person_id: UUID | None,
    impersonator_id: UUID | None = None,
) -> bool:
    """Whether `ctx` may answer this parked call at all.

    `approvals:decide`, or the call's own person answering a call that is theirs to
    answer (`answerable_by_person`), which needs no permission beyond being that person.
    """
    return may_decide_call(
        holds_approvals_decide=PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE),
        always_asks=always_asks,
        platform_call=platform_call,
        person_may_answer=person_may_answer,
        answers_as_person=answers_for(ctx, person_id, impersonator_id=impersonator_id),
    )


def may_approve(
    ctx: Principal,
    *,
    tool_id: str,
    always_asks: bool,
    platform_call: bool,
    person_may_answer: bool,
    person_id: UUID | None,
    content_hidden: bool,
    impersonator_id: UUID | None = None,
) -> bool:
    """Whether an approval from `ctx` would be accepted, so a surface offers Approve."""
    return may_approve_call(
        holds_approvals_decide=PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE),
        is_app_admin=PrincipalService.app_admin_bypass_for(ctx),
        tool_id=tool_id,
        always_asks=always_asks,
        platform_call=platform_call,
        person_may_answer=person_may_answer,
        answers_as_person=answers_for(ctx, person_id, impersonator_id=impersonator_id),
        content_hidden=content_hidden,
    )


def personal_session(ctx: Principal, *, impersonator_id: UUID | None = None) -> bool:
    """Whether `ctx` is a console session the named person themselves may answer in.

    Workflow approvals use this for direct assignee paths. When `impersonator_id`
    is omitted, the principal's own impersonator is used.
    """
    if impersonator_id is None:
        impersonator_id = ctx.impersonator_id
    return (
        in_person_for(ctx)
        and ctx.api_key_id is None
        and ctx.key_scopes is None
        and ctx.source_conversation_id is None
        and impersonator_id is None
    )


def may_read_workflow_approvals(ctx: Principal, *, impersonator_id: UUID | None = None) -> bool:
    """Whether the caller may open the workflow approval queue at all."""
    return PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE) or personal_session(
        ctx, impersonator_id=impersonator_id
    )


def may_decide_workflow_step(
    *,
    holds_approvals_decide: bool,
    personal_session: bool,
    subject_id: UUID,
    named_user_ids: set[str],
    named_via_groups: set[str] | None,
) -> bool:
    """Whether the caller may decide one workflow approval step.

    An organization decider must be named (or the step names nobody). A
    non-decider may only answer when the step names them directly and they are
    in a personal session.
    """
    if not holds_approvals_decide:
        return personal_session and str(subject_id) in named_user_ids
    # None means unrestricted by group. An empty set is a configured group
    # without any eligible members, including a group that was deleted.
    if not named_user_ids and named_via_groups is None:
        return True
    return str(subject_id) in named_user_ids or (
        named_via_groups is not None and str(subject_id) in named_via_groups
    )


def may_resume_parked(*, holds_approvals_decide: bool, past_own_call: bool) -> bool:
    """Whether the caller may continue a parked run past its decided calls."""
    return holds_approvals_decide or past_own_call


def can_remember_run(
    *,
    user_id: UUID | None,
    run_user_id: UUID | None,
    run_surface: str | None,
    credential_is_key: bool,
    subject_is_publisher_fallback: bool,
    impersonator_id: UUID | None,
    parent_run_id: UUID | None,
    conversation_id: UUID | None,
    agent_version_id: UUID | None,
    test_spec: object | None,
) -> bool:
    """Whether this run is one whose tool approvals the person may remember in chat."""
    return (
        run_surface == "web"
        and user_id is not None
        and run_user_id == user_id
        and not credential_is_key
        and not subject_is_publisher_fallback
        and impersonator_id is None
        and parent_run_id is None
        and conversation_id is not None
        and agent_version_id is not None
        and test_spec is None
    )


def can_remember_in_run(
    ctx: Principal,
    *,
    run_user_id: UUID | None,
    run_surface: str | None,
    parent_run_id: UUID | None,
    conversation_id: UUID | None,
    agent_version_id: UUID | None,
    test_spec: object | None,
    impersonator_id: UUID | None = None,
) -> bool:
    """Whether `ctx` may remember tool approvals for this run."""
    if impersonator_id is None:
        impersonator_id = ctx.impersonator_id
    return can_remember_run(
        user_id=ctx.user_id,
        run_user_id=run_user_id,
        run_surface=run_surface,
        credential_is_key=ctx.api_key_id is not None,
        subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
        impersonator_id=impersonator_id,
        parent_run_id=parent_run_id,
        conversation_id=conversation_id,
        agent_version_id=agent_version_id,
        test_spec=test_spec,
    )
