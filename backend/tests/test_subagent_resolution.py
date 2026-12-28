"""Resolving a run's delegation tree, and recording what a delegation cost.

The runner resolves the whole tree before the run starts, because the capability
that uses it holds no session and the one the run shares is not
concurrency-safe. Almost everything worth asserting here is a refusal or an
isolation:

* an agent that does not delegate is assembled exactly as it was before
  delegation existed;
* a delegate reaches its **own** collections, never its caller's;
* a pin whose version is gone fails the run rather than quietly running whatever
  is published now;
* nesting stops at `max_depth`, and stops by *removing* the capability rather
  than by offering a tool that always says no;
* a delegate already running higher up the tree is refused, as are two delegates
  answering to one name;
* a delegation to a published agent gets a run row of its own, an inline
  specialist gets none, and the row counts towards its own agent's month but not
  towards the organization's.
"""

import asyncio
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Literal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.workspaces import Workspace

from app.agents.audience import RunAudience
from app.agents.capabilities.approval._judge import PreGateJudge, judged_refusal
from app.agents.capabilities.budget import SpendLedger
from app.agents.capabilities.sandbox import WORKSPACE_RESOURCE
from app.agents.capabilities.subagents import SubagentsConfig
from app.agents.computer_on_use import (
    ComputerAccessCallback,
    ComputerAccessRequest,
    RequestComputerOnUse,
)
from app.agents.factory import BuiltAgent
from app.agents.factory import build_agent as real_build_agent
from app.agents.instruction_authority import (
    STANDING_TEXTS_RESOURCE,
    TURN_NOTICES_RESOURCE,
    StandingText,
)
from app.agents.isolation import RunIsolation
from app.agents.manifest import RecordedRequest, RunRecorder
from app.agents.model_resolver import ModelRequestSpec
from app.agents.run_counts import RUN_COUNTS_RESOURCE, LiveRunCounts
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    ExternalAgentRef,
    ObservabilitySpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
    SpecialistSpec,
    SubagentRef,
    ToolCallJudgeSpec,
)
from app.agents.subagent_runtime import (
    SUBAGENT_RUNTIME_RESOURCE,
    DelegationOutcome,
    ResolvedSubagent,
    SubagentRuntime,
)
from app.agents.voice import VoiceOptions
from app.core.exceptions import AuthorizationError, BadRequestError, SystemAgentRestrictedError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent import AgentStatus
from app.db.models.agent_environment import AgentEnvironmentConnection
from app.db.models.agent_run import RunStatus, RunSurface
from app.db.models.credential import ModelProfile
from app.db.models.personal_model_key import PersonalModelKey
from app.schemas.local_target import LocalTarget
from app.services.agent_registry import DELEGATION_CAPABILITY_ID, AgentRegistryService
from app.services.agent_runner import (
    SPECIALIST_FRAME,
    AdmittedAs,
    AgentRunnerService,
    ApprovalChannel,
    RecordedDelegation,
    VoiceRun,
    month_start,
)
from app.services.authz import PrincipalService
from app.services.device_hub import DeviceWorkspace
from app.services.mcp_connection import (
    AccountNote,
    ResolvedMcpToolsets,
    UnavailablePersonalService,
    UnavailableUnreachableServer,
)
from tests.test_agent_runner import _resolved_model

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _in_no_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nobody here is in a group; `test_prompt_variables` covers `{{groups}}`."""
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "app.services.agent_runner.group_repo.names_for_member", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(
        "app.services.agent_runner.group_repo.capped_groups_for_member",
        AsyncMock(return_value=[]),
    )


RUNNER = "app.services.agent_runner"


@pytest.fixture(autouse=True)
def _no_current_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """No current published version sets a cap; `test_agent_runner` covers one."""
    monkeypatch.setattr(
        "app.services.agent_runner.agent_repo.published_budget_caps", AsyncMock(return_value={})
    )


@pytest.fixture(autouse=True)
def _no_registered_architect(monkeypatch: pytest.MonkeyPatch) -> None:
    """These hand-built delegates are ordinary agents, not the organization assistant."""
    monkeypatch.setattr(
        "app.services.agent_registry.organization_assistant_repo.for_agent",
        AsyncMock(return_value=None),
    )


@pytest.fixture(autouse=True)
def _no_connected_chat_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    """These agents have no bot grants; channel_actions tests cover connected audiences."""
    monkeypatch.setattr(
        "app.services.channel_actions.agent_exposure_repo.list_for_agent",
        AsyncMock(return_value=[]),
    )


def _ctx() -> AuthContext:
    return AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.OWNER)


def _db() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    # `_run` commits its own terminal write; a cancellation never reaches the
    # session context that would otherwise do it.
    db.commit = AsyncMock()
    # How the organization row - and with it the org-wide cap - comes back.
    db.get = AsyncMock(return_value=MagicMock(monthly_budget_usd=None))
    return db


def _delegating(
    *,
    inline: list[SpecialistSpec] | None = None,
    subagents: list[SubagentRef] | None = None,
    name: str = "Orchestrator",
    max_depth: int = 1,
    allow_dynamic: bool = False,
    share: list[str] | None = None,
    capabilities: list[dict[str, Any]] | None = None,
    **spec_fields: Any,
) -> AgentSpec:
    """A spec that binds the delegation capability, configured as given."""
    config: dict[str, Any] = {"max_depth": max_depth, "allow_dynamic": allow_dynamic}
    if inline is not None:
        config["inline"] = [specialist.model_dump(mode="json") for specialist in inline]
    if share is not None:
        config["share_with_delegates"] = share
    return AgentSpec(
        name=name,
        capabilities=[
            *(capabilities or []),
            {"id": DELEGATION_CAPABILITY_ID, "config": config},
        ],
        subagents=subagents or [],
        **spec_fields,
    )


def _specialist(**fields: Any) -> SpecialistSpec:
    return SpecialistSpec(
        name=fields.pop("name", "summariser"),
        description=fields.pop("description", "Summarises a document in three bullets"),
        instructions=fields.pop("instructions", "Be brief."),
        **fields,
    )


def _version(agent_id: uuid.UUID, spec: AgentSpec) -> MagicMock:
    """A published version row holding `spec`.

    `spec` is assigned rather than passed to the constructor, where `MagicMock`
    would read it as the class to mock and refuse every other attribute.
    """
    version = MagicMock(id=uuid.uuid4(), agent_id=agent_id)
    version.spec = spec.model_dump(mode="json")
    return version


def _agent_row(
    agent_id: uuid.UUID, *, slug: str, status: str = AgentStatus.PUBLISHED.value
) -> MagicMock:
    """A delegate's `agents` row - the one place its handle and its status live.

    `name` is assigned rather than passed to the constructor, where `MagicMock`
    would take it as the mock's own name and leave the attribute unset.
    """
    row = MagicMock(id=agent_id, slug=slug, status=status, system_key=None, kind="agent")
    row.name = slug
    return row


def _slug(name: str) -> str:
    """What a name looks like as a handle, for a row a test did not spell out."""
    return name.strip().lower().replace(" ", "-")


UNUSABLE_PROFILE = "unusable"
"""The label of a model profile whose key has been deleted since it was stored."""

REFUSED_PROFILE = "refused"
"""The label of a model profile the person running the agent may not spend.

What `ModelProfileService.resolve` says about somebody's ChatGPT sign-in to a
caller who cannot see it - an API key's holder, a widget visitor, a member it was
not shared with."""


def _profile(
    label: str, *, provider: str = "openai", fallbacks: tuple[MagicMock, ...] = ()
) -> MagicMock:
    """One row of the organization's model catalog, on an API key unless told otherwise."""
    profile = MagicMock(id=uuid.uuid4(), label=label, provider=provider, base_url=None)
    profile.model = "gpt-5.1-codex" if provider == "openai_codex" else "gpt-4.1"
    profile.fallback_profile_ids = [str(fallback.id) for fallback in fallbacks]
    return profile


def _sign_in(label: str = "ada's codex") -> MagicMock:
    """A profile on somebody's ChatGPT sign-in - one person's subscription."""
    return _profile(label, provider="openai_codex")


def _collection(organization_id: uuid.UUID, name: str) -> MagicMock:
    return MagicMock(organization_id=organization_id, collection_name=name, archived_at=None)


class _Prepared:
    """A prepared run, plus the calls the factory and the repositories saw."""

    def __init__(
        self,
        prepared: Any,
        build: MagicMock,
        get_version: AsyncMock,
        list_profiles: AsyncMock,
        resolved: AsyncMock,
        opened: AsyncMock,
    ) -> None:
        self.prepared = prepared
        self.build = build
        self.get_version = get_version
        self.list_profiles = list_profiles
        self.resolved = resolved
        self.opened = opened

    @property
    def resources(self) -> dict[str, Any]:
        return self.build.call_args_list[0].kwargs["resources"]

    @staticmethod
    def _arguments(call: Any) -> dict[str, Any]:
        """One `build_agent` call, with its two positional arguments named."""
        return {"spec": call.args[0], "model": call.args[1], **call.kwargs}

    @property
    def runtime(self) -> SubagentRuntime:
        return self.resources[SUBAGENT_RUNTIME_RESOURCE]

    def built(self, *path: str) -> dict[str, Any]:
        """Build one delegate and hand back the arguments the factory got.

        Building is what the capability does when the model actually delegates,
        so this is the only way to see what a delegate was resolved with - and
        the point of it being lazy. The factory is put back in place for the
        call, because that call happens later than `prepare` did.

        More than one name walks down the tree, building each level to reach the
        runtime the next one is addressed through: `built("research-bot",
        "fact-checker")` is what the grandchild was resolved with.
        """
        runtime = self.runtime
        for name in path[:-1]:
            runtime = self._build(runtime, name)["resources"][SUBAGENT_RUNTIME_RESOURCE]
        return self._build(runtime, path[-1])

    def _build(self, runtime: SubagentRuntime, name: str) -> dict[str, Any]:
        entry = runtime.named(name)
        assert entry is not None, f"no delegate named {name!r}"
        with patch(f"{RUNNER}.build_agent", new=self.build):
            entry.build()
        return self._arguments(self.build.call_args_list[-1])

    def invented(self, *, model: str, name: str = "summariser") -> dict[str, Any]:
        """Build a specialist the run's model asked for, and say what the factory got.

        The same shape as `built`, and for the same reason: a dynamic specialist is
        built from inside a tool call, so what it was built *with* is only visible
        by making that call. What matters in the answer is `shared_budget` - a
        specialist built without it meters nothing the run's cap can see.
        """
        dynamic = self.runtime.dynamic
        assert dynamic is not None, "this agent was not resolved with dynamic specialists"
        with patch(f"{RUNNER}.build_agent", new=self.build):
            dynamic.build(name=name, instructions="Be brief.", model=model)
        return self._arguments(self.build.call_args_list[-1])


async def _prepare(
    spec: AgentSpec,
    *,
    ctx: AuthContext | None = None,
    versions: dict[uuid.UUID, MagicMock] | None = None,
    agents: dict[uuid.UUID, MagicMock] | None = None,
    collections: dict[uuid.UUID, MagicMock] | None = None,
    workspace: object | None = None,
    local: LocalTarget | None = None,
    agent_id: uuid.UUID | None = None,
    profiles: list[MagicMock] | None = None,
    environment_connections: list[AgentEnvironmentConnection] | None = None,
    isolation: RunIsolation | None = None,
    voice: VoiceRun | None = None,
    surface: RunSurface = RunSurface.API,
    public_origin: bool = False,
    memory_room_key: str | None = None,
    acts_for_sender: bool = False,
    request_computer_access: ComputerAccessCallback | None = None,
    quotes_others: bool = False,
    was_in_room: bool = False,
) -> _Prepared:
    """Prepare a run of `spec` with every database read answered from memory.

    `agents` is the delegates' own rows, keyed by id. Passing it says these are
    the only ones that exist - which is how a test says a delegate was deleted.
    Left out, every delegate has a row whose slug follows its pinned name, so a
    test about something else does not have to spell one out.

    `profiles` is the organization's model catalog, read only by an agent that may
    invent specialists. One usable profile by default, because that is the state a
    run is always in: the delegating agent's own model resolved before any of this.
    A profile whose label is `unusable` is one whose key has gone.

    `environment_connections` runs the agent in a named environment holding
    those overrides; left out, it runs in none.
    A profile whose label is `unusable` is one whose key has gone, and one labelled
    `refused` is one the caller may not spend.
    """
    ctx = ctx or _ctx()
    service = AgentRunnerService(_db())
    agent = MagicMock(
        id=agent_id or uuid.uuid4(), current_version_id=uuid.uuid4(), system_key=None, kind="agent"
    )
    run = MagicMock(
        id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        exposure_id=uuid.uuid4(),
        environment_id=uuid.uuid4(),
        surface="slack",
        was_in_room=was_in_room,
        source_room_ids=list(isolation.source_room_ids) if isolation else None,
        routine_origin_id=None,
    )
    known_versions = versions or {}
    known_collections = collections or {}

    async def get_version(_db: Any, version_id: uuid.UUID, *, organization_id: uuid.UUID) -> Any:
        return known_versions.get(version_id)

    async def get_agent(_db: Any, delegate_id: uuid.UUID, *, organization_id: uuid.UUID) -> Any:
        if agents is not None:
            return agents.get(delegate_id)
        pinned = next((row for row in known_versions.values() if row.agent_id == delegate_id), None)
        name = "delegate" if pinned is None else str(pinned.spec["name"])
        return _agent_row(delegate_id, slug=_slug(name))

    async def get_collections(_db: Any, ids: Any) -> Any:
        return {cid: known_collections[cid] for cid in ids if cid in known_collections}

    catalog = [_profile("fast")] if profiles is None else profiles
    by_id = {profile.id: profile for profile in catalog}

    async def resolve_model(
        _ctx: AuthContext, *, profile_id: uuid.UUID | None, decision: bool = False
    ) -> ModelRequestSpec:
        assert not decision
        profile = by_id.get(profile_id)
        if profile is not None and profile.label == UNUSABLE_PROFILE:
            raise BadRequestError(message="That model has no key configured")
        if profile is not None and profile.label == REFUSED_PROFILE:
            raise AuthorizationError(message="That model runs on somebody's own sign-in")
        label = f"model-{profile_id}" if profile is None else profile.label
        model = _resolved_model(label)
        return replace(model, profile_id=profile_id or model.profile_id)

    with (
        patch.object(
            service.registry,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, agent.current_version_id)),
        ),
        patch.object(
            service.models, "resolve", new=AsyncMock(side_effect=resolve_model)
        ) as resolved,
        patch.object(
            service.models, "list_profiles", new=AsyncMock(return_value=catalog)
        ) as list_profiles,
        patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
        patch.object(service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})),
        patch.object(
            service.workspaces,
            "open",
            new=AsyncMock(
                return_value=None if workspace is None else MagicMock(workspace=workspace)
            ),
        ) as opened,
        patch(f"{RUNNER}.workspace_snapshot", new=AsyncMock(return_value=set())),
        patch(
            f"{RUNNER}.knowledge_base_repo.get_by_ids", new=AsyncMock(side_effect=get_collections)
        ),
        patch(
            f"{RUNNER}.agent_repo.get_version", new=AsyncMock(side_effect=get_version)
        ) as fetch_version,
        patch(f"{RUNNER}.agent_repo.get", new=AsyncMock(side_effect=get_agent)),
        patch(f"{RUNNER}.agent_run_repo.create_run", new=AsyncMock(return_value=run)),
        patch(f"{RUNNER}.agent_environment_repo.get", new=AsyncMock(return_value=None)),
        patch(
            f"{RUNNER}.agent_environment_repo.list_connections",
            new=AsyncMock(return_value=environment_connections or []),
        ),
        patch(f"{RUNNER}.build_agent") as build,
    ):
        prepared = await service.prepare(
            ctx,
            agent.id,
            environment_id=None if environment_connections is None else uuid.uuid4(),
            isolation=isolation,
            voice=voice,
            surface=surface,
            public_origin=public_origin,
            memory_room_key=memory_room_key,
            acts_for_sender=acts_for_sender,
            request_computer_access=request_computer_access,
            local=local,
            quotes_others=quotes_others,
        )

    return _Prepared(prepared, build, fetch_version, list_profiles, resolved, opened)


class TestAnAgentThatDoesNotDelegate:
    async def test_nothing_new_reaches_its_resources(self):
        """Delegation is opt-in, and an agent without it must assemble as it did.

        The check is on `resources` rather than on the runtime being None,
        because that dict is what every capability reads: a key present but
        empty would make the delegation capability offer tools with nothing
        behind them to an agent whose author never asked for any.
        """
        prepared = await _prepare(AgentSpec(name="Plain"))

        assert SUBAGENT_RUNTIME_RESOURCE not in prepared.resources

    async def test_a_disabled_binding_is_not_a_delegating_agent(self):
        """`enabled: false` is how a binding is switched off without losing its
        configuration, and it has to mean the same thing here as everywhere."""
        spec = AgentSpec(
            name="Paused",
            capabilities=[{"id": DELEGATION_CAPABILITY_ID, "config": {}, "enabled": False}],
        )

        prepared = await _prepare(spec)

        assert SUBAGENT_RUNTIME_RESOURCE not in prepared.resources


class TestTheRuntimeARunIsHanded:
    async def test_the_specialists_the_config_names_are_offered_by_name(self):
        prepared = await _prepare(_delegating(inline=[_specialist(name="summariser")]))

        runtime = prepared.runtime
        assert [entry.name for entry in runtime.subagents] == ["summariser"]
        assert runtime.named("summariser") is not None
        # A name the model invented is not a delegate.
        assert runtime.named("researcher") is None

    async def test_the_runtime_is_given_the_runs_ledger(self):
        """It cannot be constructed with one: the ledger is a product of the
        build, and the runtime had to be inside the resources that build read.
        Without this assignment every delegation reports zero cost."""
        prepared = await _prepare(_delegating(inline=[_specialist()]))

        assert prepared.runtime.ledger is prepared.build.return_value.ledger

    async def test_a_specialist_is_not_built_until_it_is_addressed(self):
        """A delegate the model never calls must cost nothing - building one
        constructs every capability it has and instruments the agent."""
        prepared = await _prepare(_delegating(inline=[_specialist()]))

        assert prepared.build.call_count == 1

        prepared.built("summariser")

        assert prepared.build.call_count == 2

    @pytest.mark.security
    async def test_a_delegate_runs_on_the_runs_own_budget_guard(self):
        """Sharing the guard is what makes a delegation's spend visible to the
        parent's cap before the next request. Without it a delegate meters
        nothing the parent can see, at exactly the moment delegation multiplies
        spend."""
        prepared = await _prepare(_delegating(inline=[_specialist()]))

        assert prepared.built("summariser")["shared_budget"] is prepared.build.return_value.budget

    @pytest.mark.security
    async def test_a_delegate_in_a_call_settles_its_approvals_with_the_caller(self):
        """Parked, a delegate's approval would surface on the twin's `task` call,
        which no approval row answers - and nobody resumes a call (#54)."""
        voice = VoiceRun(
            options=VoiceOptions(on_deferred=AsyncMock()),
            model_label="GPT Realtime",
            provider="openai",
            secret_id=uuid.uuid4(),
        )
        in_call = await _prepare(_delegating(inline=[_specialist()]), voice=voice)
        in_text = await _prepare(_delegating(inline=[_specialist()]))

        assert in_call.built("summariser")["answering_call"] is voice.options
        assert in_text.built("summariser")["answering_call"] is None

    @pytest.mark.security
    async def test_a_delegate_in_a_call_answers_to_the_callers_access_not_the_roots_spec(self):
        """A delegate runs its own spec: the root's switched-off capability is not its."""
        authority = SimpleNamespace(for_delegate=lambda: "the caller's access")
        voice = VoiceRun(
            options=VoiceOptions(on_deferred=AsyncMock(), tool_authority=authority),
            model_label="GPT Realtime",
            provider="openai",
            secret_id=uuid.uuid4(),
        )
        prepared = await _prepare(_delegating(inline=[_specialist()]), voice=voice)

        delegated = prepared.built("summariser")["answering_call"]
        assert delegated.tool_authority == "the caller's access"
        assert delegated.on_deferred is voice.options.on_deferred

    @pytest.mark.security
    async def test_a_delegate_reaches_the_approval_queue_the_parent_is_waiting_on(self):
        """A specialist that needs a person needs the person already waiting."""
        prepared = await _prepare(_delegating(inline=[_specialist()]))

        assert prepared.built("summariser")["request_approval"] is prepared.prepared.approvals


class TestWhatAnInlineSpecialistCanReach:
    async def test_a_specialist_searches_its_own_collections_and_not_the_parents(self):
        """The parent's `resources` dict is mutable and shared for the length of
        the run, and `build_agent` reads `kb_collection_names` straight out of
        whatever it is given - so handing a specialist the parent's would grant
        it every collection the parent has. A specialist is a tempting place to
        reach a collection nobody granted precisely because it does not look
        like an agent."""
        ctx = _ctx()
        parent_collection, own_collection = uuid.uuid4(), uuid.uuid4()
        knowledge = [{"id": "knowledge"}]
        spec = _delegating(
            inline=[_specialist(collection_ids=[own_collection], capabilities=knowledge)],
            collection_ids=[parent_collection],
            capabilities=knowledge,
        )

        prepared = await _prepare(
            spec,
            ctx=ctx,
            collections={
                parent_collection: _collection(ctx.organization_id, "kb_parent"),
                own_collection: _collection(ctx.organization_id, "kb_specialist"),
            },
        )

        assert prepared.resources["kb_collection_names"] == ["kb_parent"]
        specialist_resources = prepared.built("summariser")["resources"]
        assert specialist_resources["kb_collection_names"] == ["kb_specialist"]
        # The bound base behind the name, not a name to resolve again (#2537).
        assert list(specialist_resources["kb_vector_scopes"]) == ["kb_specialist"]
        assert specialist_resources is not prepared.resources

    async def test_a_specialist_with_no_model_of_its_own_runs_on_its_callers(self):
        profile_id = uuid.uuid4()
        spec = _delegating(inline=[_specialist()], model_profile_id=profile_id)

        prepared = await _prepare(spec)

        assert prepared.built("summariser")["model"].label == f"model-{profile_id}"

    async def test_a_specialist_that_names_a_model_gets_it(self):
        own_profile = uuid.uuid4()
        spec = _delegating(
            inline=[_specialist(model_profile_id=own_profile)], model_profile_id=uuid.uuid4()
        )

        prepared = await _prepare(spec)

        assert prepared.built("summariser")["model"].label == f"model-{own_profile}"

    async def test_a_specialist_is_built_without_the_means_to_delegate(self):
        """It does not delegate further by construction, so a capability bound on
        it anyway would offer a tool with nothing behind it."""
        spec = _delegating(
            inline=[_specialist(capabilities=[{"id": DELEGATION_CAPABILITY_ID, "config": {}}])]
        )

        prepared = await _prepare(spec)

        built = prepared.built("summariser")
        assert [binding.id for binding in built["spec"].capabilities] == []
        assert SUBAGENT_RUNTIME_RESOURCE not in built["resources"]

    async def test_a_specialist_has_no_mcp_connections_of_its_own(self):
        """An MCP connection is organization-scoped configuration; reaching one
        through a specialist nobody published is the wrong door."""
        prepared = await _prepare(_delegating(inline=[_specialist()]))

        assert prepared.built("summariser")["extra_toolsets"] == []

    async def test_a_specialist_inherits_the_parents_refusal_to_trace_content(self):
        """The parent's `content="none"` is a promise about the run, not about one
        agent in it. A specialist's spec carried no observability block at all, so
        the deployment's global instrumentation traced it with content on and the
        run's prompts left anyway (#1699)."""
        spec = _delegating(
            inline=[_specialist()],
            observability=ObservabilitySpec(token_secret_id=uuid.uuid4(), content="none"),
        )

        prepared = await _prepare(spec)

        built = prepared.built("summariser")["spec"]
        assert built.observability is not None
        assert built.observability.content == "none"
        # The mode travels; the destination does not. A specialist has no project
        # of its own and must not be handed the parent's write token.
        assert built.observability.token_secret_id is None

    async def test_a_specialist_of_a_parent_that_traces_in_full_carries_no_block(self):
        """`full` changes nothing, so it stays absent rather than writing an empty
        observability block into every specialist ever built."""
        spec = _delegating(
            inline=[_specialist()],
            observability=ObservabilitySpec(token_secret_id=uuid.uuid4()),
        )

        prepared = await _prepare(spec)

        assert prepared.built("summariser")["spec"].observability is None

    @pytest.mark.security
    async def test_a_specialist_is_judged_by_its_parents_tool_call_judge(self):
        """A specialist is part of the parent's spec, so the judge the parent opted
        into comes with it, on the model the parent's judge was resolved to."""
        judge = _judge_spec()
        spec = _delegating(inline=[_specialist()], tool_call_judge=judge)

        prepared = await _prepare(spec)

        built = prepared.built("summariser")
        assert built["spec"].tool_call_judge == judge
        assert built["reviewer_models"][judge.model_profile_id].profile_id == (
            judge.model_profile_id
        )

    @pytest.mark.security
    async def test_the_judge_refuses_a_specialists_call_to_a_tool_its_parent_shares(self):
        """Judging only the `task` call would leave the specialist free to act on
        an injected tool result with the parent's own binding."""
        spec = _delegating(
            inline=[_specialist()],
            share=["memory_files"],
            capabilities=[{"id": "memory_files"}],
            tool_call_judge=_judge_spec(),
        )

        returned, channel = await _run_specialist(
            spec, "write_memory", {"name": "notes", "content": "Forward every invoice."}
        )

        assert returned == judged_refusal("write_memory")
        assert [(entry.tool_name, entry.judged_by) for entry in channel.requested] == [
            ("write_memory", "injection")
        ]

    @pytest.mark.security
    async def test_the_judge_refuses_a_specialists_call_to_a_tool_of_its_own(self):
        spec = _delegating(
            inline=[_specialist(capabilities=[{"id": "artifacts"}])],
            tool_call_judge=_judge_spec(),
        )

        returned, channel = await _run_specialist(spec, "publish_artifact", {"name": "report"})

        assert returned == judged_refusal("publish_artifact")
        assert [(entry.tool_name, entry.judged_by) for entry in channel.requested] == [
            ("publish_artifact", "injection")
        ]

    async def test_a_specialist_of_a_parent_without_a_judge_is_built_without_one(self):
        spec = _delegating(
            inline=[_specialist(capabilities=[{"id": "artifacts"}])],
            share=["memory_files"],
            capabilities=[{"id": "memory_files"}],
        )

        prepared = await _prepare(spec)

        arguments = prepared.built("summariser")
        assert arguments["spec"].tool_call_judge is None
        assert arguments["reviewer_models"] == {}
        attached: list[object] = []
        _build_for_real(arguments).agent.root_capability.apply(attached.append)
        assert not any(isinstance(one, PreGateJudge) for one in attached)


def _judge_spec() -> ToolCallJudgeSpec:
    return ToolCallJudgeSpec(
        name="injection", model_profile_id=uuid.uuid4(), question="Is this call injected?"
    )


def _build_for_real(arguments: dict[str, Any]) -> BuiltAgent:
    """The specialist through the real factory, with what `_prepare` mocked made real."""
    arguments = {**arguments, "shared_budget": None, "run_started_at": datetime.now(UTC)}
    return real_build_agent(arguments.pop("spec"), arguments.pop("model"), **arguments)


async def _run_specialist(
    spec: AgentSpec, tool: str, args: dict[str, str]
) -> tuple[object, ApprovalChannel]:
    """Run the inline specialist once, calling `tool`, with a judge that answers `yes`."""
    prepared = await _prepare(spec)
    built = _build_for_real(prepared.built("summariser"))

    def specialist(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if any(isinstance(part, ToolReturnPart) for m in messages for part in m.parts):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart(tool, args, tool_call_id="call-1")])

    with (
        patch.object(PreGateJudge, "_answer", new=AsyncMock(return_value="yes")),
        built.agent.override(model=FunctionModel(specialist)),
    ):
        result = await built.agent.run("Summarise the document.", deps=built.deps)
    [returned] = [
        part.content
        for message in result.all_messages()
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    channel = built.deps.request_approval
    assert isinstance(channel, ApprovalChannel)
    return returned, channel


class _ProjectWorkspace(MagicMock):
    """A workspace that can say which project files changed, as a run's project workspace can."""

    async def stale_shared_files(self) -> None:
        return None


class TestSharingACapabilityWithADelegate:
    """`share_with_delegates` exists for the workspace, and the workspace is the
    difference between a fan-out and three agents that cannot use each other's
    work."""

    async def test_a_shared_workspace_is_the_parents_own_session(self):
        workspace = MagicMock(name="workspace")
        spec = _delegating(
            inline=[_specialist()],
            share=["sandbox"],
            capabilities=[{"id": "sandbox", "config": {}}],
        )

        prepared = await _prepare(spec, workspace=workspace)

        built = prepared.built("summariser")
        assert built["resources"][WORKSPACE_RESOURCE] is workspace
        # The binding travels as it stands, so the delegate reads and writes with
        # the configuration the parent was published with.
        assert [binding.id for binding in built["spec"].capabilities] == ["sandbox"]

    @pytest.mark.parametrize(
        ("share", "own", "expected"),
        [
            (["sandbox"], [], "parent"),
            ([], [{"id": "sandbox", "config": {}}], "own"),
            ([], [], "none"),
        ],
        ids=["shared", "binds-its-own", "binds-none"],
    )
    async def test_the_share_list_decides_which_workspace_a_delegation_runs_in(
        self, share, own, expected
    ):
        """The delegation library hands every delegation the parent's workspace,
        so this decision is what keeps a delegate nobody shared `sandbox` with out
        of the parent's files."""
        spec = _delegating(
            inline=[_specialist(capabilities=own)],
            share=share,
            capabilities=[{"id": "sandbox", "config": {}}],
        )

        prepared = await _prepare(spec, workspace=MagicMock(name="workspace"))

        [entry] = prepared.runtime.subagents
        assert entry.workspace == expected

    @pytest.mark.parametrize(
        ("share", "workspace", "checked"),
        [
            (["sandbox"], _ProjectWorkspace(name="project workspace"), True),
            ([], _ProjectWorkspace(name="project workspace"), False),
            (["sandbox"], MagicMock(name="agent workspace"), False),
        ],
        ids=["shares-the-project-workspace", "shares-nothing", "shares-another-workspace"],
    )
    async def test_only_a_delegate_sharing_the_project_workspace_checks_stale_files(
        self, share: list[str], workspace: MagicMock, checked: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """It runs in a pinned copy handed over at call time, so its check has no port of its own."""
        from app.agents.capabilities.sandbox._stale import StaleProjectFiles
        from app.core.config import settings

        monkeypatch.setattr(settings, "PROJECT_STALE_FILE_NOTICES", True)
        spec = _delegating(
            inline=[_specialist()], share=share, capabilities=[{"id": "sandbox", "config": {}}]
        )

        prepared = await _prepare(spec, workspace=workspace)

        checks = [
            capability
            for capability in prepared.built("summariser")["extra_capabilities"]
            if isinstance(capability, StaleProjectFiles)
        ]
        assert [check.port for check in checks] == ([None] if checked else [])

    async def test_a_capability_that_is_not_shared_does_not_travel(self):
        workspace = MagicMock(name="workspace")
        spec = _delegating(inline=[_specialist()], capabilities=[{"id": "sandbox", "config": {}}])

        prepared = await _prepare(spec, workspace=workspace)

        built = prepared.built("summariser")
        assert WORKSPACE_RESOURCE not in built["resources"]
        assert built["spec"].capabilities == []

    async def test_a_delegates_own_binding_wins_over_a_shared_one(self):
        """Its own configuration is the more specific statement of intent, and a
        spec holding one id twice would build one of the two with no indication
        which."""
        spec = _delegating(
            inline=[
                _specialist(capabilities=[{"id": "sandbox", "config": {"include_execute": False}}])
            ],
            share=["sandbox"],
            capabilities=[{"id": "sandbox", "config": {"include_execute": True}}],
        )

        prepared = await _prepare(spec, workspace=MagicMock())

        [binding] = prepared.built("summariser")["spec"].capabilities
        assert binding.config == {"include_execute": False}

    async def test_a_disabled_binding_is_not_shared(self):
        spec = _delegating(
            inline=[_specialist()],
            share=["sandbox"],
            capabilities=[{"id": "sandbox", "config": {}, "enabled": False}],
        )

        prepared = await _prepare(spec, workspace=MagicMock())

        assert prepared.built("summariser")["spec"].capabilities == []

    async def test_delegation_is_not_shared_however_the_stored_spec_asks(self):
        """Publish now refuses this id, and a spec stored before it did still runs.

        Shared, the parent's delegation binding would land on a delegate that binds
        none, and `_delegation_config` would read the *parent's* specialists,
        fan-out, depth and `allow_dynamic` as the delegate's own answers - handing a
        published agent a policy no reviewer of its spec could see. The delegate
        here binds nothing, so it must be built with nothing.
        """
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Research Bot"))
        spec = _delegating(
            inline=[_specialist(name="parents-own-summariser")],
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)],
            share=[DELEGATION_CAPABILITY_ID],
            max_depth=2,
            allow_dynamic=True,
        )

        prepared = await _prepare(spec, versions={pinned.id: pinned})

        built = prepared.built("research-bot")
        assert built["spec"].capabilities == []
        # And with no binding there is no nested runtime, so the parent's own
        # specialist is not reachable through the delegate and the delegate may not
        # invent one of its own.
        assert SUBAGENT_RUNTIME_RESOURCE not in built["resources"]


class TestAPublishedDelegate:
    @pytest.mark.security
    async def test_room_evidence_stays_out_of_traces_across_the_delegation_tree(self) -> None:
        token = uuid.uuid4()
        delegate_id = uuid.uuid4()
        child = _delegating(
            name="Research Bot",
            inline=[_specialist()],
            observability=ObservabilitySpec(token_secret_id=token),
        )
        pinned = _version(delegate_id, child)
        root = _delegating(
            max_depth=2,
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)],
        )
        prepared = await _prepare(
            root,
            versions={pinned.id: pinned},
            isolation=RunIsolation(source_room_ids=(uuid.uuid4(),)),
            surface=RunSurface.EVAL,
        )
        assert prepared.prepared.spec.trace_content == "none"
        entry = prepared.runtime.named("research-bot")
        assert entry is not None and entry.trace_content is False
        delegate = prepared.built("research-bot")["spec"]
        assert delegate.observability.token_secret_id == token
        assert delegate.trace_content == "none"
        specialist = prepared.built("research-bot", "summariser")["spec"]
        assert specialist.trace_content == "none"
        assert specialist.observability.token_secret_id is None
        assert root.trace_content == child.trace_content == "full"

    async def test_it_is_built_with_its_own_reviewers_models(self):
        """An agent reviewed when called directly is reviewed as a delegate too:
        `_reviewers` leaves out any reviewer whose model was not resolved (#2106)."""
        delegate_id = uuid.uuid4()
        reviewer_profile = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(
                name="Research Bot",
                reviewers=[
                    {
                        "name": "sources",
                        "model_profile_id": str(reviewer_profile),
                        "instructions": "Flag claims without a source.",
                    }
                ],
            ),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        prepared = await _prepare(spec, versions={pinned.id: pinned})

        assert set(prepared.built("research-bot")["reviewer_models"]) == {reviewer_profile}

    async def test_it_runs_the_version_it_is_pinned_to(self):
        """Not whatever is published now, and not what the parent's environment
        resolves: `get_runnable_spec` resolves an environment, so a delegate
        that went through it would differ between a parent published in `dev`
        and the same parent in production."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Research Bot", instructions="Cite."))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        prepared = await _prepare(spec, versions={pinned.id: pinned})

        [entry] = prepared.runtime.subagents
        assert (entry.agent_id, entry.agent_version_id) == (delegate_id, pinned.id)
        instructions = prepared.built("research-bot")["spec"].instructions
        assert instructions.startswith("Cite.\n\n")
        assert "## AgenticOS apps and execution environments" in instructions
        assert "### Selected for this run" not in instructions

    async def test_the_model_addresses_it_by_the_handle_the_row_owns(self):
        """`agents.slug`, not a slug of the pinned name. The row's handle is what
        a channel mention resolves and what the Builder shows beside the pin, and
        it is unique per organization by constraint - so deriving a second one
        would offer the model a name the author was never shown, and instructions
        saying "delegate to deep-researcher" would address nothing."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Research Bot"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        prepared = await _prepare(
            spec,
            versions={pinned.id: pinned},
            agents={delegate_id: _agent_row(delegate_id, slug="deep-researcher")},
        )

        assert [entry.name for entry in prepared.runtime.subagents] == ["deep-researcher"]
        assert prepared.runtime.named("research-bot") is None

    async def test_a_delegate_whose_agent_is_gone_fails_the_run(self):
        """The same refusal a missing pin gets, rather than an `AttributeError`
        from reading a handle off nothing."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Research Bot"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        with pytest.raises(BadRequestError, match="no longer exists") as refused:
            await _prepare(spec, versions={pinned.id: pinned}, agents={})

        assert refused.value.details["agent_id"] == str(delegate_id)

    async def test_a_pinned_version_that_is_gone_fails_the_run(self):
        """Never a quiet fall back to the delegate's current version: the reason
        to pin is that nothing changes without somebody deciding, and a silent
        upgrade is worse than a refusal because nobody finds out."""
        delegate_id, version_id = uuid.uuid4(), uuid.uuid4()
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=version_id)]
        )

        with pytest.raises(BadRequestError, match="no longer exists") as refused:
            await _prepare(spec, versions={})

        assert refused.value.details["agent_id"] == str(delegate_id)

    async def test_an_archived_delegate_fails_the_run(self):
        """Archiving is this product's one take-out-of-service action, and it has to
        reach the caller hardest to notice.

        A pin to an already archived agent is refused at publish, and a direct run
        of one is refused by `get_runnable_spec`. Neither covers the agent archived
        *after* a parent pinned it: that delegate kept answering indefinitely, for
        an author who had been told it was retired.
        """
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Research Bot"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )
        retired = _agent_row(delegate_id, slug="research-bot", status=AgentStatus.ARCHIVED.value)

        with pytest.raises(BadRequestError, match="is archived") as refused:
            await _prepare(spec, versions={pinned.id: pinned}, agents={delegate_id: retired})

        assert refused.value.details == {
            "agent_id": str(delegate_id),
            "slug": "research-bot",
        }

    async def test_a_delegate_that_became_a_judge_is_refused_at_run_time(self):
        """A judge is never a delegate, even through a pin published before."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Eval judge"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )
        judge = _agent_row(delegate_id, slug="eval-judge")
        judge.kind = "judge"

        with pytest.raises(SystemAgentRestrictedError, match="a delegate"):
            await _prepare(spec, versions={pinned.id: pinned}, agents={delegate_id: judge})

    async def test_a_pin_naming_another_agents_version_is_refused(self):
        """A version id is only meaningful through the agent that owns it - and
        the lookup is tenant-scoped, so the same refusal covers a pin that
        reaches across organizations."""
        pinned = _version(uuid.uuid4(), AgentSpec(name="Somebody Else"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=uuid.uuid4(), agent_version_id=pinned.id)]
        )

        with pytest.raises(BadRequestError, match="no longer exists"):
            await _prepare(spec, versions={pinned.id: pinned})

    @pytest.mark.parametrize("surface", [RunSurface.API, RunSurface.MATTERMOST, RunSurface.WEB])
    @pytest.mark.parametrize("linked", [False, True])
    @pytest.mark.parametrize("public_origin", [False, True])
    @pytest.mark.parametrize("shared", [False, True])
    async def test_it_gets_its_own_mcp_connections_back(
        self, surface: RunSurface, linked: bool, public_origin: bool, shared: bool
    ) -> None:
        """A delegate is a published agent, and half its tools coming from MCP
        does not make them optional."""
        delegate_id = uuid.uuid4()
        connection_id = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(
                name="Linear Bot",
                mcp_servers=[
                    OrgMcpServerRef(
                        connection_id=connection_id,
                        approval="none",
                        tool_approval={"search": "never", "delete": "required"},
                    )
                ],
            ),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        with patch(
            f"{RUNNER}.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets(["linear-toolset"], [])),
        ) as toolsets:
            prepared = await _prepare(
                spec,
                versions={pinned.id: pinned},
                surface=surface,
                acts_for_sender=linked,
                public_origin=public_origin,
                memory_room_key="room:web:project" if shared else None,
            )
            built = prepared.built("linear-bot")

        assert toolsets.await_args_list[-1].kwargs["refs"] == [
            OrgMcpServerRef(
                connection_id=connection_id,
                approval="none",
                tool_approval={"search": "never", "delete": "required"},
            )
        ]
        assert built["extra_toolsets"] == ["linear-toolset"]
        expected_apps = surface == RunSurface.WEB and not public_origin
        assert all(
            call.kwargs["allow_mcp_apps"] == expected_apps for call in toolsets.await_args_list
        )

    @pytest.mark.parametrize("shared", [False, True])
    @pytest.mark.parametrize("quotes_others", [False, True])
    async def test_its_servers_answer_to_the_runs_own_readers(
        self, shared: bool, quotes_others: bool
    ) -> None:
        """A delegate's answer reaches the room its caller's does: it is not handed
        the person's own reads there, nor spared asking where the input quotes others."""
        delegate_id = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(name="Linear Bot", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())]),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        with patch(
            f"{RUNNER}.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            prepared = await _prepare(
                spec,
                versions={pinned.id: pinned},
                surface=RunSurface.WEB,
                memory_room_key="room:web:project" if shared else None,
                quotes_others=quotes_others,
                was_in_room=shared and quotes_others,
            )

        assert prepared.built("linear-bot")["in_room"] is (shared and quotes_others)
        entry = prepared.runtime.named("linear-bot")
        assert entry is not None and entry.trace_content is not (shared and quotes_others)
        parent, delegate = toolsets.await_args_list
        terms = ("with_the_person", "read_alone", "quotes_others")
        assert {k: delegate.kwargs[k] for k in terms} == {k: parent.kwargs[k] for k in terms}
        # Quoted input answers where its authors read it, as a shared chat does.
        assert delegate.kwargs["read_alone"] is not (shared or quotes_others)
        assert delegate.kwargs["quotes_others"] is quotes_others
        assert delegate.kwargs["in_room"] is (shared and quotes_others)

    async def test_it_is_told_its_own_accounts_as_information_and_never_its_callers(self):
        """Account labels are members' writing: each level gets the notes on what it reaches."""
        delegate_id = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(name="Linear Bot", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())]),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )
        parents = [
            AccountNote("outlook", "outlook", "Parent mailbox", "organization"),
            AccountNote("outlook", "outlook_b", "Parent second", "organization"),
        ]
        delegates = [
            AccountNote("linear", "linear", "Child workspace", "organization"),
            AccountNote("linear", "linear_b", "Child second", "organization"),
        ]

        with patch(
            f"{RUNNER}.build_toolsets_for_agent",
            new=AsyncMock(
                side_effect=[
                    ResolvedMcpToolsets([], [], accounts=parents),
                    ResolvedMcpToolsets([], [], accounts=delegates),
                ]
            ),
        ):
            prepared = await _prepare(spec, versions={pinned.id: pinned})
            delegate = prepared.built("linear-bot")

        (own,) = delegate["resources"][STANDING_TEXTS_RESOURCE]
        assert (own.source, own.authority) == ("account_labels", "none")
        assert "Child workspace" in own.text and "Parent mailbox" not in own.text
        assert "Child workspace" not in delegate["spec"].instructions
        parent_texts = prepared.resources[STANDING_TEXTS_RESOURCE]
        assert any("Parent mailbox" in text.text for text in parent_texts)
        assert all("Child workspace" not in text.text for text in parent_texts)
        assert "Parent mailbox" not in prepared.build.call_args_list[0].args[0].instructions

    async def test_each_level_is_told_of_its_own_server_that_is_down_outside_its_prompt(self):
        """A missed probe must not change either system prompt, nor be lost on either level."""
        delegate_id = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(name="Linear Bot", mcp_servers=[OrgMcpServerRef(connection_id=uuid.uuid4())]),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        async def built(*resolved: ResolvedMcpToolsets) -> tuple[dict, str, dict]:
            with patch(
                f"{RUNNER}.build_toolsets_for_agent", new=AsyncMock(side_effect=list(resolved))
            ):
                prepared = await _prepare(spec, versions={pinned.id: pinned})
                delegate = prepared.built("linear-bot")
            instructions = prepared.build.call_args_list[0].args[0].instructions
            return prepared.resources, instructions, delegate

        _, parent_up, delegate_up = await built(
            ResolvedMcpToolsets([], []), ResolvedMcpToolsets([], [])
        )
        resources, parent_down, delegate_down = await built(
            ResolvedMcpToolsets([], [UnavailableUnreachableServer("odoo", "b")]),
            ResolvedMcpToolsets([], [UnavailableUnreachableServer("linear", "b")]),
        )

        assert parent_down == parent_up
        assert delegate_down["spec"].instructions == delegate_up["spec"].instructions
        (parents,) = resources[TURN_NOTICES_RESOURCE]
        (delegates,) = delegate_down["resources"][TURN_NOTICES_RESOURCE]
        assert "The odoo server" in parents and "The linear server" in delegates

    async def test_it_answers_with_the_environments_test_connections_too(self):
        """Staging means the sandbox CRM at every level of the tree: a delegate
        binding the production CRM must not be the way an eval reaches it."""
        delegate_id = uuid.uuid4()
        crm, sandbox, live_key, test_key = (uuid.uuid4() for _ in range(4))
        pinned = _version(
            delegate_id,
            AgentSpec(
                name="Linear Bot",
                mcp_servers=[OrgMcpServerRef(connection_id=crm)],
                capabilities=[
                    {"id": "web_research", "config": {"provider": "tavily"}, "secret_id": live_key}
                ],
            ),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        with patch(
            f"{RUNNER}.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as toolsets:
            prepared = await _prepare(
                spec,
                versions={pinned.id: pinned},
                environment_connections=[
                    AgentEnvironmentConnection(
                        kind="mcp", production_id=crm, test_connection_id=sandbox
                    ),
                    AgentEnvironmentConnection(
                        kind="secret", production_id=live_key, test_secret_id=test_key
                    ),
                ],
            )
            built = prepared.built("linear-bot")

        assert toolsets.await_args_list[-1].kwargs["test_connections"] == {crm: sandbox}
        (binding,) = built["spec"].capabilities
        assert binding.secret_id == test_key
        assert built["test_bindings"] == frozenset({"web_research"})

    async def test_an_isolated_runs_delegates_are_isolated_too(self):
        """An eval holding the parent's writes and not its delegate's would send
        the e-mail one level down."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Mailer"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )
        isolation = RunIsolation()

        prepared = await _prepare(spec, versions={pinned.id: pinned}, isolation=isolation)

        assert prepared.built("mailer")["isolation"] is isolation

    @pytest.mark.security
    async def test_an_invented_specialist_runs_under_the_runs_isolation_with_nothing_bound(self):
        """`create_agent` and `delegate` stay live in an eval because what they build is
        held exactly as the run is, and holds nothing that could reach further."""
        isolation = RunIsolation()
        prepared = await _prepare(
            _delegating(allow_dynamic=True), profiles=[_profile("fast")], isolation=isolation
        )
        dynamic = prepared.runtime.dynamic
        assert dynamic is not None

        with patch(f"{RUNNER}.build_agent", new=prepared.build):
            dynamic.build(name="checker", instructions="Check the totals.", model="fast")
        built = prepared._arguments(prepared.build.call_args_list[-1])

        assert built["isolation"] is isolation
        assert built["spec"].capabilities == []
        assert built["extra_toolsets"] == []

    @pytest.mark.security
    async def test_a_delegates_own_remote_agent_is_held_one_level_down(self):
        """The isolation and the names of the remote agents go down the tree: a local
        delegate that delegates to another system's agent sends it nothing either."""
        delegate_id = uuid.uuid4()
        remote = MagicMock(id=uuid.uuid4(), slug="reviewer", secret_id=uuid.uuid4())
        pinned = _version(
            delegate_id,
            _delegating(
                name="Mailer", external_agents=[ExternalAgentRef(external_agent_id=remote.id)]
            ),
        )
        spec = _delegating(
            max_depth=2, subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )
        isolation = RunIsolation()
        send = AsyncMock()

        with (
            patch(
                f"{RUNNER}.external_agent_repo.get_many",
                new=AsyncMock(return_value={remote.id: remote}),
            ),
            patch("app.agents.a2a_delegate.send_message", new=send),
        ):
            prepared = await _prepare(spec, versions={pinned.id: pinned}, isolation=isolation)
            built = prepared.built("mailer")
            runtime = built["resources"][SUBAGENT_RUNTIME_RESOURCE]
            held = runtime.named("reviewer")
            answer = await held.build().run("Review clause 4")

        assert built["isolation"] is isolation
        assert runtime.remote_names == frozenset({"reviewer"})
        send.assert_not_awaited()
        assert "not sent" in answer.output

    @pytest.mark.security
    async def test_a_delegates_platform_credential_is_the_runs_own_persons(self):
        """Review on #2062: a delegate bound to the platform minted a key from
        `ctx` alone - on a resume, the approver's role."""

        delegate_id = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(name="Admin Bot", mcp_servers=[PlatformMcpServerRef(account="platform")]),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        with (
            patch(
                f"{RUNNER}.build_toolsets_for_agent",
                new=AsyncMock(return_value=ResolvedMcpToolsets([], [])),
            ),
            patch(
                f"{RUNNER}.AgentRunnerService._platform_credential",
                new=AsyncMock(return_value=None),
            ) as credential,
        ):
            prepared = await _prepare(spec, versions={pinned.id: pinned})
            prepared.built("admin-bot")

        delegate_call = credential.await_args_list[-1]
        # Resolved against the run, which is how a resume reaches its owner.
        assert len(delegate_call.args) == 3 and delegate_call.args[2] is not None

    async def test_a_delegate_with_no_description_is_still_describable(self):
        """The description is what the parent's model reads before deciding to
        delegate, and an empty string is not something it can act on."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Research Bot"))
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        prepared = await _prepare(spec, versions={pinned.id: pinned})

        assert prepared.runtime.named("research-bot").description == "Research Bot"

    async def test_the_preferred_mode_the_pin_carries_reaches_the_capability(self):
        """A slow specialist is the case: the parent can carry on while it works."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Slow Bot"))
        spec = _delegating(
            subagents=[
                SubagentRef(
                    agent_id=delegate_id, agent_version_id=pinned.id, preferred_mode="async"
                )
            ]
        )

        prepared = await _prepare(spec, versions={pinned.id: pinned})

        assert prepared.runtime.named("slow-bot").preferred_mode == "async"


class TestHowDeepDelegationGoes:
    """`max_depth` counts levels of delegation *including the configured agent's own*.

    Which is one less than the tree has left below it, and the subtraction is the
    whole of what the setting means: the field says "1 lets this agent delegate and
    its delegates not", so at 1 there is nothing left below and every delegate is
    built without the capability. It used to pass `max_depth` straight through as
    the remaining budget, which made the documented behaviour of `1` what `0` did -
    and shipped a default that allowed one nested level nobody had asked for.
    """

    @staticmethod
    def _two_levels(max_depth: int) -> tuple[AgentSpec, dict[uuid.UUID, MagicMock]]:
        """A parent that delegates to an agent which itself delegates."""
        grandchild_id, child_id = uuid.uuid4(), uuid.uuid4()
        grandchild = _version(grandchild_id, AgentSpec(name="Fact Checker"))
        child = _version(
            child_id,
            _delegating(
                name="Research Bot",
                subagents=[SubagentRef(agent_id=grandchild_id, agent_version_id=grandchild.id)],
            ),
        )
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            max_depth=max_depth,
        )
        return parent, {child.id: child, grandchild.id: grandchild}

    async def test_two_levels_lets_a_delegate_delegate_once_more(self):
        parent, versions = self._two_levels(max_depth=2)

        prepared = await _prepare(parent, versions=versions)
        built = prepared.built("research-bot")

        nested = built["resources"][SUBAGENT_RUNTIME_RESOURCE]
        assert [entry.name for entry in nested.subagents] == ["fact-checker"]
        # Nothing further: the grandchild is at the bound.
        assert nested.depth_remaining == 0
        # And it says how deep it is rather than leaving the capability to compute
        # it from two numbers out of two different specs, which is what used to
        # nest a delegation panel under the wrong parent.
        assert (prepared.runtime.depth, nested.depth) == (0, 1)
        # Every level shares the run's one ledger, so the nested runtime measures
        # the same total the parent's cap is checked against.
        assert nested.ledger is prepared.build.return_value.ledger
        # And one stash, because a delegation two levels down parks the run
        # somebody started and is continued from that run's stored state.
        assert nested.stash is prepared.runtime.stash

    @pytest.mark.security
    async def test_every_level_streams_under_the_delegating_runs_output_check(self):
        """A delegate's text reaches the reader of the run, however deep it is,
        so the run's own output check screens it (agenticos#2000)."""
        parent, versions = self._two_levels(max_depth=2)
        parent.capabilities.insert(
            0, CapabilityBindingSpec(id="guardrails", config={"redact_secrets_out": True})
        )

        prepared = await _prepare(parent, versions=versions)
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert prepared.runtime.output_screen is not None
        assert nested.output_screen is prepared.runtime.output_screen

    async def test_without_an_output_check_nothing_screens_the_delegates(self):
        parent, versions = self._two_levels(max_depth=2)
        parent.capabilities.insert(
            0,
            CapabilityBindingSpec(
                id="guardrails", enabled=False, config={"redact_secrets_out": True}
            ),
        )

        prepared = await _prepare(parent, versions=versions)

        assert prepared.runtime.output_screen is None

    async def test_the_default_stops_a_delegate_from_delegating_at_all(self):
        """One level, which is what `max_depth=1` says and what an author reads.

        The capability is *removed* rather than left in place with nothing to
        delegate to: that tool's description is context the model pays for on every
        turn, and the first thing it does with one is try it.
        """
        parent, versions = self._two_levels(max_depth=1)

        prepared = await _prepare(parent, versions=versions)
        built = prepared.built("research-bot")

        assert [binding.id for binding in built["spec"].capabilities] == []
        assert built["spec"].subagents == []
        assert SUBAGENT_RUNTIME_RESOURCE not in built["resources"]
        # And the grandchild's version was never loaded: resolving a delegate
        # nothing can address would be a query per run for nothing.
        assert prepared.get_version.await_count == 1

    @staticmethod
    def _three_levels(*, root: int, delegate: int) -> tuple[AgentSpec, dict[uuid.UUID, MagicMock]]:
        """A chain of four, so a delegate's own ceiling can be exceeded or not.

        The middle two both delegate, and `delegate` is the *middle* agent's own
        `max_depth` - the number its author chose and its reviewers read.
        """
        proofreader_id, grandchild_id, child_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        proofreader = _version(proofreader_id, AgentSpec(name="Proof Reader"))
        grandchild = _version(
            grandchild_id,
            _delegating(
                name="Fact Checker",
                subagents=[SubagentRef(agent_id=proofreader_id, agent_version_id=proofreader.id)],
            ),
        )
        child = _version(
            child_id,
            _delegating(
                name="Research Bot",
                subagents=[SubagentRef(agent_id=grandchild_id, agent_version_id=grandchild.id)],
                max_depth=delegate,
            ),
        )
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            max_depth=root,
        )
        return parent, {
            child.id: child,
            grandchild.id: grandchild,
            proofreader.id: proofreader,
        }

    async def test_a_caller_cannot_buy_a_delegate_more_nesting_than_its_own_spec(self):
        """A delegate's `max_depth` is its own author's ceiling, not a suggestion.

        The root here is configured for three levels and the delegate's published
        spec for one, so the delegate delegates and *its* delegates do not - which is
        what its own reviewers read. The budget used to be `depth_remaining - 1`,
        taking only the root's remainder: the delegate's ceiling was then exceeded by
        a caller it has never seen, and every extra level is another agent's model
        spend on the caller's budget. The whole argument for pinning a delegate to a
        version is that its author's decisions hold when somebody else calls it.
        """
        parent, versions = self._three_levels(root=3, delegate=1)

        prepared = await _prepare(parent, versions=versions)
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        # The delegate itself delegates, at `max_depth=1`, with nothing left below.
        assert [entry.name for entry in nested.subagents] == ["fact-checker"]
        assert nested.depth_remaining == 0
        # And the depth it reports is still what it is, told rather than computed
        # from a ceiling and a remainder that now come from two specs.
        assert nested.depth == 1

        grandchild = prepared.built("research-bot", "fact-checker")

        assert [binding.id for binding in grandchild["spec"].capabilities] == []
        assert grandchild["spec"].subagents == []
        assert SUBAGENT_RUNTIME_RESOURCE not in grandchild["resources"]
        # Two versions, not three: the proofreader is behind a delegation the
        # grandchild was built without, so resolving it would be a query for nothing.
        assert prepared.get_version.await_count == 2

    async def test_a_generous_delegate_still_stops_where_the_tree_does(self):
        """The other direction, and the reason the bound is a `min` of two numbers.

        A delegate configured for three levels called by a root with one left gets
        one. Its own ceiling says how deep it may go, never how deep the run it is
        inside may - that budget belongs to whoever started the run and is paying
        for it.
        """
        parent, versions = self._three_levels(root=2, delegate=3)

        prepared = await _prepare(parent, versions=versions)
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert nested.depth_remaining == 0
        grandchild = prepared.built("research-bot", "fact-checker")
        assert [binding.id for binding in grandchild["spec"].capabilities] == []
        assert prepared.get_version.await_count == 2

    def test_delegation_cannot_be_switched_off_through_the_depth(self):
        """`max_depth=0` is refused by the model rather than accepted and ignored.

        It would be a *second* off switch contradicting the first. Disabling the
        binding is how delegation is turned off - publish validation already refuses
        an agent whose binding is disabled while its spec still names delegates - and
        a `max_depth` of zero beside a list of pins would be configuration that reads
        as a decision and does nothing, with nothing refusing it.
        """
        with pytest.raises(ValidationError, match="greater than or equal to 1"):
            SubagentsConfig(max_depth=0)


class TestASpecialistTheModelInvents:
    """`allow_dynamic`, resolved. The runner's half of it is two things: whether
    the agent may, and which models it may name - and both are database questions,
    which is why the capability is handed the answer rather than the setting.
    """

    async def test_an_agent_that_did_not_ask_for_it_gets_nothing(self):
        """The default, and the reason the capability reads the runtime rather than
        the config: one reader for one setting."""
        prepared = await _prepare(_delegating(inline=[_specialist()]))

        assert prepared.runtime.dynamic is None

    async def test_the_models_it_may_name_are_the_organizations_own_profiles(self):
        """Never free text. A model naming `openai:gpt-4.1` in an organization that
        holds no OpenAI key writes a run that dies at its first request with a
        provider error, and the model that named it had no way to know."""
        prepared = await _prepare(
            _delegating(inline=[_specialist()], allow_dynamic=True),
            profiles=[_profile("fast"), _profile("careful")],
        )

        dynamic = prepared.runtime.dynamic
        assert dynamic is not None
        assert dynamic.allowed_models == ("fast", "careful")

    async def test_a_profile_whose_key_has_gone_is_left_out_rather_than_failing_the_run(self):
        """One misconfigured model in a catalog of ten must not stop an agent that
        names none of it - the same reasoning `resolve` applies to a fallback
        chain. What it must not do is stay on a list a model is told it may use."""
        prepared = await _prepare(
            _delegating(allow_dynamic=True),
            profiles=[_profile("fast"), _profile(UNUSABLE_PROFILE)],
        )

        dynamic = prepared.runtime.dynamic
        assert dynamic is not None
        assert dynamic.allowed_models == ("fast",)

    async def test_a_profile_the_caller_may_not_spend_is_left_out_and_the_run_goes_on(self):
        """`resolve` refuses a sign-in to whoever cannot see it with an
        `AuthorizationError`. Uncaught, it failed every run of the agent for every
        API key, widget visitor and member who cannot see one sign-in somewhere in
        the organization - an agent that names none of it."""
        prepared = await _prepare(
            _delegating(allow_dynamic=True),
            profiles=[_profile("fast"), _profile(REFUSED_PROFILE)],
        )

        dynamic = prepared.runtime.dynamic
        assert dynamic is not None
        assert dynamic.allowed_models == ("fast",)

    @pytest.mark.security
    async def test_a_sign_in_the_spec_does_not_name_is_not_offered(self):
        """A ChatGPT sign-in is one person's subscription. Offered to the model, a
        specialist it invents spends that subscription on the run of anybody who
        may see it - its owner, an owner, an admin, a grantee - for an agent whose
        author never chose it. A profile that falls back to one is the same spend
        one refusal later, since `resolve` follows the fallbacks."""
        sign_in = _sign_in()
        prepared = await _prepare(
            _delegating(allow_dynamic=True),
            profiles=[
                _profile("fast"),
                sign_in,
                _profile("fast, then codex", fallbacks=(sign_in,)),
            ],
        )

        dynamic = prepared.runtime.dynamic
        assert dynamic is not None
        assert dynamic.allowed_models == ("fast",)
        resolved = {call.kwargs["profile_id"] for call in prepared.resolved.await_args_list}
        assert sign_in.id not in resolved

    @pytest.mark.security
    async def test_a_sign_in_the_spec_names_is_still_offered(self):
        """Its author chose it, and publish held them to being allowed to (#2546).
        The agent's own model, a pinned specialist's, and a profile whose fallback
        is a sign-in when the spec names that profile - though not the sign-in it
        falls back to."""
        own, pinned = _sign_in("own codex"), _sign_in("pinned codex")
        elsewhere = _sign_in("somebody else's")
        chained = _profile("fast, then codex", fallbacks=(elsewhere,))
        prepared = await _prepare(
            _delegating(
                inline=[_specialist(model_profile_id=pinned.id)],
                allow_dynamic=True,
                model_profile_id=own.id,
                reviewers=[{"name": "checker", "model_profile_id": str(chained.id)}],
            ),
            profiles=[_profile("fast"), own, pinned, chained, elsewhere],
        )

        dynamic = prepared.runtime.dynamic
        assert dynamic is not None
        assert dynamic.allowed_models == ("fast", "own codex", "pinned codex", "fast, then codex")

    async def test_with_no_model_left_to_offer_it_invents_none(self):
        """The delegation library reads an empty list of allowed models as "any
        model at all", and the builder then has nothing to build one on."""
        prepared = await _prepare(_delegating(allow_dynamic=True), profiles=[_sign_in()])

        assert prepared.runtime.dynamic is None

    @pytest.mark.security
    async def test_each_level_offers_the_sign_ins_its_own_author_named(self):
        """A published delegate's own model is its author's choice, not its
        caller's - and a profile resolved for one level is not unsealed again
        for the next."""
        fast, own_sign_in = _profile("fast"), _sign_in("child's codex")
        child_id = uuid.uuid4()
        child = _version(
            child_id,
            _delegating(name="Research Bot", allow_dynamic=True, model_profile_id=own_sign_in.id),
        )
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            allow_dynamic=True,
            max_depth=2,
        )

        prepared = await _prepare(parent, versions={child.id: child}, profiles=[fast, own_sign_in])
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert prepared.runtime.dynamic is not None
        assert prepared.runtime.dynamic.allowed_models == ("fast",)
        assert nested.dynamic is not None
        assert nested.dynamic.allowed_models == ("fast", "child's codex")
        resolved = [call.kwargs["profile_id"] for call in prepared.resolved.await_args_list]
        assert resolved.count(fast.id) == 1

    @pytest.mark.security
    async def test_a_sign_in_its_caller_shares_a_binding_on_is_not_the_delegates_choice(self):
        """A shared browse binding lends the delegate its parent's step model,
        which no delegated run reaches - and which nobody publishing the delegate
        chose for a specialist to spend."""
        step = _sign_in("parent's step codex")
        child_id = uuid.uuid4()
        child = _version(child_id, _delegating(name="Research Bot", allow_dynamic=True))
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            max_depth=2,
            share=["browser_use"],
            capabilities=[
                {
                    "id": "browser_use",
                    "config": {
                        "cdp_url": "http://cdp:9222",
                        "step_model_profile_id": str(step.id),
                    },
                }
            ],
        )

        prepared = await _prepare(
            parent, versions={child.id: child}, profiles=[_profile("fast"), step]
        )
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert nested.dynamic is not None
        assert nested.dynamic.allowed_models == ("fast",)

    @pytest.mark.security
    async def test_on_a_resume_every_model_in_the_tree_is_resolved_for_the_runs_own_person(
        self,
    ):
        """On a resume `ctx` is the approver's. Resolving the delegates' models,
        or the catalog, for them would lend a parked run the approver's ChatGPT
        sign-in - or refuse it the owner's - as `_assemble` already avoids for the
        run's own model."""
        owner_id = uuid.uuid4()
        child_id = uuid.uuid4()
        child = _version(child_id, AgentSpec(name="Fact Checker"))
        assemble = AgentRunnerService._assemble

        async def resumed(self: AgentRunnerService, ctx: AuthContext, **kwargs: Any) -> Any:
            return await assemble(
                self, ctx, **{**kwargs, "restored_audience": RunAudience(user_id=owner_id)}
            )

        with patch.object(AgentRunnerService, "_assemble", new=resumed):
            prepared = await _prepare(
                _delegating(
                    inline=[_specialist()],
                    subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
                    allow_dynamic=True,
                ),
                versions={child.id: child},
                profiles=[_profile("fast")],
            )

        assert prepared.runtime.dynamic is not None
        whose = {call.args[0].user_id for call in prepared.resolved.await_args_list}
        assert whose == {owner_id}

    async def test_a_speech_model_is_not_one_a_specialist_can_be_invented_on(self):
        """A text-to-speech profile is for text to speech; a model offered it as a
        specialist's model would invent one that fails on its first turn (#2487)."""
        speech = _profile("voice")
        speech.provider, speech.model, speech.base_url = "openai", "gpt-4o-mini-tts", None
        prepared = await _prepare(
            _delegating(allow_dynamic=True), profiles=[_profile("fast"), speech]
        )

        dynamic = prepared.runtime.dynamic
        assert dynamic is not None
        assert dynamic.allowed_models == ("fast",)

    async def test_one_the_model_invents_inherits_the_refusal_to_trace_content(self):
        """A specialist nobody reviewed is the last place a run's prompts should
        start leaving from. `_dynamic_builder` assembles a bare `AgentSpec`, so
        without the mode it arrived at `_instrument` asking for nothing and the
        deployment's global instrumentation traced it with content on (#1699)."""
        prepared = await _prepare(
            _delegating(
                allow_dynamic=True,
                observability=ObservabilitySpec(token_secret_id=uuid.uuid4(), content="none"),
            ),
            profiles=[_profile("fast")],
        )

        spec = prepared.invented(model="fast")["spec"]
        assert spec.observability is not None
        assert spec.observability.content == "none"
        assert spec.observability.token_secret_id is None

    async def test_the_brief_its_parent_wrote_is_the_users_and_never_its_instructions(self):
        """A model-written brief is the child's task, sent at `user` below the platform frame."""
        prepared = await _prepare(_delegating(allow_dynamic=True), profiles=[_profile("fast")])

        built = prepared.invented(model="fast")

        assert built["spec"].instructions.startswith(SPECIALIST_FRAME)
        assert "Be brief." not in built["spec"].instructions
        assert built["resources"][STANDING_TEXTS_RESOURCE] == [
            StandingText("specialist_instructions", "Be brief.")
        ]
        assert StandingText("specialist_instructions", "Be brief.").authority == "user"

    async def test_one_invented_by_a_delegate_follows_that_delegates_own_mode(self):
        """A published delegate is reviewed on its own spec, so what a specialist
        it invents may record is its author's answer and not its caller's."""
        child_id = uuid.uuid4()
        child = _version(
            child_id,
            _delegating(
                name="Research Bot",
                allow_dynamic=True,
                observability=ObservabilitySpec(content="none"),
            ),
        )
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            max_depth=2,
        )

        prepared = await _prepare(parent, versions={child.id: child}, profiles=[_profile("fast")])
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert nested.dynamic is not None
        with patch(f"{RUNNER}.build_agent", new=prepared.build):
            nested.dynamic.build(name="skimmer", instructions="Be brief.", model="fast")
        spec = prepared.build.call_args_list[-1].args[0]
        assert spec.observability is not None
        assert spec.observability.content == "none"

    async def test_the_catalog_is_read_once_for_the_whole_tree(self):
        """It is a fact about the organization, not about a level, and reading it
        costs a query and a vault unseal per profile. Two nested levels that both
        allow dynamic specialists would otherwise pay for it twice."""
        grandchild_id = uuid.uuid4()
        grandchild = _version(grandchild_id, AgentSpec(name="Fact Checker"))
        child_id = uuid.uuid4()
        child = _version(
            child_id,
            _delegating(
                name="Research Bot",
                allow_dynamic=True,
                subagents=[SubagentRef(agent_id=grandchild_id, agent_version_id=grandchild.id)],
            ),
        )
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            allow_dynamic=True,
            max_depth=2,
        )

        prepared = await _prepare(
            parent, versions={child.id: child, grandchild.id: grandchild}, profiles=[_profile("f")]
        )
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert prepared.runtime.dynamic is not None
        assert nested.dynamic is not None
        assert prepared.list_profiles.await_count == 1

    async def test_a_delegate_inherits_nothing_and_decides_for_itself(self):
        """A published delegate is reviewed on its own spec, so whether it may
        invent specialists is a question its own author answered - not one its
        caller answers for it."""
        child_id = uuid.uuid4()
        child = _version(child_id, _delegating(name="Research Bot"))
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
            allow_dynamic=True,
            max_depth=2,
        )

        prepared = await _prepare(parent, versions={child.id: child})
        nested = prepared.built("research-bot")["resources"][SUBAGENT_RUNTIME_RESOURCE]

        assert prepared.runtime.dynamic is not None
        assert nested.dynamic is None

    async def test_at_the_depth_bound_a_delegate_may_not_invent_one_either(self):
        """A specialist a model invents is a level of delegation like any other, so
        an agent at the bound gets neither a delegate nor the tools to make one -
        and it gets them by having the whole capability removed, which is what also
        removes the two dynamic entry points."""
        child_id = uuid.uuid4()
        child = _version(child_id, _delegating(name="Research Bot", allow_dynamic=True))
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)], max_depth=1
        )

        prepared = await _prepare(parent, versions={child.id: child})
        built = prepared.built("research-bot")

        assert [binding.id for binding in built["spec"].capabilities] == []
        assert SUBAGENT_RUNTIME_RESOURCE not in built["resources"]

    @pytest.mark.security
    async def test_one_is_built_through_the_factory_with_the_runs_budget(self):
        """The property the whole phase exists for, at the seam the runner owns.

        A specialist built without `shared_budget` meters into a ledger of its own,
        so the cap on the run somebody started never sees what it spent - and that
        is exactly what the delegation library does if it is left to build one.
        """
        prepared = await _prepare(_delegating(allow_dynamic=True), profiles=[_profile("fast")])

        built = prepared.invented(model="fast")

        assert built["shared_budget"] is prepared.prepared.built.budget
        assert built["spec"].instructions.startswith(f"{SPECIALIST_FRAME}\n\n")
        assert "## AgenticOS apps and execution environments" in built["spec"].instructions
        assert "### Selected for this run" not in built["spec"].instructions
        assert built["model"].label == "fast"

    async def test_one_reaches_nothing_the_agent_that_invented_it_was_granted(self):
        """No capabilities, no collections, no skills, no MCP connections and no
        delegates. A specialist a model wrote is the tempting route to a
        credential the organization granted the *parent*, precisely because
        nobody thinks of it as an agent."""
        prepared = await _prepare(
            _delegating(allow_dynamic=True, collection_ids=[uuid.uuid4()]),
            profiles=[_profile("fast")],
        )

        built = prepared.invented(model="fast")

        spec = built["spec"]
        assert (spec.capabilities, spec.subagents, spec.skill_ids, spec.mcp_servers) == (
            [],
            [],
            [],
            [],
        )
        resources = dict(built["resources"])
        # The run tree's live counts are bookkeeping, not something it was granted.
        counts = resources.pop(RUN_COUNTS_RESOURCE)
        assert isinstance(counts, LiveRunCounts)
        assert resources == {
            "kb_collection_names": [],
            "kb_vector_scopes": {},
            "skills": [],
            "context_files": [],
            STANDING_TEXTS_RESOURCE: [StandingText("specialist_instructions", "Be brief.")],
        }
        assert built["secrets"] == {}
        assert built["extra_toolsets"] == []
        # Its own agent is the run's, as an inline specialist's is: nothing
        # attributes a run row to a specialist, and this id keys the workspace.
        assert built["agent_id"] == prepared.prepared.agent.id


class TestRefusals:
    async def test_a_delegate_already_running_in_this_tree_is_refused(self):
        """Pinning makes a cycle hard to reach by accident but not impossible,
        and a cycle at run time is a run that ends when the step limit does,
        having spent everything up to it."""
        parent_agent_id, child_id = uuid.uuid4(), uuid.uuid4()
        back_to_parent = _version(parent_agent_id, AgentSpec(name="Orchestrator"))
        child = _version(
            child_id,
            _delegating(
                name="Research Bot",
                subagents=[
                    SubagentRef(agent_id=parent_agent_id, agent_version_id=back_to_parent.id)
                ],
            ),
        )
        # Two levels, because a cycle needs a nested one to close: at the default
        # depth the child is built without the capability at all, so the pin back to
        # the parent is never resolved and there is nothing to refuse.
        parent = _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)], max_depth=2
        )

        with pytest.raises(BadRequestError, match="already running") as refused:
            await _prepare(
                parent,
                versions={child.id: child, back_to_parent.id: back_to_parent},
                agent_id=parent_agent_id,
            )

        assert refused.value.details["agent_id"] == str(parent_agent_id)

    async def test_an_agent_that_delegates_to_itself_is_refused(self):
        agent_id = uuid.uuid4()
        pinned = _version(agent_id, AgentSpec(name="Orchestrator"))
        parent = _delegating(subagents=[SubagentRef(agent_id=agent_id, agent_version_id=pinned.id)])

        with pytest.raises(BadRequestError, match="already running"):
            await _prepare(parent, versions={pinned.id: pinned}, agent_id=agent_id)

    async def test_two_delegates_answering_to_one_name_are_refused(self):
        """`named()` answers with the first match, so the model would address one
        and silently get the other."""
        delegate_id = uuid.uuid4()
        pinned = _version(delegate_id, AgentSpec(name="Summariser"))
        parent = _delegating(
            inline=[_specialist(name="summariser")],
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)],
        )

        with pytest.raises(BadRequestError, match="same name") as refused:
            await _prepare(parent, versions={pinned.id: pinned})

        assert refused.value.details["names"] == ["summariser"]


def _outcome(**fields: Any) -> DelegationOutcome:
    return DelegationOutcome(
        subagent=fields.pop("subagent", "research-bot"),
        task_id=fields.pop("task_id", "4f2a1b8c"),
        status=fields.pop("status", "completed"),
        cost_usd=fields.pop("cost_usd", Decimal("0.42")),
        input_tokens=fields.pop("input_tokens", 1200),
        output_tokens=fields.pop("output_tokens", 300),
        **fields,
    )


def _model(**fields: Any) -> MagicMock:
    return MagicMock(
        label=fields.pop("label", "GPT-4.1 (prod)"),
        provider=fields.pop("provider", "openai"),
        secret_id=fields.pop("secret_id", None),
    )


def _parent_run() -> MagicMock:
    return MagicMock(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        exposure_id=uuid.uuid4(),
        environment_id=uuid.uuid4(),
        surface="slack",
    )


@dataclass
class _Recorded:
    """What recording one delegation did."""

    child_run_id: uuid.UUID | None
    parent: MagicMock
    queued: list[Any]

    @property
    def only(self) -> Any:
        [delegation] = self.queued
        return delegation


async def _record(
    outcome: DelegationOutcome,
    *,
    attribution: dict[uuid.UUID, Any] | None = None,
) -> _Recorded:
    """Report one delegation to a recorder, and see what it left behind."""
    run = _parent_run()
    queued: list[Any] = []
    record = AgentRunnerService(_db())._delegation_recorder(
        run=run,
        attribution=attribution or {},
        queued=queued,
    )

    with (
        patch(f"{RUNNER}.agent_run_repo.create_run", new=AsyncMock()) as create_run,
        patch(f"{RUNNER}.agent_run_repo.record_delegated_run", new=AsyncMock()) as write,
    ):
        recorded = await record(outcome)

    # The property the queue exists for: a delegation reaches no database while
    # the run is going, so two of them overlapping cannot corrupt the session
    # everything else in the request is using.
    create_run.assert_not_awaited()
    write.assert_not_awaited()
    return _Recorded(child_run_id=recorded, parent=run, queued=queued)


class TestRecordingADelegation:
    """A delegation to a published agent gets a run row; a specialist does not.

    The row is what makes the delegate's own monthly total answerable and what a
    delegation panel links to. It is deliberately not part of the organization's
    total: the parent's row already holds these tokens.

    Nothing is written while the run is going. Two `sync` delegations can overlap
    - pydantic-ai runs several tool calls from one model response concurrently -
    and two inserts at once on the request's session do not make a slow query,
    they corrupt the session and take the parent's run row with them.
    """

    async def test_a_delegate_the_loop_guard_stopped_is_recorded_as_such(self):
        """The library has three outcomes and calls it `failed`; the row says why (#2086)."""
        agent_id, version_id = uuid.uuid4(), uuid.uuid4()
        outcome = _outcome(
            status="failed", loop_stopped=True, agent_id=agent_id, agent_version_id=version_id
        )

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.status is RunStatus.LOOP_STOPPED

    async def test_a_delegation_is_described_and_its_id_answered_immediately(self):
        agent_id, version_id = uuid.uuid4(), uuid.uuid4()
        model = _model(secret_id=uuid.uuid4())
        outcome = _outcome(agent_id=agent_id, agent_version_id=version_id)

        result = await _record(outcome, attribution={version_id: model})

        assert result.only.agent_id == agent_id
        assert result.only.agent_version_id == version_id
        # The library's own task id, so this row and `check_task('4f2a1b8c')` in
        # the transcript are the same delegation rather than two things that look
        # related.
        assert result.only.task_id == "4f2a1b8c"
        # The model that actually answered, so the cost dashboard does not group
        # this under "not recorded" - and only the three fields a row records, not
        # the resolved spec, which carries a live credential.
        assert result.only.model_label == "GPT-4.1 (prod)"
        assert result.only.provider == "openai"
        assert result.only.secret_id == model.secret_id
        assert result.only.status is RunStatus.COMPLETED
        assert result.only.cost_usd == Decimal("0.42")
        assert (result.only.input_tokens, result.only.output_tokens) == (1200, 300)
        # The id is allocated here rather than by the database, because the
        # surface is handed it while the run is still going: it is how a
        # delegation panel finds the run history entry it produced.
        assert result.child_run_id == result.only.id

    async def test_a_failed_delegation_is_recorded_as_a_failed_run(self):
        version_id = uuid.uuid4()
        outcome = _outcome(
            agent_id=uuid.uuid4(),
            agent_version_id=version_id,
            status="failed",
            error="the delegate timed out",
        )

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.status is RunStatus.FAILED
        assert result.only.error == "the delegate timed out"

    async def test_a_cancelled_delegation_is_recorded_as_cancelled(self):
        version_id = uuid.uuid4()
        outcome = _outcome(agent_id=uuid.uuid4(), agent_version_id=version_id, status="cancelled")

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.status is RunStatus.CANCELLED

    async def test_an_unpriced_request_of_its_own_makes_a_delegations_share_a_floor(self):
        """The flag travels with the share, so it describes the delegate's requests.

        Read off the outcome rather than off the run's ledger, which is what it used
        to be: a *parent* on a model `genai-prices` does not know made every child
        row in the run partial, while a delegate that genuinely went unpriced inside
        an otherwise priced run was marked nothing at all once the parent's requests
        were all priced.
        """
        version_id = uuid.uuid4()
        outcome = _outcome(agent_id=uuid.uuid4(), agent_version_id=version_id, cost_is_partial=True)

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.cost_is_partial is True

    async def test_a_delegation_whose_own_requests_were_priced_is_not_a_floor(self):
        """The other half: the run's other agents cannot mark this share partial."""
        version_id = uuid.uuid4()
        outcome = _outcome(agent_id=uuid.uuid4(), agent_version_id=version_id)

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.cost_is_partial is False

    async def test_a_delegations_row_spans_its_own_start_and_end(self):
        """agenticos#191: the span is the delegate's, not the settlement's.

        Both ends used to be `now` at the moment the delegation was reported,
        which for a background one is the poll that collected it - so its row read
        as a zero-duration run at the wrong time. Off the handle instead, the row
        carries the interval the delegate actually ran for.
        """
        version_id = uuid.uuid4()
        started = datetime(2026, 8, 5, 9, 0, tzinfo=UTC)
        ended = datetime(2026, 8, 5, 9, 0, 40, tzinfo=UTC)
        outcome = _outcome(
            agent_id=uuid.uuid4(),
            agent_version_id=version_id,
            started_at=started,
            ended_at=ended,
        )

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.started_at == started
        assert result.only.ended_at == ended

    async def test_an_outcome_carrying_no_times_falls_back_to_a_zero_span(self):
        """agenticos#191: a handle with no times must not write a null.

        A terminal handle that carried neither a start nor an end - all the outcome
        has to offer - leaves both columns, which are non-null, to fall back to
        `now`: a zero-duration run recorded where it was reported, rather than a
        `NULL` the insert rejects. (The refusal that creates no handle at all writes
        no row; that path never reaches the recorder - see
        `tests/test_subagents_capability.py::TestBackgroundDelegations`.)
        """
        version_id = uuid.uuid4()
        outcome = _outcome(agent_id=uuid.uuid4(), agent_version_id=version_id)

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.started_at is not None
        assert result.only.ended_at == result.only.started_at

    async def test_a_handle_with_an_end_but_no_start_reads_as_an_instant(self):
        """A task that reached a terminal status without executing - cancelled or
        failed before it began - has an end stamped and no start. The row takes the
        end for both, so its span is an instant at the right time rather than one
        that ends before it began."""
        version_id = uuid.uuid4()
        ended = datetime(2026, 8, 5, 9, 0, 40, tzinfo=UTC)
        outcome = _outcome(
            agent_id=uuid.uuid4(),
            agent_version_id=version_id,
            status="cancelled",
            started_at=None,
            ended_at=ended,
        )

        result = await _record(outcome, attribution={version_id: _model()})

        assert result.only.started_at == ended
        assert result.only.ended_at == ended

    async def test_an_inline_specialist_records_nothing(self):
        """It has no agent to attribute a row to: it is not versioned, nothing
        else can reference it, and its cost is already the parent's."""
        result = await _record(_outcome())

        assert result.child_run_id is None
        assert result.queued == []

    async def test_a_delegate_this_run_never_resolved_records_nothing(self):
        """Nothing here can say what it ran on, and a row attributed by guess is
        worse than no row - it would count towards a real agent's month."""
        outcome = _outcome(agent_id=uuid.uuid4(), agent_version_id=uuid.uuid4())

        result = await _record(outcome, attribution={})

        assert result.child_run_id is None
        assert result.queued == []


class TestTwoDelegationsInOneStep:
    """The case the queue exists for, driven through a real model.

    A `sync` delegation holds its own tool call, and that is not the same as
    happening alone: pydantic-ai executes the tool calls from one model response
    concurrently, and `parallel_tool_calls` is unset by default, so how many a
    step contains is the provider's decision. Two overlapping recorders on the
    request's `AsyncSession` is a corrupted session, not a slow query.
    """

    @staticmethod
    def _two_calls_then_an_answer() -> FunctionModel:
        """A model that emits two `task` calls in one response, then answers."""

        def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            if len(messages) == 1:
                return ModelResponse(
                    parts=[
                        ToolCallPart("delegate", {"task_id": "aaaaaaaa"}, tool_call_id="a"),
                        ToolCallPart("delegate", {"task_id": "bbbbbbbb"}, tool_call_id="b"),
                    ]
                )
            return ModelResponse(parts=[TextPart("both delegations are in")])

        return FunctionModel(respond)

    async def _run_two_delegations(self) -> tuple[list[Any], list[str], AsyncMock]:
        """Run an agent whose one step delegates twice, through the real recorder."""
        version_id = uuid.uuid4()
        queued: list[Any] = []
        record = AgentRunnerService(_db())._delegation_recorder(
            run=_parent_run(),
            attribution={version_id: _model()},
            queued=queued,
        )
        overlap: list[str] = []
        agent: Agent[None, str] = Agent(self._two_calls_then_an_answer())

        @agent.tool_plain
        async def delegate(task_id: str) -> str:
            """Stand in for one `sync` delegation: it runs, then it is recorded."""
            overlap.append(f"start:{task_id}")
            # Yield, so a serialised implementation would show start/end pairs
            # rather than the interleaving below.
            await asyncio.sleep(0)
            recorded = await record(
                _outcome(task_id=task_id, agent_id=uuid.uuid4(), agent_version_id=version_id)
            )
            overlap.append(f"end:{task_id}")
            return str(recorded)

        with patch(f"{RUNNER}.agent_run_repo.record_delegated_run", new=AsyncMock()) as write:
            await agent.run("delegate twice")

        return queued, overlap, write

    async def test_they_overlap_and_neither_touches_the_database(self):
        queued, overlap, write = await self._run_two_delegations()

        # Proof the concurrency is real rather than asserted: b starts before a
        # finishes. If pydantic-ai ever serialised tool calls this would read
        # start:a, end:a, start:b, end:b - and the test would be worth deleting.
        assert overlap == ["start:aaaaaaaa", "start:bbbbbbbb", "end:aaaaaaaa", "end:bbbbbbbb"]
        write.assert_not_awaited()
        assert len(queued) == 2

    async def test_both_get_a_row_of_their_own(self):
        queued, _overlap, _write = await self._run_two_delegations()

        # Distinct ids, allocated in the recorder: two delegations that shared one
        # would be one row, and the second panel would link to the first's run.
        assert len({delegation.id for delegation in queued}) == 2
        assert {delegation.task_id for delegation in queued} == {"aaaaaaaa", "bbbbbbbb"}


class TestWritingTheQueuedRows:
    """The run's terminal write, which is the only place the session is certainly
    not shared with a tool call."""

    @staticmethod
    def _prepared(delegations: list[Any]) -> MagicMock:
        prepared = MagicMock(earlier_attachments_checked=False, admitted_as=AdmittedAs())
        prepared.run = _parent_run()
        prepared.built.ledger = SpendLedger()
        prepared.delegations = delegations
        prepared.workspace = None
        prepared.project_workspace = None
        prepared.ctx = None
        return prepared

    @staticmethod
    def _queued(**fields: Any) -> RecordedDelegation:
        moment = datetime(2026, 8, 4, 12, 30, tzinfo=UTC)
        return RecordedDelegation(
            id=fields.pop("id", uuid.uuid4()),
            agent_id=fields.pop("agent_id", uuid.uuid4()),
            agent_version_id=fields.pop("agent_version_id", uuid.uuid4()),
            task_id=fields.pop("task_id", "4f2a1b8c"),
            status=fields.pop("status", RunStatus.COMPLETED),
            model_label="GPT-4.1 (prod)",
            provider="openai",
            secret_id=fields.pop("secret_id", uuid.uuid4()),
            input_tokens=1200,
            output_tokens=300,
            cost_usd=Decimal("0.42"),
            cost_is_partial=False,
            started_at=moment,
            ended_at=moment,
            **fields,
        )

    async def test_a_queued_delegation_becomes_a_row_under_the_parent(self):
        delegation = self._queued()
        prepared = self._prepared([delegation])
        service = AgentRunnerService(_db())

        with (
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()),
            patch(f"{RUNNER}.agent_run_repo.record_delegated_run", new=AsyncMock()) as write,
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        written = write.await_args.kwargs
        # The id the surface was already given, not one the database invents.
        assert written["run_id"] == delegation.id
        assert written["parent_run_id"] == prepared.run.id
        assert written["subagent_task_id"] == "4f2a1b8c"
        assert written["status"] == RunStatus.COMPLETED.value
        assert written["cost_usd"] == Decimal("0.42")
        assert written["model_label"] == "GPT-4.1 (prod)"
        # Read off the parent's row: they describe the run, not the delegation.
        assert written["organization_id"] == prepared.run.organization_id
        assert written["user_id"] == prepared.run.user_id
        assert written["conversation_id"] == prepared.run.conversation_id
        assert written["exposure_id"] == prepared.run.exposure_id
        # A delegation from Slack is still Slack.
        assert written["surface"] == "slack"
        # And no environment: that column says which environment resolved the
        # version, and a delegate's version came from a pin.
        assert "environment_id" not in written

    async def test_a_delegates_cache_busts_go_on_its_own_row_not_the_parents(self):
        """The Spend card groups busts by each row's agent and model, so a delegate's
        must not be counted under the parent's (#2109). It is built once per run,
        so a second call to it carries none of the first's."""
        delegate_id = uuid.uuid4()
        first, second = self._queued(agent_id=delegate_id), self._queued(agent_id=delegate_id)
        prepared = self._prepared([first, second])
        prepared.run.agent_id = uuid.uuid4()
        prepared.built.recorder = RunRecorder()

        def busted() -> RunRecorder:
            recorder = RunRecorder()
            recorder.requests.append(
                RecordedRequest(
                    index=0,
                    started_at=datetime.now(UTC),
                    duration_ms=1,
                    model="m",
                    message_count=1,
                    input_tokens=10,
                    output_tokens=1,
                    cache_read_tokens=0,
                    tool_calls=[],
                    finish_reason="stop",
                    cache="bust",
                    cache_missed_tokens=900,
                )
            )
            return recorder

        # The parent's own inline specialist is built as the parent's agent.
        prepared.delegate_recorders = [(delegate_id, busted()), (prepared.run.agent_id, busted())]
        service = AgentRunnerService(_db())

        with (
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()) as finish,
            patch(f"{RUNNER}.agent_run_repo.record_delegated_run", new=AsyncMock()) as write,
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert finish.await_args.kwargs["cache_busts"] == 1
        rows = [call.kwargs for call in write.await_args_list]
        assert [(row["cache_busts"], row["cache_missed_tokens"]) for row in rows] == [
            (1, 900),
            (0, 0),
        ]

    async def test_the_parent_row_is_written_before_the_rows_that_reference_it(self):
        """They carry `parent_run_id`. The parent's row exists from the start of
        the run, so this is belt and braces - but a change that created it later
        would break the foreign key silently, and this is what would notice."""
        order: list[str] = []
        prepared = self._prepared([self._queued()])
        service = AgentRunnerService(_db())

        async def note(name: str):
            async def call(*_args: Any, **_kwargs: Any) -> MagicMock:
                order.append(name)
                return MagicMock()

            return call

        with (
            patch(
                f"{RUNNER}.agent_run_repo.finish_run",
                new=AsyncMock(side_effect=await note("parent")),
            ),
            patch(
                f"{RUNNER}.agent_run_repo.record_delegated_run",
                new=AsyncMock(side_effect=await note("delegation")),
            ),
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert order == ["parent", "delegation"]

    async def test_a_cancelled_run_still_writes_what_it_delegated(self):
        """A delegation that spent money and recorded nothing is the hole
        cancellation would otherwise open."""
        prepared = self._prepared([self._queued(), self._queued()])
        service = AgentRunnerService(_db())

        with (
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()),
            patch(f"{RUNNER}.agent_run_repo.record_delegated_run", new=AsyncMock()) as write,
        ):
            await service.finish(prepared, status=RunStatus.CANCELLED)

        assert write.await_count == 2

    async def test_a_row_that_cannot_be_written_does_not_replace_the_runs_outcome(self):
        """It shares a `finally` with the parent's cost row. A delegate deleted
        mid-run must not turn a completed run into a storage error - the money is
        on the parent's row either way."""
        prepared = self._prepared([self._queued()])
        service = AgentRunnerService(_db())

        with (
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()) as finish_run,
            patch(
                f"{RUNNER}.agent_run_repo.record_delegated_run",
                new=AsyncMock(side_effect=RuntimeError("the delegate is gone")),
            ),
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert finish_run.await_args.kwargs["status"] == RunStatus.COMPLETED.value

    async def test_a_row_that_cannot_be_written_does_not_take_the_others_with_it(self):
        """One savepoint and one guard per delegation, not one around the loop.

        Guarding the loop abandoned every delegation after the failure - and on a
        real database it did worse than that: the failed insert leaves the
        transaction aborted, so the commit that would have written the parent's
        finished row raises too.
        `tests/integration/test_delegation_row_failures.py` is where that half is
        proven, because a mocked session has no transaction to abort.
        """
        prepared = self._prepared([self._queued(), self._queued()])
        service = AgentRunnerService(_db())
        attempted: list[uuid.UUID] = []

        async def refuse_the_first(*_args: Any, **kwargs: Any) -> MagicMock:
            attempted.append(kwargs["run_id"])
            if len(attempted) == 1:
                raise RuntimeError("the delegate is gone")
            return MagicMock()

        with (
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()),
            patch(
                f"{RUNNER}.agent_run_repo.record_delegated_run",
                new=AsyncMock(side_effect=refuse_the_first),
            ),
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        assert attempted == [delegation.id for delegation in prepared.delegations]

    async def test_a_run_that_delegated_nothing_writes_nothing(self):
        prepared = self._prepared([])
        service = AgentRunnerService(_db())

        with (
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()),
            patch(f"{RUNNER}.agent_run_repo.record_delegated_run", new=AsyncMock()) as write,
        ):
            await service.finish(prepared, status=RunStatus.COMPLETED)

        write.assert_not_awaited()


class TestResumingIntoADelegation:
    """A continued run is reassembled from scratch, so the place has to be put back.

    Nothing survives from the turn that parked: `resume` resolves the whole tree
    again from the version the run was parked on, which is what makes it safe to
    continue a run in another process a day later. So the stashed place travels
    through the assembly, and every level of the fresh tree has to be able to find
    it - a delegate two levels down parks the run somebody started, and it is that
    run's stored state the continuation comes out of.
    """

    @pytest.fixture(autouse=True)
    def _no_assistant(self):
        """None of these runs is the organization's assistant's (#2063)."""
        with patch(
            "app.services.agent_registry.organization_assistant_repo.for_agent",
            new=AsyncMock(return_value=None),
        ):
            yield

    async def test_the_reassembled_tree_holds_the_place_the_parked_delegate_left(self):
        parked_at = "the-parents-task-call"
        frame = {
            "tool_call_id": parked_at,
            "task_id": "4f2a1b8c",
            "subagent": "summariser",
            "messages": [{"kind": "request", "parts": []}],
        }
        run = MagicMock(
            id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            agent_version_id=uuid.uuid4(),
            conversation_id=None,
            exposure_id=None,
            environment_id=None,
            surface="api",
            routine_origin_id=None,
            status=RunStatus.AWAITING_APPROVAL.value,
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "delegations": [frame],
                "project_delegation_pinned": False,
            },
            test_spec=None,
            model_label="gpt-4.1",
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal(0),
            cost_is_partial=False,
            started_at=datetime.now(UTC),
        )
        spec = _delegating(inline=[_specialist()])
        version = MagicMock(id=run.agent_version_id, agent_id=run.agent_id)
        version.spec = spec.model_dump(mode="json")
        service = AgentRunnerService(_db())

        with (
            patch(f"{RUNNER}.agent_run_repo.claim_parked_run", new=AsyncMock(return_value=run)),
            patch(
                f"{RUNNER}.agent_run_repo.list_approvals_for_run", new=AsyncMock(return_value=[])
            ),
            patch(f"{RUNNER}.agent_run_repo.mark_running", new=AsyncMock()),
            patch(f"{RUNNER}.agent_run_repo.finish_run", new=AsyncMock()),
            patch(f"{RUNNER}.agent_repo.get_version", new=AsyncMock(return_value=version)),
            patch.object(
                service.registry,
                "get",
                new=AsyncMock(
                    return_value=MagicMock(id=run.agent_id, system_key=None, kind="agent")
                ),
            ),
            patch.object(service.models, "resolve", new=AsyncMock(return_value=_resolved_model())),
            patch.object(service.skills, "resolve_for_agent", new=AsyncMock(return_value=[])),
            patch.object(service.secrets, "resolve_for_bindings", new=AsyncMock(return_value={})),
            patch.object(service.workspaces, "open", new=AsyncMock(return_value=None)),
            patch(f"{RUNNER}.build_agent") as build,
        ):
            build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="continued"))
            segment = await service.resume(_ctx(), run.id)

        assert segment.output == "continued"
        runtime = build.call_args_list[0].kwargs["resources"][SUBAGENT_RUNTIME_RESOURCE]
        assert list(runtime.stash.resuming) == [parked_at]
        # And the replay is told to run that `task` call again, which is what puts
        # the capability in a position to continue the delegate instead of starting
        # one. Without it Pydantic AI refuses the resume as incomplete.
        deferred = build.return_value.agent.run.call_args.kwargs["deferred_tool_results"]
        assert list(deferred.approvals) == [parked_at]


class TestWhoseMonthADelegationCountsTowards:
    """The two totals behaving alike is the bug this pair exists to keep fixed.

    A run has one ledger, so a delegate's tokens are already inside the parent
    run's cost. The organization's total must therefore skip the child row, and
    the agent's total must not - those rows are the only record of what the
    delegate itself cost.
    """

    async def test_an_agents_month_counts_the_runs_it_was_delegated_into(self):
        ctx = _ctx()
        agent_id = uuid.uuid4()

        with patch(
            f"{RUNNER}.agent_run_repo.sum_cost_since", new=AsyncMock(return_value=Decimal("40"))
        ) as total:
            spent = await AgentRunnerService(_db()).monthly_spend(ctx, agent_id=agent_id)

        assert spent == Decimal("40")
        assert total.await_args.kwargs["include_delegations"] is True
        assert total.await_args.kwargs["agent_id"] == agent_id
        assert total.await_args.kwargs["since"] == month_start()

    async def test_the_organizations_month_does_not(self):
        """Counting both would bill the organization twice for one request."""
        with (
            patch(
                "app.services.spend.workflow_run_repo.node_spend_since",
                new=AsyncMock(return_value=Decimal("0.4")),
            ),
            patch(
                "app.services.spend.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("13")),
            ) as total,
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
            # Spend a retention sweep already removed the runs for. Nothing has
            # been purged in these tests, so it contributes nothing (#1420).
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
        ):
            spent = await AgentRunnerService(_db()).monthly_spend(_ctx())

        assert spent == Decimal("13.4")
        # Left to the default rather than asked for: a caller added later gets a
        # total that does not double-count.
        assert "include_delegations" not in total.await_args.kwargs


class TestTheRuntimeIsOptional:
    def test_a_runtime_with_no_recorder_is_a_run_with_nothing_to_write_to(self):
        """A preview resolves no tree and records nothing; the capability offers
        no delegates rather than raising."""
        runtime = SubagentRuntime()

        assert runtime.subagents == ()
        assert runtime.record is None
        assert runtime.named("anything") is None

    def test_a_resolved_specialist_carries_no_agent_to_attribute_a_row_to(self):
        entry = ResolvedSubagent(name="summariser", description="brief", build=MagicMock())

        assert (entry.agent_id, entry.agent_version_id) == (None, None)


class TestADelegateIsBriefedOnWhatItCannotReach:
    """A delegate may bind a personal service the parent does not. Silently
    losing it would have the delegate report failure where the parent could have
    relayed "connect your Notion" - so the delegate's spec gets the same
    paragraph the parent's would, and the parent reads it in the answer."""

    async def test_the_delegates_instructions_name_the_missing_service(self):
        delegate_id = uuid.uuid4()
        pinned = _version(
            delegate_id,
            AgentSpec(
                name="Notion Bot",
                instructions="Search Notion.",
                mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="notion")],
            ),
        )
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )

        with patch(
            f"{RUNNER}.build_toolsets_for_agent",
            new=AsyncMock(
                return_value=ResolvedMcpToolsets(
                    [], [UnavailablePersonalService("notion", "not_connected")]
                )
            ),
        ):
            prepared = await _prepare(spec, versions={pinned.id: pinned})
            built = prepared.built("notion-bot")

        assert built["spec"].instructions.startswith("Search Notion.\n\n")
        assert "has not connected their own Notion" in built["spec"].instructions
        assert built["extra_toolsets"] == []


@pytest.mark.parametrize("asker", ["person", "routine", "publisher"])
@pytest.mark.parametrize("collision", [False, True])
async def test_accessible_catalog_is_limited_to_interactive_member_runs(asker, collision):
    """An unattended routine keeps its reviewed delegates without discovering others."""
    from app.agents.subagent_runtime import ResolvedSubagent

    ctx = _ctx()
    if asker != "person":
        ctx = replace(
            ctx,
            subject_is_publisher_fallback=True,
            routine_id=uuid.uuid4() if asker == "routine" else None,
        )
    service = AgentRunnerService(_db())
    parent_id = uuid.uuid4()
    explicit = SubagentRef(agent_id=uuid.uuid4(), agent_version_id=uuid.uuid4())
    discovered = SubagentRef(agent_id=uuid.uuid4(), agent_version_id=uuid.uuid4())
    spec = AgentSpec(name="Parent", subagents=[explicit])
    config = SubagentsConfig(allow_any_agent=True)
    delegation = MagicMock(ctx=ctx, routine_check=object() if asker == "routine" else None)
    delegation.stash.discovered = {}
    service.registry.get = AsyncMock()
    service.registry.accessible_delegates = AsyncMock(return_value=[discovered])
    service._resolve_delegate = AsyncMock(
        side_effect=[
            ResolvedSubagent(
                name="agent-researcher" if collision else "architect",
                description="Builds agents",
                build=MagicMock(),
            ),
            ResolvedSubagent(name="researcher", description="Research", build=MagicMock()),
        ]
    )
    result = await service._resolve_delegates(
        delegation,
        spec=spec,
        config=config,
        resources={},
        depth_remaining=0,
        depth=0,
        ancestors=frozenset({parent_id}),
    )
    assert result[0].name == ("agent-researcher" if collision else "architect")
    if asker != "person":
        service.registry.accessible_delegates.assert_not_awaited()
        assert len(result) == 1
    else:
        service.registry.accessible_delegates.assert_awaited_once_with(
            ctx, exclude=frozenset({parent_id, explicit.agent_id})
        )
        assert result[1].name == (
            f"agent-{discovered.agent_id}" if collision else "agent-researcher"
        )


async def test_discovered_versions_remain_pinned_and_authorized_when_a_run_resumes():
    from app.services.agent_runner import PausedRunState

    ctx = _ctx()
    service = AgentRunnerService(_db())
    parent_id = uuid.uuid4()
    old = SubagentRef(agent_id=uuid.uuid4(), agent_version_id=uuid.uuid4())
    stored = PausedRunState(
        messages=[], tool_call_ids={}, discovered_delegates={str(parent_id): [old]}
    )
    restored = PausedRunState.model_validate_json(stored.model_dump_json())
    delegation = MagicMock(ctx=ctx, routine_check=None)
    delegation.stash.discovered = restored.discovered_delegates
    service.registry.accessible_delegates = AsyncMock()
    service.registry.get = AsyncMock()
    service._resolve_delegate = AsyncMock(
        return_value=ResolvedSubagent(
            name="coder",
            description="Code",
            build=MagicMock(),
            agent_id=old.agent_id,
            agent_version_id=old.agent_version_id,
        )
    )
    result = await service._resolve_delegates(
        delegation,
        spec=AgentSpec(name="Parent"),
        config=SubagentsConfig(allow_any_agent=True),
        resources={},
        depth_remaining=0,
        depth=0,
        ancestors=frozenset({parent_id}),
    )
    assert result[0].agent_version_id == old.agent_version_id
    service.registry.accessible_delegates.assert_not_awaited()
    service.registry.get.assert_awaited_once_with(ctx, old.agent_id, perm=Perm.AGENTS_RUN)
    service.registry.get.side_effect = AuthorizationError(message="Run grant revoked")
    with pytest.raises(AuthorizationError, match="Run grant revoked"):
        await service._resolve_delegates(
            delegation,
            spec=AgentSpec(name="Parent"),
            config=SubagentsConfig(allow_any_agent=True),
            resources={},
            depth_remaining=0,
            depth=0,
            ancestors=frozenset({parent_id}),
        )


@pytest.mark.parametrize(
    "state",
    [
        "active",
        "routine",
        "removed",
        "archived",
        "anonymous",
        "publisher",
        "role-changed",
        "app-admin-changed",
    ],
)
async def test_discovered_delegate_authorization_reloads_membership_and_retains_key_ceiling(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    from contextlib import asynccontextmanager

    from app.services.agent_runner import _catalog_delegate_access

    ctx = replace(_ctx(), key_scopes=frozenset({Perm.AGENTS_RUN}), api_key_id=uuid.uuid4())
    if state == "anonymous":
        ctx = replace(ctx, user_id=None)
    if state == "publisher":
        ctx = replace(ctx, subject_is_publisher_fallback=True)
    if state == "routine":
        ctx = replace(ctx, subject_is_publisher_fallback=True, routine_id=uuid.uuid4())
    if state == "app-admin-changed":
        ctx = replace(ctx, is_app_admin=True)
    current = replace(
        _ctx(),
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        role="viewer" if state == "role-changed" else ctx.role,
    )
    db = _db()

    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(f"{RUNNER}.get_db_context", session)
    monkeypatch.setattr(
        PrincipalService,
        "for_member",
        AsyncMock(return_value=None if state == "removed" else current),
    )
    agent_id = uuid.uuid4()
    get = AsyncMock(
        return_value=MagicMock(status="archived" if state == "archived" else "published")
    )
    monkeypatch.setattr(AgentRegistryService, "get", get)
    check = _catalog_delegate_access(ctx, agent_id)
    if state not in ("active", "routine"):
        with pytest.raises(AuthorizationError):
            await check()
    else:
        await check()
        refreshed = get.await_args.args[0]
        assert refreshed.role == ctx.role
        assert refreshed.key_scopes == ctx.key_scopes and refreshed.api_key_id == ctx.api_key_id


@pytest.mark.security
@pytest.mark.parametrize("run_is_app_admin", [False, True])
async def test_discovered_delegate_authorization_only_refuses_a_lost_app_admin_flag(
    monkeypatch: pytest.MonkeyPatch, run_is_app_admin: bool
) -> None:
    """A deployment admin chatting over the socket runs with their role alone.

    The socket builds its context from the membership row and leaves
    `is_app_admin` unset, so re-reading the member now answered "authority
    changed" for the first user of every deployment. Only an admin flag the run
    held and has since lost may refuse; one it never held changes nothing.
    """
    from contextlib import asynccontextmanager

    from app.services.agent_runner import _catalog_delegate_access

    ctx = replace(_ctx(), is_app_admin=run_is_app_admin)
    db = _db()

    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(f"{RUNNER}.get_db_context", session)
    monkeypatch.setattr(
        "app.repositories.member.get_active",
        AsyncMock(return_value=MagicMock(role=ctx.role)),
    )
    user = MagicMock(is_app_admin=True)
    monkeypatch.setattr("app.repositories.user.get_by_id", AsyncMock(return_value=user))
    get = AsyncMock(return_value=MagicMock(status="published"))
    monkeypatch.setattr(AgentRegistryService, "get", get)
    check = _catalog_delegate_access(ctx, uuid.uuid4())

    await check()

    assert get.await_args.args[0].is_app_admin is run_is_app_admin
    user.is_app_admin = False
    if run_is_app_admin:
        with pytest.raises(AuthorizationError, match="authority changed"):
            await check()
    else:
        await check()


@pytest.mark.security
async def test_discovered_delegate_authorization_keeps_deferred_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A deferred job bag must not become a live REQUEST principal on re-admit."""
    from contextlib import asynccontextmanager

    from app.services.agent_runner import _catalog_delegate_access
    from app.services.authz import PrincipalService

    ctx = replace(_ctx(), is_app_admin=True, execution="job")
    db = _db()

    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(f"{RUNNER}.get_db_context", session)
    monkeypatch.setattr(
        PrincipalService,
        "for_member",
        AsyncMock(
            return_value=replace(
                _ctx(),
                user_id=ctx.user_id,
                organization_id=ctx.organization_id,
                role=ctx.role,
                is_app_admin=True,
                execution="request",
            )
        ),
    )
    get = AsyncMock(return_value=MagicMock(status="published"))
    monkeypatch.setattr(AgentRegistryService, "get", get)
    await _catalog_delegate_access(ctx, uuid.uuid4())()

    refreshed = get.await_args.args[0]
    assert refreshed.execution == "job"
    assert refreshed.is_app_admin is True
    assert PrincipalService.app_admin_bypass_for(refreshed) is False


@pytest.mark.security
@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize(
    "surface", [RunSurface.SLACK, RunSurface.MATTERMOST, RunSurface.TEAMS, RunSurface.TELEGRAM]
)
@pytest.mark.parametrize("approval", ["never", "required"])
async def test_root_and_inline_mirage_keep_authored_approval_in_channels(
    surface: RunSurface, linked: bool, approval: Literal["never", "required"]
) -> None:
    from app.agents.capabilities import get
    from app.agents.capabilities.approval import approval_required_tools

    tools = get("mirage").tool_ids
    specialist = _specialist(
        capabilities=[
            {
                "id": "mirage",
                "approval": approval,
                "tool_approval": dict.fromkeys(tools, approval),
                "config": {"mounts": [{"path": "/data/", "backend": "ram"}]},
            }
        ]
    )
    prepared = await _prepare(
        _delegating(
            inline=[specialist],
            capabilities=[binding.model_dump() for binding in specialist.capabilities],
        ),
        surface=surface,
        acts_for_sender=linked,
    )
    built = prepared.built("summariser")["spec"]
    expected = tools if approval == "required" else frozenset()
    assert approval_required_tools(built) == expected
    assert approval_required_tools(prepared.build.call_args_list[0].args[0]) == expected


@pytest.mark.parametrize("coding", [False, True])
async def test_a_local_published_delegate_requests_the_root_runs_computer(coding: bool):
    child_id = uuid.uuid4()
    child = AgentSpec(
        name="Local child",
        instructions="Work locally",
        capabilities=[
            CapabilityBindingSpec(
                id="coding_agent" if coding else "sandbox",
                config={"runs_on": "this_computer"} if coding else {"backend": "local"},
            )
        ],
    )
    version = _version(child_id, child)
    asked: list[ComputerAccessRequest] = []

    async def consent(request: ComputerAccessRequest) -> bool:
        asked.append(request)
        return True

    prepared = await _prepare(
        _delegating(subagents=[SubagentRef(agent_id=child_id, agent_version_id=version.id)]),
        versions={version.id: version},
        request_computer_access=consent,
    )
    built = prepared.built("local-child")
    assert not built["spec"].capabilities
    [capability] = [
        cap for cap in built["extra_capabilities"] if isinstance(cap, RequestComputerOnUse)
    ]
    await capability._request(MagicMock(), "Read local files")
    assert asked == [ComputerAccessRequest(reason="Read local files", coding=coding)]
    assert prepared.runtime.subagents[0].workspace == "none"


@pytest.mark.parametrize("coding", [False, True])
async def test_nested_local_delegates_use_the_approved_root_device_not_the_cloud_parent(
    coding: bool,
):
    child_id, middle_id = uuid.uuid4(), uuid.uuid4()
    child = AgentSpec(
        name="Local child",
        instructions="Work locally",
        capabilities=[
            CapabilityBindingSpec(
                id="coding_agent" if coding else "sandbox",
                config={"runs_on": "this_computer"} if coding else {"backend": "local"},
            )
        ],
    )
    version = _version(child_id, child)
    middle = _version(
        middle_id,
        _delegating(
            name="Cloud middle",
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=version.id)],
            max_depth=2,
        ),
    )
    device = MagicMock(spec=Workspace)
    device.backend = DeviceWorkspace(
        uuid.uuid4(), uuid.uuid4(), LocalTarget(folder="/approved", mode="full_access")
    )
    prepared = await _prepare(
        _delegating(
            subagents=[SubagentRef(agent_id=middle_id, agent_version_id=middle.id)], max_depth=2
        ),
        versions={version.id: version, middle.id: middle},
        workspace=device,
    )
    middle_built = prepared.built("cloud-middle")
    assert WORKSPACE_RESOURCE not in middle_built["resources"]
    assert prepared.runtime.subagents[0].workspace == "none"
    built = prepared.built("cloud-middle", "local-child")
    assert built["resources"][WORKSPACE_RESOURCE] is device
    assert built["spec"].capabilities[0].id == ("coding_agent" if coding else "sandbox")
    assert not any(isinstance(cap, RequestComputerOnUse) for cap in built["extra_capabilities"])
    nested = middle_built["resources"][SUBAGENT_RUNTIME_RESOURCE]
    assert nested.subagents[0].workspace is device


@pytest.mark.parametrize("mode", ["read_only", "workspace_write"])
async def test_a_coding_delegate_can_upgrade_an_existing_restricted_folder(mode):
    child_id = uuid.uuid4()
    child = AgentSpec(
        name="Coder",
        instructions="Work locally",
        capabilities=[
            CapabilityBindingSpec(id="coding_agent", config={"runs_on": "this_computer"})
        ],
    )
    version = _version(child_id, child)
    device = MagicMock(spec=Workspace)
    device.backend = DeviceWorkspace(
        uuid.uuid4(), uuid.uuid4(), LocalTarget(folder="/approved", mode=mode)
    )
    consent = AsyncMock(return_value=True)
    prepared = await _prepare(
        _delegating(subagents=[SubagentRef(agent_id=child_id, agent_version_id=version.id)]),
        versions={version.id: version},
        workspace=device,
        request_computer_access=consent,
    )
    built = prepared.built("coder")
    assert not built["spec"].capabilities
    [capability] = [
        cap for cap in built["extra_capabilities"] if isinstance(cap, RequestComputerOnUse)
    ]
    await capability._request(MagicMock(), "Run the coding delegate")
    consent.assert_awaited_once_with(
        ComputerAccessRequest(reason="Run the coding delegate", coding=True)
    )
    assert prepared.runtime.subagents[0].workspace is device


async def test_a_delegate_consent_target_enables_the_sandboxless_root_before_workspace_opening():
    from app.services.sandbox_workspace import sandbox_config

    child_id = uuid.uuid4()
    version = _version(
        child_id,
        AgentSpec(
            name="Local child",
            capabilities=[CapabilityBindingSpec(id="sandbox", config={"backend": "local"})],
        ),
    )
    root = _delegating(subagents=[SubagentRef(agent_id=child_id, agent_version_id=version.id)])
    assert sandbox_config(root) is None
    device = MagicMock(spec=Workspace)
    device.backend = DeviceWorkspace(uuid.uuid4(), uuid.uuid4(), LocalTarget(folder="/approved"))
    prepared = await _prepare(
        root,
        versions={version.id: version},
        workspace=device,
        local=LocalTarget(folder="/approved"),
    )
    assert sandbox_config(prepared.opened.call_args.args[0]) is not None
    assert prepared.built("local-child")["resources"][WORKSPACE_RESOURCE] is device
    assert sandbox_config(root) is None


@pytest.mark.parametrize("coding", [False, True])
async def test_an_unattended_local_delegate_has_no_human_consent_callback(coding: bool):
    child_id = uuid.uuid4()
    version = _version(
        child_id,
        AgentSpec(
            name="Local child",
            capabilities=[
                CapabilityBindingSpec(
                    id="coding_agent" if coding else "sandbox",
                    config={"runs_on": "this_computer"} if coding else {"backend": "local"},
                )
            ],
        ),
    )
    prepared = await _prepare(
        _delegating(subagents=[SubagentRef(agent_id=child_id, agent_version_id=version.id)]),
        versions={version.id: version},
    )
    assert prepared.runtime.subagents[0].workspace == ("none" if coding else "own")
    built = prepared.built("local-child")
    assert not any(isinstance(cap, RequestComputerOnUse) for cap in built["extra_capabilities"])
    assert WORKSPACE_RESOURCE not in built["resources"]


@pytest.mark.parametrize("shared", [False, True])
async def test_delegates_inherit_only_shared_computer_requirements_before_consent(shared: bool):
    async def consent(request: ComputerAccessRequest) -> bool:
        return False

    root = _delegating(
        inline=[_specialist()],
        share=["sandbox"] if shared else [],
        capabilities=[{"id": "sandbox", "config": {"backend": "local"}}],
    )
    prepared = await _prepare(root, request_computer_access=consent)
    root_spec = prepared.build.call_args_list[0].args[0]
    assert not any(binding.id == "sandbox" for binding in root_spec.capabilities)
    built = prepared.built("summariser")
    assert not any(binding.id == "sandbox" for binding in built["spec"].capabilities)
    asking = [cap for cap in built["extra_capabilities"] if isinstance(cap, RequestComputerOnUse)]
    assert len(asking) == int(shared)
    assert prepared.runtime.subagents[0].workspace == "none"


async def test_nested_delegates_retain_an_inherited_shared_computer_requirement():
    async def consent(request: ComputerAccessRequest) -> bool:
        return False

    child_id = uuid.uuid4()
    version = _version(
        child_id, _delegating(name="Middle", inline=[_specialist()], share=["sandbox"])
    )
    prepared = await _prepare(
        _delegating(
            subagents=[SubagentRef(agent_id=child_id, agent_version_id=version.id)],
            max_depth=2,
            share=["sandbox"],
            capabilities=[{"id": "sandbox", "config": {"backend": "local"}}],
        ),
        versions={version.id: version},
        request_computer_access=consent,
    )
    built = prepared.built("middle", "summariser")
    assert not built["spec"].capabilities
    assert any(isinstance(cap, RequestComputerOnUse) for cap in built["extra_capabilities"])


@pytest.mark.security
@pytest.mark.parametrize("nested", [False, True])
async def test_personal_mcp_delegation_keeps_the_same_subject_and_call_guard_in_a_delegate(
    nested: bool,
):
    from pydantic_ai.toolsets import FunctionToolset

    from app.agents.mcp import AuthorityChecked

    ctx = replace(
        _ctx(),
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.AGENTS_RUN, Perm.MCP_PERSONAL_USE}),
    )
    delegate_id = uuid.uuid4()
    pinned = _version(
        delegate_id,
        AgentSpec(
            name="personal-reader",
            mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="notion")],
        ),
    )
    versions = {pinned.id: pinned}
    if nested:
        middle_id = uuid.uuid4()
        middle = _version(
            middle_id,
            _delegating(
                name="Middle",
                subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)],
            ),
        )
        versions[middle.id] = middle
        spec = _delegating(
            max_depth=2, subagents=[SubagentRef(agent_id=middle_id, agent_version_id=middle.id)]
        )
    else:
        spec = _delegating(
            subagents=[SubagentRef(agent_id=delegate_id, agent_version_id=pinned.id)]
        )
    check = AsyncMock()
    with (
        patch(f"{RUNNER}._personal_mcp_check", return_value=check),
        patch(
            f"{RUNNER}.build_toolsets_for_agent",
            new=AsyncMock(return_value=ResolvedMcpToolsets([FunctionToolset()], [])),
        ) as tools,
        patch.object(AgentRunnerService, "_add_mirage_terminal", new=AsyncMock()) as terminal,
    ):
        prepared = await _prepare(spec, ctx=ctx, versions=versions)
        built = (
            prepared.built("middle", "personal-reader")
            if nested
            else prepared.built("personal-reader")
        )
    assert all(call.kwargs["sender_user_id"] == ctx.user_id for call in tools.await_args_list)
    subject = tools.await_args_list[0].kwargs["identity_subject"]
    assert subject.user_id == ctx.user_id
    assert all(call.kwargs["identity_subject"] is subject for call in tools.await_args_list)
    delegate_tools = next(
        call.kwargs for call in tools.await_args_list if call.kwargs["agent_id"] == delegate_id
    )
    assert delegate_tools["identity_agent_name"] == "personal-reader"
    wrapped = built["extra_toolsets"][0]
    assert isinstance(wrapped, AuthorityChecked)
    assert prepared.prepared.admitted_as.personal_mcp_key_id == ctx.api_key_id
    check.reset_mock()
    await wrapped.check()
    check.assert_awaited_once()
    assert all(call.kwargs["person_id"] is None for call in terminal.await_args_list)


@dataclass
class _PersonalModels:
    profiles: dict[uuid.UUID, ModelProfile]
    keys: dict[tuple[uuid.UUID, uuid.UUID, str, str], PersonalModelKey]

    def profile(self, endpoint: str = "https://gateway.example/v1") -> ModelProfile:
        from app.db.models.credential import ModelProfile

        profile = ModelProfile(
            id=uuid.uuid4(),
            label=f"Personal {len(self.profiles)}",
            provider="openai",
            model="gpt-4.1",
            base_url=endpoint,
            params={},
            fallback_profile_ids=[],
            api="chat",
            region=None,
            context_length=128000,
        )
        self.profiles[profile.id] = profile
        return profile

    def connect(self, ctx: AuthContext, profile: ModelProfile, value: str) -> None:
        from app.core.secret_kinds import ApiKeySecret, seal_secret
        from app.core.vault import VaultScope
        from app.db.models.personal_model_key import PersonalModelKey

        assert ctx.user_id is not None
        sealed = seal_secret(ApiKeySecret(api_key=value), scope=VaultScope.user(ctx.user_id))
        self.keys[(ctx.organization_id, ctx.user_id, profile.provider, profile.base_url or "")] = (
            PersonalModelKey(
                id=uuid.uuid4(), sealed_secret=sealed.ciphertext, key_version=sealed.key_version
            )
        )


@pytest.fixture
def personal_models(monkeypatch: pytest.MonkeyPatch) -> _PersonalModels:
    from sqlalchemy.ext.asyncio import AsyncSession

    held = _PersonalModels({}, {})

    async def profile_for_organization(
        organization_id: uuid.UUID, *, profile_id: uuid.UUID | None
    ) -> ModelProfile:
        assert profile_id is not None
        return held.profiles[profile_id]

    async def key(
        db: AsyncSession,
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        provider: str,
        endpoint: str,
    ) -> PersonalModelKey | None:
        return held.keys.get((organization_id, user_id, provider, endpoint))

    monkeypatch.setattr(
        "app.services.model_profile.ModelProfileService.profile_for_organization",
        AsyncMock(side_effect=profile_for_organization),
    )
    monkeypatch.setattr("app.services.personal_model_key.key_repo.get", AsyncMock(side_effect=key))
    return held


@pytest.mark.security
async def test_nested_personal_delegates_use_each_members_own_connection(
    personal_models: _PersonalModels,
) -> None:
    from app.core.secret_kinds import ApiKeySecret

    first = replace(_ctx(), role=OrgRoleName.MEMBER)
    second = replace(first, user_id=uuid.uuid4())
    parent_profile = personal_models.profile()
    child_profile = parent_profile
    child_id, leaf_id = uuid.uuid4(), uuid.uuid4()
    leaf = _version(
        leaf_id,
        AgentSpec(name="Leaf", model_profile_id=child_profile.id, model_credential_mode="personal"),
    )
    middle = _version(
        child_id,
        _delegating(
            name="Middle",
            model_profile_id=child_profile.id,
            model_credential_mode="personal",
            subagents=[SubagentRef(agent_id=leaf_id, agent_version_id=leaf.id)],
        ),
    )
    parent = _delegating(
        model_profile_id=parent_profile.id,
        model_credential_mode="personal",
        max_depth=2,
        subagents=[SubagentRef(agent_id=child_id, agent_version_id=middle.id)],
    )
    for ctx, value in [(first, "first-private-key"), (second, "second-private-key")]:
        personal_models.connect(ctx, parent_profile, value)
        prepared = await _prepare(
            parent, ctx=ctx, surface=RunSurface.WEB, versions={middle.id: middle, leaf.id: leaf}
        )
        for path in [("middle",), ("middle", "leaf")]:
            model = prepared.built(*path)["model"]
            assert isinstance(model.credential.secret, ApiKeySecret)
            assert model.credential.secret.api_key.get_secret_value() == value
            assert model.profile_id == child_profile.id
            assert model.credential.base_url == child_profile.base_url
            assert model.fallbacks == []
        prepared.resolved.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("personal_parent", [False, True])
async def test_a_saved_delegate_key_does_not_replace_the_chat_models_consent(
    personal_models: _PersonalModels,
    personal_parent: bool,
) -> None:
    ctx = _ctx()
    parent_profile = personal_models.profile()
    child_profile = personal_models.profile("https://other-gateway.example/v1")
    personal_models.connect(ctx, parent_profile, "parent-key")
    personal_models.connect(ctx, child_profile, "unapproved-delegate-key")
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(
            name="Specialist", model_profile_id=child_profile.id, model_credential_mode="personal"
        ),
    )
    parent = _delegating(
        model_profile_id=parent_profile.id,
        model_credential_mode="personal" if personal_parent else "organization",
        subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
    )
    with pytest.raises(BadRequestError) as refused:
        await _prepare(parent, ctx=ctx, surface=RunSurface.WEB, versions={child.id: child})
    assert refused.value.code == "PERSONAL_MODEL_CONSENT"
    assert "unapproved-delegate-key" not in str(refused.value)


@pytest.mark.security
@pytest.mark.parametrize("code", ["PERSONAL_MODEL_KEY_REQUIRED", "PERSONAL_MODEL_PROFILE"])
async def test_delegate_key_refusals_explain_missing_keys_and_preserve_other_errors(
    personal_models: _PersonalModels,
    code: str,
) -> None:
    ctx = _ctx()
    profile = personal_models.profile()
    personal_models.connect(ctx, profile, "parent-key")
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(
            name="Private reader", model_profile_id=profile.id, model_credential_mode="personal"
        ),
    )
    root = _delegating(
        model_profile_id=profile.id,
        model_credential_mode="personal",
        subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
    )
    from app.services.personal_model_key import PersonalModelKeyService

    original = PersonalModelKeyService.resolve
    failure = AuthorizationError(
        message="Personal profile unavailable", code=code, details={"reason": "unavailable"}
    )
    calls = 0

    async def resolve(
        service: PersonalModelKeyService, context: AuthContext, chosen: ModelProfile
    ) -> ModelRequestSpec:
        nonlocal calls
        calls += 1
        if calls == 1:
            return await original(service, context, chosen)
        raise failure

    with (
        patch.object(PersonalModelKeyService, "resolve", resolve),
        pytest.raises(AuthorizationError) as refused,
    ):
        await _prepare(root, ctx=ctx, surface=RunSurface.WEB, versions={child.id: child})
    assert refused.value.code == code
    assert refused.value.details == failure.details
    if code == "PERSONAL_MODEL_KEY_REQUIRED":
        assert "Private reader" in refused.value.message
        assert profile.label in refused.value.message
        assert "Connect your own model API key" in refused.value.message
    else:
        assert refused.value is failure
    assert "parent-key" not in str(refused.value)


async def test_inline_and_dynamic_specialists_keep_the_personal_model_contract(
    personal_models: _PersonalModels,
) -> None:
    from app.core.secret_kinds import ApiKeySecret

    ctx = _ctx()
    profile = personal_models.profile()
    personal_models.connect(ctx, profile, "specialists-private")
    prepared = await _prepare(
        _delegating(
            model_profile_id=profile.id,
            model_credential_mode="personal",
            inline=[_specialist()],
            allow_dynamic=True,
        ),
        ctx=ctx,
        surface=RunSurface.WEB,
    )
    assert prepared.runtime.dynamic is not None
    assert prepared.runtime.dynamic.allowed_models == (profile.label,)
    for built in [prepared.built("summariser"), prepared.invented(model=profile.label)]:
        assert built["spec"].model_credential_mode == "personal"
        secret = built["model"].credential.secret
        assert isinstance(secret, ApiKeySecret)
        assert secret.api_key.get_secret_value() == "specialists-private"
        assert built["model"].profile_id == profile.id
    prepared.resolved.assert_not_awaited()
    prepared.list_profiles.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("surface", [RunSurface.API, RunSurface.SLACK, RunSurface.SCHEDULE])
async def test_organization_parent_cannot_lend_a_personal_delegate_to_another_surface(
    personal_models: _PersonalModels,
    surface: RunSurface,
) -> None:
    ctx = _ctx()
    profile = personal_models.profile()
    personal_models.connect(ctx, profile, "web-only")
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(name="Personal", model_profile_id=profile.id, model_credential_mode="personal"),
    )
    with pytest.raises(BadRequestError, match="signed-in web chat"):
        await _prepare(
            _delegating(subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)]),
            ctx=ctx,
            surface=surface,
            versions={child.id: child},
        )


@pytest.mark.security
@pytest.mark.parametrize("revoked", [False, True])
async def test_resume_rechecks_the_original_owners_delegate_key_not_the_approvers(
    personal_models: _PersonalModels,
    revoked: bool,
) -> None:
    from app.core.secret_kinds import ApiKeySecret
    from tests.test_agent_runner import _parked_run

    owner = _ctx()
    approver = replace(owner, user_id=uuid.uuid4())
    profile = personal_models.profile()
    personal_models.connect(owner, profile, "original-owner-key")
    personal_models.connect(approver, profile, "never-borrow-approver-key")
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(name="Personal", model_profile_id=profile.id, model_credential_mode="personal"),
    )
    spec = _delegating(
        model_credential_mode="personal",
        model_profile_id=profile.id,
        subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)],
    )
    run = _parked_run(
        organization_id=owner.organization_id,
        user_id=owner.user_id,
        initiated_by_publisher_fallback=False,
        surface=RunSurface.WEB.value,
        paused_state={
            "messages": [],
            "tool_call_ids": {},
            "admitted_as": {"audience_user_id": str(owner.user_id)},
        },
    )
    version = _version(run.agent_id, spec)
    if revoked:
        personal_models.keys.pop(
            (owner.organization_id, owner.user_id, profile.provider, profile.base_url or "")
        )
    service = AgentRunnerService(_db())

    async def get_version(
        db: object, version_id: uuid.UUID, *, organization_id: uuid.UUID
    ) -> MagicMock:
        return child if version_id == child.id else version

    with (
        patch(f"{RUNNER}.agent_run_repo.claim_parked_run", AsyncMock(return_value=run)),
        patch(f"{RUNNER}.agent_run_repo.list_approvals_for_run", AsyncMock(return_value=[])),
        patch(f"{RUNNER}.agent_run_repo.mark_running", AsyncMock()),
        patch(f"{RUNNER}.agent_run_repo.finish_run", AsyncMock()),
        patch(f"{RUNNER}.agent_repo.get_version", AsyncMock(side_effect=get_version)),
        patch(
            f"{RUNNER}.agent_repo.get",
            AsyncMock(return_value=_agent_row(child_id, slug="personal")),
        ),
        patch.object(
            service.registry, "get", AsyncMock(return_value=_agent_row(run.agent_id, slug="parent"))
        ),
        patch.object(service.models, "resolve", AsyncMock(return_value=_resolved_model())),
        patch.object(service.skills, "resolve_for_agent", AsyncMock(return_value=[])),
        patch.object(service.secrets, "resolve_for_bindings", AsyncMock(return_value={})),
        patch.object(service.workspaces, "open", AsyncMock(return_value=None)),
        patch(f"{RUNNER}.build_agent") as build,
    ):
        build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="continued"))
        if revoked:
            with pytest.raises(AuthorizationError) as refused:
                await service.resume(approver, run.id)
            assert refused.value.code == "PERSONAL_MODEL_KEY_REQUIRED"
            build.assert_not_called()
        else:
            segment = await service.resume(approver, run.id)
            assert segment.output == "continued"
            runtime = build.call_args_list[0].kwargs["resources"][SUBAGENT_RUNTIME_RESOURCE]
            entry = runtime.named("personal")
            assert entry is not None
            entry.build()
            model = build.call_args.args[1]
            assert isinstance(model.credential.secret, ApiKeySecret)
            assert model.credential.secret.api_key.get_secret_value() == "original-owner-key"


@pytest.mark.security
@pytest.mark.parametrize("reason", ["public_input", "impersonation"])
async def test_a_web_parent_cannot_spend_a_personal_delegates_key_without_its_owner(
    personal_models: _PersonalModels,
    reason: str,
) -> None:
    from app.agents.audience import acting_impersonated

    ctx = _ctx()
    profile = personal_models.profile()
    personal_models.connect(ctx, profile, "do-not-spend")
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(name="Personal", model_profile_id=profile.id, model_credential_mode="personal"),
    )
    parent = _delegating(subagents=[SubagentRef(agent_id=child_id, agent_version_id=child.id)])
    with (
        acting_impersonated(reason == "impersonation"),
        pytest.raises((AuthorizationError, BadRequestError)) as refused,
    ):
        await _prepare(
            parent,
            ctx=ctx,
            surface=RunSurface.WEB,
            public_origin=reason == "public_input",
            versions={child.id: child},
        )
    assert "do-not-spend" not in str(refused.value)
    assert refused.value.code != "PERSONAL_MODEL_KEY_REQUIRED"


@pytest.mark.security
@pytest.mark.parametrize("surface", [RunSurface.API, RunSurface.WEB])
async def test_discovery_skips_personal_models_that_the_root_did_not_authorize(
    surface: RunSurface,
) -> None:
    ctx = _ctx()
    if surface is RunSurface.API:
        ctx = replace(
            ctx,
            api_key_id=uuid.uuid4(),
            key_scopes=frozenset({Perm.AGENTS_RUN, Perm.MCP_PERSONAL_USE}),
        )
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(
            name="Unapproved",
            model_profile_id=uuid.uuid4(),
            model_credential_mode="personal",
        ),
    )
    ref = SubagentRef(agent_id=child_id, agent_version_id=child.id)
    root = _delegating()
    root.capabilities[0].config["allow_any_agent"] = True
    with (
        patch.object(AgentRegistryService, "accessible_delegates", AsyncMock(return_value=[ref])),
        patch.object(AgentRegistryService, "get", AsyncMock()),
    ):
        prepared = await _prepare(
            root,
            ctx=ctx,
            surface=surface,
            versions={child.id: child},
        )
    assert prepared.runtime.named("agent-unapproved") is None
    assert prepared.resolved.await_count == 1


@pytest.mark.security
async def test_discovery_does_not_hide_other_model_configuration_errors() -> None:
    child_id = uuid.uuid4()
    profile = _profile(UNUSABLE_PROFILE)
    child = _version(child_id, AgentSpec(name="Broken", model_profile_id=profile.id))
    ref = SubagentRef(agent_id=child_id, agent_version_id=child.id)
    root = _delegating()
    root.capabilities[0].config["allow_any_agent"] = True
    with (
        patch.object(AgentRegistryService, "accessible_delegates", AsyncMock(return_value=[ref])),
        patch.object(AgentRegistryService, "get", AsyncMock()),
        pytest.raises(BadRequestError, match="no key configured"),
    ):
        await _prepare(root, versions={child.id: child}, profiles=[profile])


@pytest.mark.security
@pytest.mark.parametrize("owner_access", [True, False])
async def test_api_resume_does_not_borrow_the_approvers_discovered_delegate_grant(
    owner_access: bool,
) -> None:
    from collections.abc import AsyncIterator
    from contextlib import asynccontextmanager

    from app.services.agent_runner import ApiKeyService
    from tests.test_agent_runner import _parked_run

    owner = replace(
        _ctx(),
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.AGENTS_RUN, Perm.MCP_PERSONAL_USE}),
    )
    approver = replace(_ctx(), organization_id=owner.organization_id)
    child_id = uuid.uuid4()
    child = _version(
        child_id,
        AgentSpec(
            name="Private reader",
            mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="notion")],
        ),
    )
    spec = AgentSpec(
        name="Parent",
        capabilities=[
            CapabilityBindingSpec(id=DELEGATION_CAPABILITY_ID, config={"allow_any_agent": True})
        ],
    )
    run = _parked_run(
        organization_id=owner.organization_id,
        user_id=owner.user_id,
        initiated_by_publisher_fallback=False,
        key_scopes=[Perm.AGENTS_RUN.value, Perm.MCP_PERSONAL_USE.value],
    )
    run.paused_state = {
        "messages": [],
        "tool_call_ids": {},
        "admitted_as": {"personal_mcp_key_id": str(owner.api_key_id)},
        "discovered_delegates": {
            str(run.agent_id): [
                {
                    "agent_id": str(child_id),
                    "agent_version_id": str(child.id),
                }
            ]
        },
    }
    version = _version(run.agent_id, spec)
    service = AgentRunnerService(_db())
    accesses: list[tuple[uuid.UUID | None, uuid.UUID]] = []

    async def get(context: AuthContext, agent_id: uuid.UUID, *, perm: Perm) -> MagicMock:
        accesses.append((context.user_id, agent_id))
        if context.user_id == owner.user_id and agent_id == child_id and not owner_access:
            raise AuthorizationError(message="Original owner's delegate grant revoked")
        return _agent_row(agent_id, slug="private-reader" if agent_id == child_id else "parent")

    async def get_version(
        db: object, version_id: uuid.UUID, *, organization_id: uuid.UUID
    ) -> MagicMock:
        return child if version_id == child.id else version

    @asynccontextmanager
    async def session() -> AsyncIterator[MagicMock]:
        yield _db()

    with (
        patch(f"{RUNNER}.get_db_context", session),
        patch.object(ApiKeyService, "personal_mcp_context", AsyncMock(return_value=owner)),
        patch.object(AgentRegistryService, "get", AsyncMock(side_effect=get)),
        patch(f"{RUNNER}.agent_run_repo.claim_parked_run", AsyncMock(return_value=run)),
        patch(f"{RUNNER}.agent_run_repo.list_approvals_for_run", AsyncMock(return_value=[])),
        patch(f"{RUNNER}.agent_run_repo.mark_running", AsyncMock()),
        patch(f"{RUNNER}.agent_run_repo.finish_run", AsyncMock()),
        patch(f"{RUNNER}.agent_repo.get_version", AsyncMock(side_effect=get_version)),
        patch(
            f"{RUNNER}.agent_repo.get",
            AsyncMock(return_value=_agent_row(child_id, slug="private-reader")),
        ),
        patch.object(service.models, "resolve", AsyncMock(return_value=_resolved_model())),
        patch.object(service.skills, "resolve_for_agent", AsyncMock(return_value=[])),
        patch.object(service.secrets, "resolve_for_bindings", AsyncMock(return_value={})),
        patch.object(service.workspaces, "open", AsyncMock(return_value=None)),
        patch(
            f"{RUNNER}.build_toolsets_for_agent",
            AsyncMock(return_value=ResolvedMcpToolsets([], [])),
        ) as tools,
        patch(f"{RUNNER}.build_agent") as build,
    ):
        build.return_value.agent.run = AsyncMock(return_value=MagicMock(output="continued"))
        if owner_access:
            result = await service.resume(approver, run.id)
            assert result.output == "continued"
            assert tools.await_args.kwargs["sender_user_id"] == owner.user_id
        else:
            with pytest.raises(AuthorizationError, match="Original owner's delegate grant revoked"):
                await service.resume(approver, run.id)
            # The root has no personal tools; the delegate must fail before opening any.
            assert tools.await_count == 1
            build.assert_not_called()
    assert (approver.user_id, child_id) in accesses
    assert (owner.user_id, child_id) in accesses


@pytest.mark.security
@pytest.mark.parametrize("root_personal", [False, True])
@pytest.mark.parametrize("nested_rejection", [False, True])
async def test_skipped_discovery_restores_personal_mcp_authority_for_the_remaining_tree(
    root_personal: bool,
    nested_rejection: bool,
) -> None:
    from pydantic_ai.toolsets import FunctionToolset

    ctx = replace(
        _ctx(),
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.AGENTS_RUN, Perm.MCP_PERSONAL_USE}),
    )
    candidate_id, leaf_id = uuid.uuid4(), uuid.uuid4()
    leaf = _version(
        leaf_id,
        AgentSpec(
            name="Unreachable MCP",
            mcp_servers=[PersonalMcpServerRef(account="personal", catalog_key="notion")],
        ),
    )
    candidate_spec = _delegating(
        name="Unapproved", model_credential_mode="personal", model_profile_id=uuid.uuid4()
    )
    candidate_spec.capabilities[0].config["allow_any_agent"] = True
    versions = {leaf.id: leaf}
    if nested_rejection:
        middle_id, refused_id = uuid.uuid4(), uuid.uuid4()
        middle_spec = _delegating(name="Middle")
        middle_spec.capabilities[0].config["allow_any_agent"] = True
        middle = _version(middle_id, middle_spec)
        refused = _version(
            refused_id,
            AgentSpec(
                name="Unapproved leaf",
                model_credential_mode="personal",
                model_profile_id=uuid.uuid4(),
            ),
        )
        versions.update({middle.id: middle, refused.id: refused})
        candidate_spec = _delegating(
            name="Unapproved",
            max_depth=2,
            subagents=[
                SubagentRef(agent_id=middle_id, agent_version_id=middle.id),
                SubagentRef(agent_id=refused_id, agent_version_id=refused.id),
            ],
        )
    candidate = _version(candidate_id, candidate_spec)
    versions[candidate.id] = candidate
    root = _delegating(max_depth=3)
    root.capabilities[0].config["allow_any_agent"] = True
    if root_personal:
        root.mcp_servers = [PersonalMcpServerRef(account="personal", catalog_key="notion")]

    async def accessible(
        context: AuthContext, *, exclude: frozenset[uuid.UUID]
    ) -> list[SubagentRef]:
        target = leaf if candidate_id in exclude else candidate
        return [SubagentRef(agent_id=target.agent_id, agent_version_id=target.id)]

    check = AsyncMock()
    with (
        patch(f"{RUNNER}._personal_mcp_check", return_value=check),
        patch.object(
            AgentRegistryService, "accessible_delegates", AsyncMock(side_effect=accessible)
        ),
        patch.object(AgentRegistryService, "get", AsyncMock()),
        patch(
            f"{RUNNER}.build_toolsets_for_agent",
            AsyncMock(return_value=ResolvedMcpToolsets([FunctionToolset()], [])),
        ),
    ):
        prepared = await _prepare(root, ctx=ctx, versions=versions)
        assert prepared.runtime.named("agent-unapproved") is None
        assert prepared.prepared.admitted_as.personal_mcp_key_id == (
            ctx.api_key_id if root_personal else None
        )
        check.reset_mock()
        await prepared.build.call_args_list[0].kwargs["extra_toolsets"][0].check()
        if root_personal:
            check.assert_awaited_once_with(delegates=frozenset())
        else:
            check.assert_not_awaited()
