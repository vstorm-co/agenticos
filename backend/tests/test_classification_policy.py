"""The direct classifier's two decisions, independent of the queue and model."""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.exceptions import AuthenticationError
from app.core.permissions import Perm
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.user import User
from app.services.authz import Action, AuthorizationService, KnowledgeBaseTarget, PrincipalService
from app.services.authz.types import Credential, Execution, Principal, Reason

pytestmark = pytest.mark.anyio


def _session() -> tuple[User, Principal]:
    user = User(id=uuid4(), is_app_admin=True)
    admitted = Principal(
        user_id=user.id,
        organization_id=uuid4(),
        active_member_role="viewer",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    return (user, admitted)


@pytest.mark.parametrize(
    ("grant", "scopes", "expected"),
    [
        (False, frozenset({Perm.RUNS_VIEW}), Reason.RUNS_VIEW),
        (True, frozenset(), Reason.RUNS_VIEW),
        (True, frozenset({Perm.RUNS_VIEW}), Reason.SESSION_REQUIRED),
    ],
)
async def test_key_scope_and_oauth_grant_are_distinct_from_the_account_flag(
    grant: bool, scopes: frozenset[Perm], expected: Reason
) -> None:
    user, admitted = _session()
    facts = PrincipalService.request_facts(
        user=user,
        admitted=replace(admitted, api_key_id=uuid4(), key_scopes=scopes),
        deployment_admin_granted=grant,
        impersonator_id=None,
    )
    assert facts.account_is_app_admin and facts.credential is Credential.API_KEY
    result = await AuthorizationService(MagicMock()).authorize(
        facts, Action.REQUEST_GAP_CLASSIFICATION, KnowledgeBaseTarget(uuid4(), None)
    )
    assert not result.allowed and result.reason is expected


def test_request_cannot_mix_one_accounts_membership_and_anothers_admin_flag() -> None:
    user, admitted = _session()
    with pytest.raises(AuthenticationError):
        PrincipalService.request_facts(
            user=user,
            admitted=replace(admitted, user_id=uuid4()),
            deployment_admin_granted=False,
            impersonator_id=None,
        )


async def test_job_cannot_authorize_submission_even_when_role_reaches_all_runs() -> None:
    user, admitted = _session()
    facts = PrincipalService.request_facts(
        user=user,
        admitted=replace(admitted, active_member_role="owner"),
        deployment_admin_granted=False,
        impersonator_id=None,
    )
    job = replace(facts, execution=Execution.JOB, credential=Credential.NONE)
    result = await AuthorizationService(MagicMock()).authorize(
        job, Action.REQUEST_GAP_CLASSIFICATION, KnowledgeBaseTarget(uuid4(), None)
    )
    assert result.reason is Reason.SESSION_REQUIRED


async def test_a_target_must_be_the_named_row_in_the_subjects_organization() -> None:
    user, admitted = _session()
    principal = PrincipalService.request_facts(
        user=user,
        admitted=replace(admitted, active_member_role="owner"),
        deployment_admin_granted=False,
        impersonator_id=None,
    )
    job = replace(principal, execution=Execution.JOB, credential=Credential.NONE)
    org_id = admitted.organization_id
    kb = KnowledgeBase(id=uuid4(), organization_id=org_id)
    foreign = KnowledgeBase(id=uuid4(), organization_id=uuid4())
    engine = AuthorizationService(MagicMock())
    for target in (
        KnowledgeBaseTarget(uuid4(), kb),
        KnowledgeBaseTarget(foreign.id, foreign),
        KnowledgeBaseTarget(uuid4(), None),
    ):
        assert (
            await engine.authorize(job, Action.CLASSIFY_GAPS, target)
        ).reason is Reason.KB_NOT_FOUND


async def test_classification_rechecks_edit_access_even_after_session_admission() -> None:
    user, admitted = _session()
    principal = PrincipalService.request_facts(
        user=user,
        admitted=replace(admitted, active_member_role="owner"),
        deployment_admin_granted=False,
        impersonator_id=None,
    )
    kb = KnowledgeBase(id=uuid4(), organization_id=admitted.organization_id)
    engine = AuthorizationService(MagicMock())
    request = await engine.authorize(
        principal, Action.REQUEST_GAP_CLASSIFICATION, KnowledgeBaseTarget(kb.id, None)
    )
    assert request.allowed
    job = replace(principal, execution=Execution.JOB, credential=Credential.NONE)
    target = KnowledgeBaseTarget(kb.id, kb)
    with patch.object(engine, "allows_kb", AsyncMock(side_effect=[True, False])) as access:
        assert (await engine.authorize(job, Action.CLASSIFY_GAPS, target)).allowed
        assert (
            await engine.authorize(job, Action.CLASSIFY_GAPS, target)
        ).reason is Reason.KB_NOT_FOUND
    ctx = access.await_args.args[0]
    assert ctx.credential is Credential.NONE and ctx.execution == "job"
    assert access.await_args.kwargs == {"edit": True}


def test_a_denial_outside_the_classification_contract_is_a_programming_error() -> None:
    from app.services.authz.types import Decision
    from app.services.knowledge_gaps import _require_classification_decision

    with pytest.raises(ValueError, match="Unknown classification denial: person_only"):
        _require_classification_decision(Decision(Reason.PERSON_ONLY), uuid4())
