"""Letting a published workflow version use, without asking, the tools a rule asks about.

A version never changes, so a consent to it holds for exactly the steps the person saw.
The next version needs its own. It can be given with the publish request, or afterwards
on the version, by somebody who decides approvals and may not publish.

A step that asks for a person by its own settings still does. The list says which.
"""

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.agents.tool_rules import RuleTarget, ToolSource
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.workflow import Workflow, WorkflowVersion
from app.repositories import agent_repo, mcp_connection_repo, organization_tool_rule_repo
from app.repositories import workflow as workflow_repo
from app.schemas.tool_rules import (
    RuleConsentCreate,
    RuledWorkflowStep,
    WorkflowRuleConsents,
    WorkflowRuledTool,
    WorkflowStepName,
)
from app.services.access import WORKFLOW, resolve_access
from app.services.authz import PrincipalService
from app.services.channel_actions import ChannelActionService, with_actions
from app.services.integrations import PRODUCTS
from app.services.mcp_connection import rule_source
from app.services.routine_access import account_name
from app.services.rule_consent_reviews import (
    AgentTools,
    ConsentedWork,
    OfferedTool,
    RuleConsentReviews,
    RuleReview,
    agent_tools,
)
from app.workflows._registry import get as node_definition
from app.workflows.contracts.definition import NodeDefinition
from app.workflows.graph.model import NodeInstance, WorkflowGraph
from app.workflows.python_actions import PYTHON_ACTIONS, PythonActionsConfig

if TYPE_CHECKING:
    from app.workflows.nodes.agent_run._handler import AgentRunConfig
    from app.workflows.nodes.mcp_call._handler import McpCallConfig

type _ToolKey = tuple[RuleTarget, UUID | None]

_PICKS = frozenset({"agent.run", "mcp.call"})
"""The steps whose settings say which tool or agent they run."""


class _Call(NamedTuple):
    """Something one step runs: itself, or one action a Python step calls.

    Attributes:
        config: Which tool or agent it is. `None` for a step that needs no telling, and for
            an action whose settings the script supplies.
    """

    node: NodeInstance
    definition: NodeDefinition
    config: BaseModel | None


class GraphTools(NamedTuple):
    """The tools a graph's steps call, and which steps call each.

    Attributes:
        open_steps: The steps whose script picks a tool or an agent when it runs.
        unlisted: The accounts whose tools nobody knows.
    """

    offered: list[OfferedTool]
    steps: dict[_ToolKey, list[RuledWorkflowStep]]
    open_steps: list[WorkflowStepName]
    unlisted: dict[UUID, ToolSource]
    follows_published_agent: bool


class WorkflowRuleConsentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def review_draft(
        self, ctx: AuthContext, workflow: Workflow, graph: WorkflowGraph
    ) -> WorkflowRuleConsents:
        """What a rule covers in a valid draft, for whoever is about to publish it."""
        shown, _review = await self._reviewed(
            ctx, graph, publisher_id=ctx.subject_id, state=_draft_state(workflow), version=None
        )
        return shown

    async def give_on_publish(
        self,
        ctx: AuthContext,
        workflow: Workflow,
        version: WorkflowVersion,
        graph: WorkflowGraph,
        data: RuleConsentCreate,
    ) -> None:
        """Give the consents that came with a publish, out of the draft's list.

        Raises:
            AuthorizationError: The caller may not waive approvals here.
            ConflictError: The rules, the draft, its tools or their servers changed since
                they were read.
            BadRequestError: A tool is not in the list, or its rule asks every time or refuses.
        """
        reviews = RuleConsentReviews(self.db, ctx)
        await reviews.require_consenter()
        await organization_tool_rule_repo.lock_for_org(self.db, ctx.organization_id)
        _shown, review = await self._reviewed(
            ctx, graph, publisher_id=ctx.subject_id, state=_draft_state(workflow), version=None
        )
        await reviews.give(version_work(version), review, [], data)

    async def review(
        self, ctx: AuthContext, workflow_id: UUID, version_id: UUID
    ) -> WorkflowRuleConsents:
        """What a rule covers in a published version, with the consents given for it."""
        shown, _review = await self._version_reviewed(
            ctx, await self._version(ctx, workflow_id, version_id)
        )
        return shown

    async def reviewed(
        self, ctx: AuthContext, workflow_id: UUID, version_id: UUID
    ) -> tuple[WorkflowVersion, RuleReview]:
        """The version and its list, for whoever asks somebody else to consent."""
        version = await self._version(ctx, workflow_id, version_id)
        return version, (await self._version_reviewed(ctx, version))[1]

    async def give(
        self, ctx: AuthContext, workflow_id: UUID, version_id: UUID, data: RuleConsentCreate
    ) -> WorkflowRuleConsents:
        """Let the named tools run in this version without asking, as the caller saw them.

        Raises:
            AuthorizationError: The caller may not waive approvals here.
            ConflictError: The rules, the version's tools or their servers changed since
                they were read.
            BadRequestError: A tool is not in the list, or its rule asks every time or refuses.
        """
        version = await self._version(ctx, workflow_id, version_id)
        reviews = RuleConsentReviews(self.db, ctx)
        await reviews.require_consenter()
        await organization_tool_rule_repo.lock_for_org(self.db, ctx.organization_id)
        _shown, review = await self._version_reviewed(ctx, version)
        given = await organization_tool_rule_repo.workflow_consents(
            self.db, version.id, organization_id=ctx.organization_id
        )
        await reviews.give(version_work(version), review, given, data)
        return (await self._version_reviewed(ctx, version))[0]

    async def revoke(
        self, ctx: AuthContext, workflow_id: UUID, version_id: UUID, consent_id: UUID
    ) -> None:
        """Take a consent back. A run already going asks again on its next call."""
        version = await self._version(ctx, workflow_id, version_id)
        given = await organization_tool_rule_repo.workflow_consents(
            self.db, version.id, organization_id=ctx.organization_id
        )
        await RuleConsentReviews(self.db, ctx).revoke(version_work(version), given, consent_id)

    async def _version(
        self, ctx: AuthContext, workflow_id: UUID, version_id: UUID
    ) -> WorkflowVersion:
        """The version, for whoever may edit its workflow, decides approvals or writes rules.

        Raises:
            NotFoundError: The caller may not see the workflow, or it has no such version.
            AuthorizationError: They may see it and nothing more.
        """
        workflow = await workflow_repo.get(
            self.db, workflow_id, organization_id=ctx.organization_id
        )
        if workflow is None or not await resolve_access(
            self.db, ctx, workflow, Perm.WORKFLOWS_VIEW, resource_type=WORKFLOW
        ):
            raise NotFoundError(message="Workflow not found", details={"workflow_id": workflow_id})
        if not (
            PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)
            or PrincipalService.holds(ctx, Perm.TOOL_RULES_MANAGE)
            or await resolve_access(
                self.db, ctx, workflow, Perm.WORKFLOWS_EDIT, resource_type=WORKFLOW
            )
        ):
            raise AuthorizationError(
                message="Only an editor of the workflow or somebody who decides approvals can see its consents"
            )
        version = await workflow_repo.get_version(
            self.db, version_id, organization_id=ctx.organization_id
        )
        if version is None or version.workflow_id != workflow.id:
            raise NotFoundError(
                message="Workflow version not found", details={"version_id": version_id}
            )
        return version

    async def _version_reviewed(
        self, ctx: AuthContext, version: WorkflowVersion
    ) -> tuple[WorkflowRuleConsents, RuleReview]:
        return await self._reviewed(
            ctx,
            WorkflowGraph.model_validate(version.graph),
            publisher_id=version.published_by_user_id,
            state=str(version.id),
            version=version,
        )

    async def _reviewed(
        self,
        ctx: AuthContext,
        graph: WorkflowGraph,
        *,
        publisher_id: UUID | None,
        state: str,
        version: WorkflowVersion | None,
    ) -> tuple[WorkflowRuleConsents, RuleReview]:
        found = await self.tools_of(ctx, graph, publisher_id=publisher_id)
        review = await RuleConsentReviews(self.db, ctx).review(
            found.offered,
            []
            if version is None
            else await organization_tool_rule_repo.workflow_consents(
                self.db, version.id, organization_id=ctx.organization_id
            ),
            state=state,
            shows_account=lambda tool: not tool.personal or publisher_id == ctx.subject_id,
        )
        return WorkflowRuleConsents(
            items=[
                WorkflowRuledTool(
                    **item.model_dump(),
                    steps=[] if tool is None else found.steps[tool.target, tool.connection_id],
                )
                for item, tool in review.rows
            ],
            total=len(review.rows),
            review_token=review.token,
            can_consent=review.blocked is None,
            consent_blocked_reason=review.blocked,
            follows_published_agent=found.follows_published_agent,
            unlisted_accounts=len(found.unlisted),
            open_steps=found.open_steps,
        ), review

    async def tools_of(
        self, ctx: AuthContext, graph: WorkflowGraph, *, publisher_id: UUID | None
    ) -> GraphTools:
        """The tools the graph's steps call, their agents' included, as the publisher's run.

        A step that this deployment cannot read calls nothing: a run fails when it gets
        there, after the calls of the steps before it.

        A run somebody else starts by hand acts as them. A tool of an account of their own
        is not in this list, and asks.
        """
        # Imported here: the steps' handlers load the agent runtime.
        from app.workflows.nodes.agent_run._handler import AgentRunConfig
        from app.workflows.nodes.mcp_call._handler import McpCallConfig

        offered: list[OfferedTool] = []
        asking: dict[_ToolKey, dict[UUID, tuple[NodeInstance, bool]]] = {}
        unlisted: dict[UUID, ToolSource] = {}
        picking: dict[UUID, WorkflowStepName] = {}
        follows = False

        def offer(node: NodeInstance, tool: OfferedTool) -> None:
            offered.append(tool)
            steps = asking.setdefault((tool.target, tool.connection_id), {})
            _node, asks = steps.get(node.id, (node, False))
            steps[node.id] = (node, asks or tool.asks)

        publisher = (
            None
            if publisher_id is None
            else await PrincipalService(self.db).for_deferred_member(
                organization_id=ctx.organization_id, user_id=publisher_id
            )
        )
        for call in _calls(graph):
            if isinstance(call.config, AgentRunConfig):
                follows = follows or (
                    call.config.agent is not None and call.config.agent.follow_live
                )
                reached = await self._agent_tools(ctx, publisher, call.config)
                unlisted |= reached.unlisted
                for tool in reached.tools:
                    offer(call.node, tool)
            elif isinstance(call.config, McpCallConfig):
                tool = await self._mcp_tool(ctx, call.config)
                if tool is not None:
                    offer(call.node, tool)
            elif call.definition.id in _PICKS:
                picking[call.node.id] = WorkflowStepName(
                    node_id=call.node.id, name=_name(call.node)
                )
            elif (native := _native_tool(call.definition.id)) is not None:
                offer(call.node, native)
        return GraphTools(
            offered,
            {
                key: [
                    RuledWorkflowStep(node_id=node.id, name=_name(node), asks_anyway=asks)
                    for node, asks in steps.values()
                ]
                for key, steps in asking.items()
            },
            [*picking.values()],
            unlisted,
            follows,
        )

    async def _agent_tools(
        self, ctx: AuthContext, publisher: AuthContext | None, config: AgentRunConfig
    ) -> AgentTools:
        nothing = AgentTools([], {}, {})
        try:
            spec = await self._agent(ctx, publisher, config)
            if spec is None:
                return nothing
            return await agent_tools(
                self.db, publisher or ctx, spec, as_person=publisher is not None
            )
        except BadRequestError, ValidationError:
            return nothing

    async def _agent(
        self, ctx: AuthContext, publisher: AuthContext | None, config: AgentRunConfig
    ) -> AgentSpec | None:
        """What the step's agent runs, with the channel actions its bots grant it."""
        if config.agent is None:
            return config.inline
        version_id = config.agent.version_id
        if version_id is None:
            agent = await agent_repo.get(
                self.db, config.agent.agent_id, organization_id=ctx.organization_id
            )
            version_id = None if agent is None else agent.current_version_id
        version = (
            None
            if version_id is None
            else await agent_repo.get_version(
                self.db, version_id, organization_id=ctx.organization_id
            )
        )
        if version is None:
            return None
        spec = AgentSpec.model_validate(version.spec)
        if publisher is None:
            return spec
        return with_actions(
            spec,
            await ChannelActionService(publisher, version.agent_id).tools(self.db),
            ask_before_sending=True,
        )

    async def _mcp_tool(self, ctx: AuthContext, config: McpCallConfig) -> OfferedTool | None:
        from app.workflows.nodes.mcp_call._handler import recorded_read_only

        connection = await mcp_connection_repo.get_org_scoped_by_id(
            self.db, connection_id=config.connection_id, organization_id=ctx.organization_id
        )
        if connection is None or not connection.is_enabled:
            return None
        return OfferedTool(
            RuleTarget(rule_source(connection), config.tool),
            config.tool,
            account=account_name(connection),
            asks=config.approval == "all"
            or (config.approval == "writes" and not recorded_read_only(connection, config.tool)),
        )


def _calls(graph: WorkflowGraph) -> Iterator[_Call]:
    """What each enabled step runs, but for those that cannot be read."""
    for node in graph.nodes:
        if node.disabled:
            continue
        try:
            calls = _calls_of(node)
        except BadRequestError, ValidationError:
            continue
        yield from calls


def _calls_of(node: NodeInstance) -> list[_Call]:
    """What one step runs.

    A Python step may call every tool its author had, so only the ones its code names count.
    """
    definition = node_definition(node.definition_id, node.definition_version)
    if node.definition_id != PYTHON_ACTIONS:
        picks = definition.config_schema if definition.id in _PICKS else None
        config = None if picks is None else picks.model_validate(node.config)
        return [_Call(node, definition, config)]
    script = PythonActionsConfig.model_validate(node.config)
    return [
        _Call(node, binding.definition(), binding.binding_config())
        for alias, binding in {**script.resolved_tools, **script.actions}.items()
        if re.search(rf"\b{re.escape(alias)}\b", script.code)
    ]


def _name(node: NodeInstance) -> str:
    return node.label or node_definition(node.definition_id, node.definition_version).name


def _native_tool(definition_id: str) -> OfferedTool | None:
    """The agent's tool that a native product step is, or `None` for any other step."""
    kind, _, operation = definition_id.partition(".")
    product_id, _, operation_id = operation.partition(".")
    if kind != "integration" or product_id not in PRODUCTS:
        return None
    tool = f"{product_id}_{operation_id}"
    return OfferedTool(RuleTarget(ToolSource("capability", capability_id=product_id), tool), tool)


def _draft_state(workflow: Workflow) -> str:
    return f"{workflow.id}:{workflow.draft_revision}"


def version_work(version: WorkflowVersion) -> ConsentedWork:
    return ConsentedWork(
        audited={
            "workflow_id": str(version.workflow_id),
            "workflow_version_id": str(version.id),
        },
        workflow_version_id=version.id,
    )
