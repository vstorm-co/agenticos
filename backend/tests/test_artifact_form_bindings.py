"""A restored page and an old public link must still refer to the same form."""

from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.artifact import Artifact
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_exposure import ExposureAdapter, WorkflowExposure
from app.schemas.artifact import ArtifactForm
from app.schemas.workflow_exposure import WorkflowFormSubmission
from app.services import artifact_actions, rate_limit
from app.services.artifact import ArtifactService
from app.services.authz.types import Credential, Decision, Execution, Principal, Reason
from app.services.workflow_exposure import WorkflowExposureService
from app.workflows.triggers import FORM

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _exposure(node_id: UUID) -> WorkflowExposure:
    return WorkflowExposure(
        adapter=ExposureAdapter.FORM.value,
        node_instance_id=node_id,
        is_active=True,
        form_token="current",
    )


@pytest.mark.parametrize(
    ("case", "problem"),
    [
        ("unbound", "no longer has bound"),
        ("archived", "archived"),
        ("unpublished", "no published version"),
        ("ambiguous", "several forms"),
        ("replaced", "no longer has the form"),
        ("unchanged", None),
    ],
)
async def test_restore_rechecks_the_exact_trigger_on_the_current_workflow(
    monkeypatch: pytest.MonkeyPatch, case: str, problem: str | None
) -> None:
    org = uuid4()
    ctx = Principal(
        user_id=uuid4(),
        organization_id=org,
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    artifact = Artifact(id=uuid4(), organization_id=org)
    workflow = Workflow(
        id=uuid4(),
        organization_id=org,
        name="Contact",
        status=WorkflowStatus.PUBLISHED.value,
        live_trigger=FORM,
        live_triggers=[FORM],
    )
    form = ArtifactForm(form_workflow_id=workflow.id, node_id=uuid4())
    exposures = [_exposure(form.node_id)]
    if case == "archived":
        workflow.status = WorkflowStatus.ARCHIVED.value
    if case == "unpublished":
        workflow.status = WorkflowStatus.DRAFT.value
        workflow.live_trigger = None
        workflow.live_triggers = []
    if case == "ambiguous":
        exposures.append(_exposure(uuid4()))
    if case == "replaced":
        exposures = [_exposure(uuid4())]

    binding = CapabilityBindingSpec(id="workflows", config={"workflow_ids": [str(workflow.id)]})
    spec = AgentSpec(name="Reporter", capabilities=[] if case == "unbound" else [binding])
    service = ArtifactService(MagicMock())
    monkeypatch.setattr(service, "_publishing_spec", AsyncMock(return_value=spec))
    monkeypatch.setattr(artifact_actions.workflow_repo, "get", AsyncMock(return_value=workflow))
    monkeypatch.setattr(
        artifact_actions.AuthorizationService,
        "authorize",
        AsyncMock(return_value=Decision(Reason.ALLOWED)),
    )
    monkeypatch.setattr(
        artifact_actions.workflow_exposure_repo,
        "list_for_workflow",
        AsyncMock(return_value=exposures),
    )

    if problem is None:
        await service._recheck_actions(ctx, artifact, [], form)
    else:
        with pytest.raises(AuthorizationError, match=problem):
            await service._recheck_actions(ctx, artifact, [], form)


async def test_a_public_page_cannot_submit_to_a_replacement_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered = AsyncMock(return_value=[_exposure(uuid4())])
    allowance = AsyncMock()
    monkeypatch.setattr(artifact_actions.workflow_exposure_repo, "list_for_workflow", registered)
    monkeypatch.setattr(rate_limit, "form_submission_allowed", allowance)
    org, workflow = uuid4(), uuid4()
    db = MagicMock()

    with pytest.raises(NotFoundError, match="Form not found"):
        await WorkflowExposureService(db).submit_from_page(
            organization_id=org,
            workflow_id=workflow,
            node_id=uuid4(),
            page_id=uuid4(),
            page_version=1,
            submission=WorkflowFormSubmission(values={"name": "Ada"}),
        )

    registered.assert_awaited_once_with(db, workflow_id=workflow, organization_id=org)
    allowance.assert_not_awaited()
