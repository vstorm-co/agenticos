"""Workflow registry routes - the Builder's backend for workflows.

Routes acting on the *collection* of workflows - listing, creating, the node
catalog - carry a `require(...)` gate. Routes acting on *one* workflow
deliberately do not: `WorkflowRegistryService` resolves the role scope and
any resource grant, and reports a refusal as "not found" so ids stay
unprobeable - the same split `.claude/rules/permissions-rbac.md` documents
for agents.
"""

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import (
    Auth,
    PortabilitySvc,
    RuleConsentRequestSvc,
    WorkflowPortableSvc,
    WorkflowRegistrySvc,
    WorkflowRuleConsentSvc,
    WorkflowStatsSvc,
    require,
)
from app.api.public_api import PUBLIC
from app.core.exceptions import BadRequestError
from app.core.permissions import Perm
from app.schemas.mcp_connection import McpConnectionUsable, McpConnectionUsableList
from app.schemas.resource_bundle import (
    BundleDocumentCreate,
    BundleDownloadCreate,
    BundleImportCreate,
    BundleImportRead,
    BundlePreview,
    BundleResourceKind,
)
from app.schemas.tool_rules import RuleConsentCreate, RuleConsentRequested, WorkflowRuleConsents
from app.schemas.workflow import (
    NodeCatalog,
    WorkflowActiveUpdate,
    WorkflowCreate,
    WorkflowDetail,
    WorkflowDraftCheck,
    WorkflowDraftUpdate,
    WorkflowExpressionCheck,
    WorkflowExpressionResult,
    WorkflowInputSchema,
    WorkflowList,
    WorkflowPreparationCreate,
    WorkflowPreparationRead,
    WorkflowPublish,
    WorkflowPublished,
    WorkflowRead,
    WorkflowSettings,
    WorkflowUpdate,
    WorkflowVersionDetail,
    WorkflowVersionList,
    WorkflowVersionRestore,
)
from app.schemas.workflow_portable import WorkflowExport, WorkflowImported
from app.schemas.workflow_stats import WorkflowsSummary, WorkflowStats

router = APIRouter(dependencies=[PUBLIC])


@router.post(
    "/bundle-import-preview",
    response_model=BundlePreview,
    dependencies=[Depends(require(Perm.WORKFLOWS_CREATE))],
)
async def preview_workflow_bundle(
    data: BundleDocumentCreate, service: PortabilitySvc, ctx: Auth
) -> Any:
    """Review a selectable resource bundle before importing a workflow draft."""
    return await service.preview_document(ctx, data.text, workflow=True)


@router.post(
    "/bundle-import",
    response_model=BundleImportRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.WORKFLOWS_CREATE))],
)
async def import_workflow_bundle(
    data: BundleImportCreate, service: PortabilitySvc, ctx: Auth
) -> Any:
    """Create reviewed drafts without publishing or enabling their triggers."""
    return await service.import_workflow(ctx, data)


@router.get("/{workflow_id}/export-preview", response_model=BundlePreview)
async def preview_workflow_export(
    workflow_id: UUID, service: PortabilitySvc, ctx: Auth, published: bool = False
) -> Any:
    """List accessible workflow dependencies before selecting portable content."""
    return await service.export_resource(
        ctx, BundleResourceKind.WORKFLOW, workflow_id, metadata_only=True, published=published
    )


@router.post("/{workflow_id}/bundle-export", response_class=Response)
async def download_workflow_bundle(
    workflow_id: UUID, data: BundleDownloadCreate, service: PortabilitySvc, ctx: Auth
) -> Any:
    """Download selected workflow definitions without run output or uploaded-file bindings."""
    content = await service.download_workflow(ctx, workflow_id, data)
    return Response(
        content=content,
        media_type="application/json" if data.file_format == "json" else "application/yaml",
        headers={
            "Content-Disposition": f'attachment; filename="workflow-{workflow_id}.{data.file_format}"'
        },
    )


@router.post(
    "/check-expression",
    response_model=WorkflowExpressionResult,
    dependencies=[Depends(require(Perm.WORKFLOWS_VIEW))],
)
async def check_expression(data: WorkflowExpressionCheck, service: WorkflowRegistrySvc) -> Any:
    """Check a workflow expression without executing it or loading a workflow."""
    return service.check_expression(data.expression)


@router.get(
    "/node-catalog",
    response_model=NodeCatalog,
    dependencies=[Depends(require(Perm.WORKFLOWS_VIEW))],
)
async def list_node_catalog(
    service: WorkflowRegistrySvc,
    definition_id: str | None = Query(
        None, min_length=1, description="Only versions of this node type"
    ),
    compact: bool = Query(False, description="Skip schemas and ports when browsing summaries"),
) -> Any:
    """Registered workflow node types. By default the editor gets the complete catalog."""
    return await service.node_catalog(definition_id=definition_id, compact=compact)


@router.get("", response_model=WorkflowList, dependencies=[Depends(require(Perm.WORKFLOWS_VIEW))])
async def list_workflows(
    service: WorkflowRegistrySvc,
    ctx: Auth,
    project_id: UUID | None = Query(
        None, description="Only resources linked to this accessible project"
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Workflows this member can see - their own, plus what was shared with them."""
    return await service.list(
        ctx,
        skip=skip,
        limit=limit,
        **({"project_id": project_id} if project_id is not None else {}),
    )


@router.post(
    "",
    response_model=WorkflowRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.WORKFLOWS_CREATE))],
)
async def create_workflow(data: WorkflowCreate, service: WorkflowRegistrySvc, ctx: Auth) -> Any:
    """Create a draft, empty or from a ready `template_id`.

    Ready templates provision a private table and validated graph in this transaction.
    They need table create/edit/view permissions. Test the draft without setup;
    publication remains an explicit action.
    """
    return await service.create(ctx, data)


@router.post(
    "/prepare",
    response_model=WorkflowPreparationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.WORKFLOWS_CREATE))],
)
async def prepare_workflow(
    data: WorkflowPreparationCreate, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """Create a private table and validated draft together; execute and publish nothing."""
    return await service.prepare(ctx, data)


@router.post(
    "/import",
    response_model=WorkflowImported,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.WORKFLOWS_CREATE))],
)
async def import_workflow(data: WorkflowExport, service: WorkflowPortableSvc, ctx: Auth) -> Any:
    """A new draft workflow from an exported file. Every resource the file could not
    carry - an agent, a table, a secret, a member - is listed in `unresolved`, to
    be chosen before the draft publishes."""
    return await service.import_(ctx, data)


@router.get(
    "/summary",
    response_model=WorkflowsSummary,
    dependencies=[Depends(require(Perm.WORKFLOWS_VIEW))],
)
async def summarize_workflows(
    service: WorkflowStatsSvc,
    ctx: Auth,
    first: date = Query(alias="from", description="The first UTC day, inclusive"),
    last: date = Query(alias="to", description="The last UTC day, inclusive"),
) -> Any:
    """The real runs of every workflow the caller may see over the days asked - how
    many, how many failed, what they cost - the five busiest, and how many runs wait
    for a person now. For the dashboard's card."""
    if last < first or (last - first).days > 366:
        raise BadRequestError(message="Ask for at most a year, from a day before the last")
    return await service.summary(ctx, first=first, last=last)


@router.get("/{workflow_id}/export", response_model=WorkflowExport)
async def export_workflow(workflow_id: UUID, service: WorkflowPortableSvc, ctx: Auth) -> Any:
    """The workflow's draft as a file another deployment can import: no ids of this
    one, no pinned data and no secret values, with what it left out listed."""
    return await service.export(ctx, workflow_id)


@router.get("/{workflow_id}", response_model=WorkflowDetail)
async def get_workflow(workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth) -> Any:
    """One workflow with the graph currently being edited."""
    return await service.get(ctx, workflow_id)


@router.patch("/{workflow_id}", response_model=WorkflowDetail)
async def update_workflow(
    workflow_id: UUID, data: WorkflowUpdate, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """Rename a workflow, or change its description or tags. Its handle stays."""
    return await service.update(ctx, workflow_id, data)


@router.put("/{workflow_id}/active", response_model=WorkflowDetail)
async def set_workflow_active(
    workflow_id: UUID, data: WorkflowActiveUpdate, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """Switch on or pause the trigger the published version starts from on its own.

    A webhook, a schedule or a new table record; `trigger_active` in the answer
    says where it now stands. A version started by hand, over the API or from chat
    has none, and is refused with `BAD_REQUEST`.
    """
    return await service.set_active(ctx, workflow_id, data.is_active)


@router.put("/{workflow_id}/settings", response_model=WorkflowDetail)
async def update_workflow_settings(
    workflow_id: UUID, data: WorkflowSettings, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """Replace what the workflow is run with: its timezone, a default run deadline,
    the error workflow started when a run fails, and how long runs are kept.

    The workflow's settings, not a version's: they apply to every later run. An
    error workflow must be one the caller can run that starts from
    `trigger.workflow_failed`; otherwise 422 `WORKFLOW_SETTINGS_INVALID` names the
    field.
    """
    return await service.update_settings(ctx, workflow_id, data)


@router.post("/{workflow_id}/archive", response_model=WorkflowDetail)
async def archive_workflow(workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth) -> Any:
    """Retire a workflow, keeping its versions and runs, and pause its trigger."""
    return await service.archive(ctx, workflow_id)


@router.post("/{workflow_id}/unarchive", response_model=WorkflowDetail)
async def unarchive_workflow(workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth) -> Any:
    """Bring an archived workflow back. Its trigger stays paused until switched on."""
    return await service.unarchive(ctx, workflow_id)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth) -> None:
    """Permanently remove a workflow with its versions, runs and shares.

    Refused with `WORKFLOW_IN_USE` (409) while one of its runs has not ended, or
    when runs of another workflow were started by its runs.
    """
    await service.delete(ctx, workflow_id)


@router.get("/{workflow_id}/mcp-connections", response_model=McpConnectionUsableList)
async def list_workflow_mcp_connections(
    workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """The organization's MCP servers an `mcp.call` step of this workflow may bind.

    For whoever may edit the workflow, by role or by a grant on it, so no
    `mcp:manage` is needed to choose a server. Disabled servers are listed too.
    Only a narrow projection comes back - name, label, catalog entry, tools and
    test time; never the URL, the credential or the consent.
    """
    items = await service.usable_mcp_connections(ctx, workflow_id)
    return McpConnectionUsableList(
        items=[McpConnectionUsable.from_model(c) for c in items], total=len(items)
    )


@router.get("/{workflow_id}/stats", response_model=WorkflowStats)
async def get_workflow_stats(
    workflow_id: UUID,
    service: WorkflowStatsSvc,
    ctx: Auth,
    days: int = Query(30, ge=1, le=365, description="How many UTC days back, today included"),
) -> Any:
    """How the workflow's real runs went over the window - how many ended each way,
    how long they took, what they cost by day and by step - and this month's spend,
    test runs included, against its monthly budget."""
    return await service.stats(ctx, workflow_id, days=days)


@router.get("/{workflow_id}/versions", response_model=WorkflowVersionList)
async def list_workflow_versions(
    workflow_id: UUID,
    service: WorkflowRegistrySvc,
    ctx: Auth,
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
) -> Any:
    """A metadata page, newest first; pass next_before for older versions. No graphs."""
    return await service.list_versions(ctx, workflow_id, before=before, limit=limit)


@router.get("/{workflow_id}/input-schema", response_model=WorkflowInputSchema)
async def get_workflow_input_schema(
    workflow_id: UUID,
    service: WorkflowRegistrySvc,
    ctx: Auth,
    version_id: UUID | None = Query(default=None),
) -> Any:
    """Discover a published version's Draft 2020-12 trigger input contracts.

    Defaults to the current published version. Pass a version id to inspect
    an older version. Entries identify the trigger to select with entry_node_id
    when starting a run; schemas include local references without expanding them.
    """
    return await service.input_schema(ctx, workflow_id, version_id=version_id)


@router.get("/{workflow_id}/versions/{version_id}", response_model=WorkflowVersionDetail)
async def get_workflow_version(
    workflow_id: UUID, version_id: UUID, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """One published version with its frozen graph, for a read-only preview."""
    return await service.get_version(ctx, workflow_id, version_id)


@router.post("/{workflow_id}/versions/{version_id}/restore", response_model=WorkflowDetail)
async def restore_workflow_version(
    workflow_id: UUID,
    version_id: UUID,
    data: WorkflowVersionRestore,
    service: WorkflowRegistrySvc,
    ctx: Auth,
) -> Any:
    """Make a published version's graph the draft again, if the draft is still at
    `expected_revision`.

    The version itself is unchanged and no new version is created until the
    draft is published. A stale revision answers `REVISION_CONFLICT` (409).
    """
    return await service.restore_version(ctx, workflow_id, version_id, data)


@router.patch("/{workflow_id}/draft", response_model=WorkflowDetail)
async def update_workflow_draft(
    workflow_id: UUID, data: WorkflowDraftUpdate, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """Replace the draft graph, if it is still at `expected_revision`.

    A stale revision answers `REVISION_CONFLICT` (409) naming the current
    one; the autosave that owns this call reads it and retries.
    """
    return await service.update_draft(ctx, workflow_id, data)


@router.post("/{workflow_id}/publish", response_model=WorkflowPublished)
async def publish_workflow(
    workflow_id: UUID, data: WorkflowPublish, service: WorkflowRegistrySvc, ctx: Auth
) -> Any:
    """Validate the draft graph, freeze it as the version that runs, and switch on
    the trigger it starts from.

    A webhook or schedule trigger comes back in `exposure`, running as you; a
    webhook's signing secret is in `webhook_secret` on the publish that first
    switched it on, and nowhere else.

    `rule_consents` lets the new version use, without asking, tools that one of the
    organization's rules asks about. When one of them cannot be given, the answer names the
    field and nothing is published."""
    return await service.publish(ctx, workflow_id, data)


@router.get("/{workflow_id}/rule-consents", response_model=WorkflowRuleConsents)
async def draft_rule_consents(workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth) -> Any:
    """The organization's tool rules over the draft's tools, for a publish to consent to.

    Only the tools a rule covers, those of its agents and their delegates included. Each
    names the steps that call it, and `asks_anyway` marks a step that waits for a person
    by its own settings. A draft that could not be published answers what is wrong with it.
    """
    return await service.draft_rule_consents(ctx, workflow_id)


@router.get(
    "/{workflow_id}/versions/{version_id}/rule-consents", response_model=WorkflowRuleConsents
)
async def version_rule_consents(
    workflow_id: UUID, version_id: UUID, service: WorkflowRuleConsentSvc, ctx: Auth
) -> Any:
    """The organization's tool rules over a published version's tools, and who let which run.

    For whoever may edit the workflow, and for a member who may see it and holds
    `approvals:decide` or `tool_rules:manage`.
    """
    return await service.review(ctx, workflow_id, version_id)


@router.post(
    "/{workflow_id}/versions/{version_id}/rule-consents", response_model=WorkflowRuleConsents
)
async def give_version_rule_consents(
    workflow_id: UUID,
    version_id: UUID,
    data: RuleConsentCreate,
    service: WorkflowRuleConsentSvc,
    ctx: Auth,
) -> Any:
    """Let tools a rule asks about run in this version without asking.

    Send the `review_token` from GET: a changed rule, tool or server is refused with 409
    rather than consented to unseen. Needs `approvals:decide` in a console session and the
    organization's standing consent setting. A rule that refuses, or that asks every time,
    accepts none.

    A consent ends when the rule changes or the connection is moved to another server. The
    next published version needs its own. A test run of the draft always asks.
    """
    return await service.give(ctx, workflow_id, version_id, data)


@router.post(
    "/{workflow_id}/versions/{version_id}/rule-consents/request",
    response_model=RuleConsentRequested,
)
async def request_version_rule_consents(
    workflow_id: UUID, version_id: UUID, service: RuleConsentRequestSvc, ctx: Auth
) -> Any:
    """Ask those who decide approvals to let this version's tools run without asking.

    For somebody who may read this list and not consent, in a console session. Everybody
    with `approvals:decide` who can open the workflow gets a notice, once a day for the same
    list. When there is nothing to ask for, or nobody to ask, the 400 says why in `reason`:
    `can_consent`, `organization`, `nothing_to_ask` or `nobody`.
    """
    return await service.for_workflow(ctx, workflow_id, version_id)


@router.delete(
    "/{workflow_id}/versions/{version_id}/rule-consents/{consent_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def revoke_version_rule_consent(
    workflow_id: UUID,
    version_id: UUID,
    consent_id: UUID,
    service: WorkflowRuleConsentSvc,
    ctx: Auth,
) -> None:
    """Make the tool ask again. Whoever may see this list can."""
    await service.revoke(ctx, workflow_id, version_id, consent_id)


@router.get("/{workflow_id}/check", response_model=WorkflowDraftCheck)
async def check_workflow_draft(workflow_id: UUID, service: WorkflowRegistrySvc, ctx: Auth) -> Any:
    """Read-only graph/resource validation; it does not verify external integrations."""
    return await service.check_draft(ctx, workflow_id)
