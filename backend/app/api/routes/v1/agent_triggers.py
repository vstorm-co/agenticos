"""When an agent runs itself - the Builder's "Schedules" for one agent.

Almost every route here acts on *one* agent, so it carries no `require(...)` gate.
That is the access layer's rule, not an oversight: a role gate cannot see the grants
on a row, so a Viewer holding an explicit run grant on a single agent would be
refused before `resolve_access` ever widened their access. The decision is handed to
`AgentTriggerService`, which reads the role scope *and* the grant through
`agents:run`, and reports a refusal as "not found" so agent ids stay unprobeable.

The one exception is the org-wide listing on `org_router` (`GET /triggers`): a
collection route with no single resource whose grants could widen the answer, so it
carries `require(agents:view)` as its coarse first door, exactly as `GET /agents`
and the org-wide `GET /runs` do. The per-agent visibility filtering still happens in
the service. `tests/api/test_platform_routes.py` enforces both halves.

Listing, creating, firing, changing and removing a trigger are public API, each
marked on its route, so a key - and the platform's own MCP server an agent asks
"do this every Monday" through - reaches them (#2301). Portals, presets and
signing secrets stay the console's.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import (
    AgentTriggerSvc,
    Auth,
    RoutineRuleConsentSvc,
    RuleConsentRequestSvc,
    require,
)
from app.api.public_api import PUBLIC
from app.core.permissions import Perm
from app.schemas.agent_trigger import (
    TriggerActivationRead,
    TriggerAttemptList,
    TriggerCreate,
    TriggerCreateRead,
    TriggerDispatchRead,
    TriggerFilteredEventRead,
    TriggerList,
    TriggerPromptPreview,
    TriggerPromptPreviewRequest,
    TriggerRead,
    TriggerUpdate,
)
from app.schemas.portal import (
    PortalCatalog,
    PortalTargetList,
    PortalTargetRead,
)
from app.schemas.routine_access import RoutineAccessReview, RoutineAccessUpdate
from app.schemas.routine_readiness import TriggerReadinessList, TriggerReadinessRequest
from app.schemas.tool_rules import (
    RoutineRuleConsents,
    RuleConsentCreate,
    RuleConsentRequested,
)
from app.schemas.trigger_template import TriggerTemplateList, TriggerTemplateRead
from app.services import trigger_templates

router = APIRouter()

# A second router, mounted without the `/agents` prefix, for the one trigger view
# that is not about a single agent: every schedule and trigger in the
# organization. It cannot live on `router` - `/agents/triggers` would be shadowed
# by `/agents/{agent_id}` from the registry, which is registered first - so it is
# its own top-level `/triggers`, the same shape as the org-wide `/runs` listing.
org_router = APIRouter()


@org_router.get(
    "/trigger-portals",
    response_model=PortalCatalog,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_trigger_portals(ctx: Auth, service: AgentTriggerSvc) -> Any:
    """The services a trigger can be built on, each with its ready-made presets.

    Gated like `GET /triggers` and `GET /mcp-catalog` on the coarse `agents:view`
    first door - browsing what can be set up, not acting on one agent. Each entry
    carries the organization's connection state for that portal (id, usability,
    whether the grant covers the webhook scopes), so a caller who may create a
    trigger sees a connected portal as usable without the `mcp:manage`-gated
    connection listing.
    """
    items = await service.list_portals(ctx)
    return PortalCatalog(items=items, total=len(items))


@org_router.get(
    "/trigger-templates",
    response_model=TriggerTemplateList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_trigger_templates() -> Any:
    """Ready-made triggers, so a schedule or an event starts from a template.

    Hand-curated data, gated like `GET /trigger-portals` on the coarse
    `agents:view` first door - browsing what can be set up, not acting on one
    agent. Each carries a prompt plus the mode that decides which flow offers
    it: a cadence for a schedule, an event source for an event.
    """
    items = [TriggerTemplateRead.model_validate(template) for template in trigger_templates.CATALOG]
    return TriggerTemplateList(items=items, total=len(items))


@org_router.get(
    "/trigger-portals/{portal_key}/targets",
    response_model=PortalTargetList,
)
async def list_portal_targets(
    portal_key: str,
    ctx: Auth,
    service: AgentTriggerSvc,
    connection_id: UUID = Query(..., description="The connected account to enumerate targets from"),
    agent_id: UUID = Query(..., description="The agent the trigger is being built for"),
) -> Any:
    """The repositories (or channels) a portal's preset can point at.

    No role gate: enumerating an account's repositories is part of building a
    trigger on one agent, so the service resolves `agents:run` on *that* agent
    per resource - a role gate here refused a Viewer whose one run grant is
    exactly what lets them create the trigger. An empty list is a legitimate
    answer - a portal that registers no webhooks, or a connection that cannot
    be read - and the picker falls back to a free-text target.
    """
    targets = await service.list_portal_targets(ctx, portal_key, connection_id, agent_id=agent_id)
    items = [PortalTargetRead(id=target.id, label=target.label) for target in targets]
    return PortalTargetList(items=items, total=len(items))


@org_router.get(
    "/triggers",
    response_model=TriggerList,
    dependencies=[PUBLIC, Depends(require(Perm.AGENTS_VIEW))],
)
async def list_org_triggers(
    ctx: Auth,
    service: AgentTriggerSvc,
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """Every schedule and trigger in the organization the caller may see."""
    items, total = await service.list_for_organization(ctx, skip=skip, limit=limit)
    return TriggerList(items=items, total=total)


@org_router.post(
    "/triggers/readiness",
    response_model=TriggerReadinessList,
    dependencies=[PUBLIC, Depends(require(Perm.AGENTS_VIEW))],
)
async def org_trigger_readiness(
    body: TriggerReadinessRequest, ctx: Auth, service: AgentTriggerSvc
) -> Any:
    """What would stop each routine's next activation, as bounded reason codes.

    A read, sent as a POST because it names up to 100 routines - every row one
    screen shows. Each is evaluated as its creator with the checks a fire makes,
    a paused routine as well. A routine the caller cannot see is left out of
    `items`; no answer names a source, account or credential.
    """
    return TriggerReadinessList(items=await service.readiness(ctx, body.trigger_ids))


@router.get("/{agent_id}/triggers", response_model=TriggerList, dependencies=[PUBLIC])
async def list_triggers(agent_id: UUID, ctx: Auth, service: AgentTriggerSvc) -> Any:
    """Every schedule on this agent."""
    items = await service.list_for_agent(ctx, agent_id)
    return TriggerList(items=items, total=len(items))


@router.post(
    "/{agent_id}/triggers",
    response_model=TriggerCreateRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[PUBLIC],
)
async def create_trigger(
    agent_id: UUID, data: TriggerCreate, ctx: Auth, service: AgentTriggerSvc
) -> Any:
    """Schedule this agent to run itself.

    Answers with `TriggerCreateRead` - a `TriggerRead` that carries the minted
    signing secret once, only for a manual-delivery preset the caller must wire
    a relay for. Every other read uses `TriggerRead`, which has no such field.
    """
    return await service.create(ctx, agent_id, data)


@router.post("/{agent_id}/triggers/preview-event-prompt", response_model=TriggerPromptPreview)
async def preview_event_prompt(
    agent_id: UUID, data: TriggerPromptPreviewRequest, ctx: Auth, service: AgentTriggerSvc
) -> Any:
    """Render inline event references against a caller-supplied JSON sample."""
    return await service.preview_event_prompt(ctx, agent_id, data)


@router.post(
    "/{agent_id}/triggers/{trigger_id}/run",
    response_model=TriggerDispatchRead,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[PUBLIC],
)
async def run_trigger_now(
    agent_id: UUID, trigger_id: UUID, ctx: Auth, service: AgentTriggerSvc
) -> Any:
    """Fire this trigger once, as its creator, without disturbing how it fires.

    Works for either kind: a schedule fires one extra time with its cadence
    untouched, and an event trigger fires as a manual test-fire - the base prompt
    with no delivery context, so the agent, its prompt and its budget can be
    confirmed without a signed payload or a real delivery.

    202, not 200: the fire is dispatched once this request commits rather than run
    inside it, so the trigger comes back as it stands and its `last_run_id` still
    names a previous finished or parked run (#658). `activation_id` identifies
    this specific fire: its run records it as `routine_activation_id`, or its
    before-run attempt records it as `activation_id`. Other concurrent fires
    cannot settle this dispatch, and client and worker clocks need not agree.
    """
    accepted = await service.run_now(ctx, agent_id, trigger_id)
    return TriggerDispatchRead(
        **TriggerRead.model_validate(accepted.trigger).model_dump(),
        activation_id=accepted.activation_id,
        job_id=accepted.job_id,
    )


@router.get(
    "/{agent_id}/triggers/{trigger_id}/activations/{activation_id}",
    response_model=TriggerActivationRead,
)
async def trigger_activation_status(
    agent_id: UUID,
    trigger_id: UUID,
    activation_id: UUID,
    ctx: Auth,
    service: AgentTriggerSvc,
    job_id: UUID | None = Query(None),
) -> Any:
    """Console receipt for one accepted fire, independent of history pagination.

    `job_id` is the accepted response's queue receipt. Missing or inaccessible
    activations return 404. A completed job without a run or refusal reports
    `not_started`, including a routine paused before its worker admitted it.
    """
    return await service.activation_status(ctx, agent_id, trigger_id, activation_id, job_id)


@router.post(
    "/{agent_id}/triggers/{trigger_id}/rotate-secret",
    response_model=TriggerCreateRead,
)
async def rotate_trigger_secret(
    agent_id: UUID, trigger_id: UUID, ctx: Auth, service: AgentTriggerSvc
) -> Any:
    """Re-seal an event trigger's signing secret, revealing the new one once.

    The URL is the trigger's identity and never changes; only the secret rotates.
    Answers with `TriggerCreateRead`, which carries the new plaintext once for a
    trigger the platform does not hold the secret for (a manual delivery, or an
    auto one that fell back) - every other read uses `TriggerRead`, which has no
    such field. A schedule has no secret and is refused; management is gated on the
    creator-or-`agents:edit` rule the service resolves per row.
    """
    return await service.rotate_secret(ctx, agent_id, trigger_id)


@router.patch(
    "/{agent_id}/triggers/{trigger_id}", response_model=TriggerRead, dependencies=[PUBLIC]
)
async def update_trigger(
    agent_id: UUID,
    trigger_id: UUID,
    data: TriggerUpdate,
    ctx: Auth,
    service: AgentTriggerSvc,
) -> Any:
    """Pause, resume, retime, repoint, or reword a schedule."""
    return await service.update(ctx, agent_id, trigger_id, data)


@router.delete(
    "/{agent_id}/triggers/{trigger_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[PUBLIC],
)
async def delete_trigger(
    agent_id: UUID, trigger_id: UUID, ctx: Auth, service: AgentTriggerSvc
) -> Response:
    """Remove a schedule entirely - the agent stops running itself."""
    await service.delete(ctx, agent_id, trigger_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{agent_id}/triggers/{trigger_id}/access", response_model=RoutineAccessReview)
async def routine_access(
    agent_id: UUID, trigger_id: UUID, ctx: Auth, service: AgentTriggerSvc
) -> Any:
    """The routine's access review: the sources it may reach and a setting for each tool.

    Lists every tool the routine's agent version gives it, reads included, with
    the agent's own setting, the routine's reviewed setting and what the caller
    may choose. The routine's creator only, in a console session or through a
    key they issued with `personal:consent`.
    """
    return await service.access(ctx, agent_id, trigger_id)


@router.put("/{agent_id}/triggers/{trigger_id}/access", response_model=RoutineAccessReview)
async def replace_routine_access(
    agent_id: UUID,
    trigger_id: UUID,
    data: RoutineAccessUpdate,
    ctx: Auth,
    service: AgentTriggerSvc,
) -> Any:
    """Save the routine's access review, replacing the previous one.

    Send the `review_token` from GET: a changed source, tool or routine is
    refused with 409 rather than reviewed unseen. A tool left out takes its
    mode's default: in `reviewed` a read runs and a tool that changes something
    asks; under `trust_agent` the agent decides.

    - `allow` runs a tool without asking only where the agent lets it run freely;
      on a tool that changes something it needs `approvals:decide` and the
      organization's standing consent setting.
    - `mode: trust_agent` follows the agent's future access without a new review.
      It needs `approvals:decide`, the organization's `routines_may_trust_agent`
      and a schedule routine; the creator's personal accounts are still reviewed.

    The routine's creator only, in a console session or through a key they
    issued with `personal:consent`; `allow` on a tool that changes something,
    `delegates: allow` and `trust_agent` need the console session. Saving does
    not enable a paused routine.
    """
    return await service.set_access(ctx, agent_id, trigger_id, data)


@router.get("/{agent_id}/triggers/{trigger_id}/rule-consents", response_model=RoutineRuleConsents)
async def routine_rule_consents(
    agent_id: UUID, trigger_id: UUID, ctx: Auth, service: RoutineRuleConsentSvc
) -> Any:
    """The organization's tool rules over this routine's tools, and who let which run.

    Only the tools a rule covers, those of delegates included. For the routine's
    creator, and for a member who may see the agent and holds `approvals:decide` or
    `tool_rules:manage`.
    """
    return await service.review(ctx, agent_id, trigger_id)


@router.post("/{agent_id}/triggers/{trigger_id}/rule-consents", response_model=RoutineRuleConsents)
async def give_routine_rule_consents(
    agent_id: UUID,
    trigger_id: UUID,
    data: RuleConsentCreate,
    ctx: Auth,
    service: RoutineRuleConsentSvc,
) -> Any:
    """Let tools a rule asks about run in this routine without asking.

    Send the `review_token` from GET: a changed rule, routine, tool or server is refused
    with 409 rather than consented to unseen. Needs `approvals:decide` in a console session
    and the organization's standing consent setting. A rule that refuses, or that asks
    every time, accepts none.

    A consent ends when the rule or the routine's work changes, or the connection is moved
    to another server. It does not end when the connection gets new credentials for the same
    server, or when a new version of the agent is published, unless the routine pins its
    version.
    """
    return await service.give(ctx, agent_id, trigger_id, data)


@router.post(
    "/{agent_id}/triggers/{trigger_id}/rule-consents/request", response_model=RuleConsentRequested
)
async def request_routine_rule_consents(
    agent_id: UUID, trigger_id: UUID, ctx: Auth, service: RuleConsentRequestSvc
) -> Any:
    """Ask those who decide approvals to let this routine's tools run without asking.

    For somebody who may read this list and not consent, in a console session. Everybody
    with `approvals:decide` who can open the agent gets a notice, once a day for the same
    list. When there is nothing to ask for, or nobody to ask, the 400 says why in `reason`:
    `one_shot`, `can_consent`, `organization`, `nothing_to_ask` or `nobody`.
    """
    return await service.for_routine(ctx, agent_id, trigger_id)


@router.delete(
    "/{agent_id}/triggers/{trigger_id}/rule-consents/{consent_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def revoke_routine_rule_consent(
    agent_id: UUID, trigger_id: UUID, consent_id: UUID, ctx: Auth, service: RoutineRuleConsentSvc
) -> None:
    """Make the tool ask again. The creator, or whoever may see this list, can."""
    await service.revoke(ctx, agent_id, trigger_id, consent_id)


@router.get(
    "/{agent_id}/triggers/{trigger_id}/attempts",
    response_model=TriggerAttemptList,
    dependencies=[PUBLIC],
)
async def trigger_attempts(
    agent_id: UUID,
    trigger_id: UUID,
    ctx: Auth,
    service: AgentTriggerSvc,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Blocked or failed activations before an agent run existed, newest first.

    These records carry bounded reason codes, never prompts, provider errors or
    credentials. Reading delegates to the agent's resource access checks.
    """
    return await service.attempts(ctx, agent_id, trigger_id, skip=skip, limit=limit)


@router.get(
    "/{agent_id}/triggers/{trigger_id}/filtered-event", response_model=TriggerFilteredEventRead
)
async def read_filtered_event(
    ctx: Auth, agent_id: UUID, trigger_id: UUID, service: AgentTriggerSvc
) -> Any:
    """The owner's latest filtered GitHub delivery: time, reason and author policy.

    Only verified deliveries are recorded. One snapshot replaces the previous
    one; no payload, signing secret or artificial agent run is retained.
    """
    return await service.filtered_event(ctx, agent_id, trigger_id)
