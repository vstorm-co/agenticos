"""Tests for per-agent tool names and descriptions.

A tool's description is the last thing a model reads before deciding to act, and
its name is read alongside it - so both are per-agent settings rather than
properties of the code that wrote the tool.

The half of this that matters is not cosmetic. Approval is keyed on a tool's
stable id, the gate matches the name the model called, and once a binding can
rename a tool those are different strings. Resolve it the wrong way and a gated,
side-effecting tool runs unapproved with nothing reporting it - which is why
`TestARenamedToolIsStillGated` drives a real agent through a real rename rather
than asserting on a set of strings.
"""

import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import (
    DeferredToolRequests,
    DeferredToolResults,
    ToolApproved,
    ToolDefinition,
)
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from app.agents.capabilities import (
    REGISTRY,
    CapabilityBuildContext,
    CapabilityToolInfo,
    ToolOverrides,
    load_builtins,
    register,
)
from app.agents.capabilities import get as get_capability
from app.agents.capabilities.approval import ApprovalGranted, approval_required_tools
from app.agents.capabilities.context import CONTEXT_FILES_RESOURCE
from app.agents.factory import build_agent
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.spec import AgentSpec
from app.core.secret_kinds import ApiKeySecret
from app.db.models.context import ContextFile
from app.services.agent_runner import ApprovalChannel
from app.services.integrations.catalog import PRODUCTS

SIDE_EFFECTING = "test_overridable_action"
SIDE_EFFECTING_TOOL = "do_the_thing"


@pytest.fixture(autouse=True)
def _builtins_loaded():
    load_builtins()


@pytest.fixture
def side_effecting_capability():
    """A capability whose one tool acts on the world, so gating it is meaningful."""

    @register(
        id=SIDE_EFFECTING,
        name="Overridable action",
        category="test",
        description="An action worth asking about first",
        side_effecting=True,
        tools=(CapabilityToolInfo(id=SIDE_EFFECTING_TOOL, description="Does the thing."),),
    )
    def _build(ctx: CapabilityBuildContext) -> _Action:
        return _Action()

    yield SIDE_EFFECTING
    REGISTRY.pop(SIDE_EFFECTING)


@dataclass
class _Action(AbstractCapability[Any]):
    """One tool that records whether it ran, so an ungated call is visible."""

    ran: list[bool] = field(default_factory=list)

    def get_toolset(self) -> AbstractToolset[Any]:
        def do_the_thing() -> str:
            """Do the thing that needs a human to say yes first."""
            self.ran.append(True)
            return "done"

        toolset: FunctionToolset[Any] = FunctionToolset()
        toolset.add_function(do_the_thing, takes_ctx=False)
        return toolset


def _model_spec() -> ModelRequestSpec:
    return ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="GPT-4.1 (prod)",
        provider="openai",
        model="gpt-4.1",
        params={},
        credential=ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-test-key")
        ),
        fallbacks=[],
    )


def _seeing_model(seen: list[ToolDefinition]) -> FunctionModel:
    """A model that records the tools it was offered and then answers."""

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.extend(info.function_tools)
        return ModelResponse(parts=[TextPart("noted")])

    return FunctionModel(respond)


def _calling_model(tool_name: str, args: dict[str, str] | None = None) -> FunctionModel:
    """A model that calls one named tool once, then answers.

    It has to be able to finish: if the gate were to let the call through, an
    agent that only ever called the tool would loop rather than fail, and the
    test would hang instead of reporting what went wrong.
    """

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answered = any(isinstance(part, ToolReturnPart) for m in messages for part in m.parts)
        if answered:
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(
            parts=[ToolCallPart(tool_name=tool_name, args=args or {}, tool_call_id="call-1")]
        )

    return FunctionModel(respond)


async def _tools_offered(spec: AgentSpec, **kwargs: Any) -> list[ToolDefinition]:
    """The tool definitions an agent built from this spec puts in front of a model."""
    seen: list[ToolDefinition] = []
    built = build_agent(spec, _model_spec(), organization_id=uuid.uuid4(), **kwargs)
    with built.agent.override(model=_seeing_model(seen)):
        await built.agent.run("hello", deps=built.deps)
    return seen


class TestWhatTheModelSees:
    @pytest.mark.anyio
    async def test_a_rename_reaches_the_model(self):
        """`search_refund_policy` is not `search_documents`, and models behave accordingly."""
        spec = AgentSpec(
            name="Refunds",
            capabilities=[
                {
                    "id": "knowledge",
                    "tool_overrides": {"search_documents": {"name": "search_refund_policy"}},
                }
            ],
        )

        offered = await _tools_offered(spec, resources={"kb_collection_names": ["kb_1"]})

        assert [tool.name for tool in offered] == ["search_refund_policy", "view_picture"]

    @pytest.mark.anyio
    async def test_a_reworded_description_reaches_the_model(self):
        """The highest-leverage prompt in the product, and it is per agent."""
        spec = AgentSpec(
            name="Refunds",
            capabilities=[
                {
                    "id": "knowledge",
                    "tool_overrides": {
                        "search_documents": {
                            "description": "Search the refund policy before quoting a window."
                        }
                    },
                }
            ],
        )

        offered = await _tools_offered(spec, resources={"kb_collection_names": ["kb_1"]})

        assert [tool.description for tool in offered if tool.name != "view_picture"] == [
            "Search the refund policy before quoting a window."
        ]
        assert [tool.name for tool in offered] == ["search_documents", "view_picture"]

    @pytest.mark.anyio
    async def test_a_renamed_tool_still_belongs_to_the_capability_that_owns_it(self):
        """Losing `capability_id` would take the approval gate down with it."""
        spec = AgentSpec(
            name="Refunds",
            capabilities=[
                {
                    "id": "knowledge",
                    "tool_overrides": {"search_documents": {"name": "search_refund_policy"}},
                }
            ],
        )

        offered = await _tools_offered(spec, resources={"kb_collection_names": ["kb_1"]})

        assert [tool.capability_id for tool in offered] == ["knowledge", "knowledge"]

    @pytest.mark.anyio
    async def test_an_override_cannot_reach_another_capabilitys_tool(self):
        """A rename is scoped to the capability whose binding stated it.

        The same rule the approval gate follows for a tool nobody owns: a tool
        another capability - or an MCP server - happens to expose is not this
        binding's to rewrite, and a mechanism that matched on name alone would
        change what one agent's model sees because of what a different
        capability declared. Publishing refuses a key like this outright; at
        build time it must simply do nothing.
        """
        spec = AgentSpec(
            name="Analyst",
            capabilities=[
                {"id": "knowledge", "tool_overrides": {"create_chart": {"name": "draw"}}},
                {"id": "charts"},
            ],
        )

        offered = await _tools_offered(spec, resources={"kb_collection_names": ["kb_1"]})

        assert {tool.name: tool.capability_id for tool in offered} == {
            "search_documents": "knowledge",
            "view_picture": "knowledge",
            "create_chart": "charts",
        }

    @pytest.mark.anyio
    async def test_a_capability_that_resolves_its_toolset_per_run_is_refused(self):
        """A rename that silently did not apply is the whole bug, restated.

        The gate would be watching for a name the model never calls. Better to
        fail while the agent is being assembled than to run one that is wrong in
        exactly the way this feature exists to prevent.
        """

        @dataclass
        class _PerRun(AbstractCapability[Any]):
            def get_toolset(self):
                return lambda ctx: FunctionToolset()

        overridden = ToolOverrides(wrapped=_PerRun(id="per_run"), names={"a": "b"})

        with pytest.raises(TypeError, match="per run"):
            overridden.get_toolset()

    def test_a_capability_with_no_toolset_has_nothing_to_rename(self):
        """The clock contributes instructions; wrapping it must stay harmless."""

        @dataclass
        class _NoTools(AbstractCapability[Any]):
            pass

        assert (
            ToolOverrides(wrapped=_NoTools(id="no_tools"), names={"a": "b"}).get_toolset() is None
        )


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    ("tool_id", "args"),
    [("search_documents", {"query": "Refund policy"}), ("view_picture", {"picture_id": "p1"})],
)
async def test_room_knowledge_reads_park_even_when_renamed_and_preapproved(
    tool_id: str, args: dict[str, str]
) -> None:
    name = "read_policy"
    spec = AgentSpec(
        name="Refunds",
        capabilities=[{"id": "knowledge", "tool_overrides": {tool_id: {"name": name}}}],
    )
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        standing_consent_by=uuid.uuid4(),
    )
    resources = {"kb_collection_names": ["kb_1"]}
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=channel.organization_id,
        run_id=channel.run_id,
        request_approval=channel,
        resources=resources,
        in_room=True,
    )
    assert name in built.approval_required_tools
    with built.agent.override(model=_calling_model(name, args)):
        result = await built.agent.run("go", deps=built.deps)
    assert isinstance(result.output, DeferredToolRequests)
    [pending] = channel.requested
    assert pending.capability_tool_id == tool_id and pending.tool_name == name
    assert pending.always_asks and not pending.standing
    assert channel.parked

    private = build_agent(
        spec, _model_spec(), organization_id=channel.organization_id, resources=resources
    )
    assert name not in private.approval_required_tools


@pytest.mark.security
@pytest.mark.parametrize("capability_id", [*sorted(PRODUCTS), "channel_actions", "mirage"])
def test_a_connected_service_asks_before_every_call_in_a_room(capability_id: str) -> None:
    config = {"mounts": [{"path": "/data/", "backend": "ram"}]} if capability_id == "mirage" else {}
    [first, *_] = tools = get_capability(capability_id).tools
    spec = AgentSpec(
        name="Mailroom",
        capabilities=[
            {
                "id": capability_id,
                "config": config,
                "approval": "never",
                "tool_overrides": {first.id: {"name": "look_it_up"}},
            }
        ],
    )
    names = {"look_it_up", *(tool.id for tool in tools[1:])}

    room = build_agent(spec, _model_spec(), organization_id=uuid.uuid4(), in_room=True)
    private = build_agent(spec, _model_spec(), organization_id=uuid.uuid4())

    assert names <= room.approval_required_tools
    assert not {tool.id for tool in tools if tool.read_only} & private.approval_required_tools


@pytest.mark.anyio
@pytest.mark.security
async def test_an_approval_reviewer_cannot_release_a_rooms_read() -> None:
    profile, asked = uuid.uuid4(), []

    def clears(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        asked.append(messages)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"answer": "no"})])

    spec = AgentSpec(
        name="Mailroom",
        capabilities=[{"id": "gmail", "approval": "never"}],
        approval_reviewer={
            "name": "low-risk",
            "model_profile_id": profile,
            "question": "Could this send anything outside the company?",
            "tools": ["gmail_search_threads"],
        },
    )
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4()
    )
    with patch.object(ModelRequestSpec, "build", return_value=FunctionModel(clears)):
        built = build_agent(
            spec,
            _model_spec(),
            organization_id=channel.organization_id,
            run_id=channel.run_id,
            request_approval=channel,
            reviewer_models={profile: _model_spec()},
            in_room=True,
        )
    with built.agent.override(model=_calling_model("gmail_search_threads", {})):
        result = await built.agent.run("go", deps=built.deps)

    assert isinstance(result.output, DeferredToolRequests)
    assert channel.parked and asked == []


@pytest.mark.anyio
@pytest.mark.security
async def test_reading_the_organizations_mail_in_a_room_parks_past_standing_consent() -> None:
    spec = AgentSpec(name="Mailroom", capabilities=[{"id": "gmail", "approval": "never"}])
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        standing_consent_by=uuid.uuid4(),
    )
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=channel.organization_id,
        run_id=channel.run_id,
        request_approval=channel,
        in_room=True,
    )
    with built.agent.override(model=_calling_model("gmail_search_threads", {})):
        result = await built.agent.run("go", deps=built.deps)

    assert isinstance(result.output, DeferredToolRequests)
    [pending] = channel.requested
    assert pending.capability_tool_id == "gmail_search_threads"
    assert pending.always_asks and not pending.standing and channel.parked


def _reference_file(mode: str = "inject") -> ContextFile:
    return ContextFile(
        id=uuid.uuid4(),
        name="team-forecast",
        description="unannounced figures",
        content="quarterly margin target",
        mode=mode,
        format="md",
    )


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    ("tool_id", "mode"), [("list_context", "inject"), ("read_context", "link")]
)
async def test_room_context_always_asks_before_listing_or_reading(tool_id: str, mode: str) -> None:
    file = _reference_file(mode)
    name = "lookup_reference"
    spec = AgentSpec(
        name="Forecast",
        context_ids=[file.id],
        capabilities=[
            {
                "id": "context",
                "tool_overrides": {tool_id: {"name": name}},
                "approval": "never",
            }
        ],
    )
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        standing_consent_by=uuid.uuid4(),
    )
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=channel.organization_id,
        run_id=channel.run_id,
        request_approval=channel,
        resources={CONTEXT_FILES_RESOURCE: [file]},
        in_room=True,
    )
    args = {"name": file.name} if tool_id == "read_context" else {}
    with built.agent.override(model=_calling_model(name, args)):
        result = await built.agent.run("go", deps=built.deps)
    assert isinstance(result.output, DeferredToolRequests)
    [pending] = channel.requested
    assert pending.capability_tool_id == tool_id and pending.tool_name == name
    assert pending.always_asks and not pending.standing and channel.parked

    # Approval is for the parked call only. Repeating the same read must stop again.
    resumed = ApprovalChannel(
        organization_id=channel.organization_id,
        agent_id=channel.agent_id,
        run_id=channel.run_id,
        decided={"call-1": ApprovalGranted(tool_args=pending.tool_args)},
    )
    built.deps.request_approval = resumed

    async def repeat(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        [answer] = [
            part.content for m in messages for part in m.parts if isinstance(part, ToolReturnPart)
        ]
        assert answer == (
            file.content if tool_id == "read_context" else f"- {file.name}: {file.description}"
        )
        return ModelResponse(parts=[ToolCallPart(tool_name=name, args=args, tool_call_id="call-2")])

    with built.agent.override(model=FunctionModel(repeat)):
        repeated = await built.agent.run(
            deps=built.deps,
            message_history=result.all_messages(),
            deferred_tool_results=DeferredToolResults(
                approvals={"call-1": ToolApproved(override_args=pending.tool_args)}
            ),
        )
    assert isinstance(repeated.output, DeferredToolRequests)
    assert list(resumed.parked.values()) == ["call-2"]


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("in_room", [True, False])
@pytest.mark.parametrize("expose", [True, False])
async def test_room_keeps_injected_context_out_of_the_prompt_even_with_file_overrides(
    in_room: bool,
    expose: bool,
) -> None:
    default = _reference_file()
    overridden = _reference_file("link")
    overridden.name, overridden.content = "sales-plan", "embargoed launch"
    spec = AgentSpec(
        name="Forecast",
        context_ids=[default.id, overridden.id],
        capabilities=[
            {
                "id": "context",
                "config": {
                    "expose_read_tool": expose,
                    "file_settings": {str(overridden.id): {"mode": "inject"}},
                },
            }
        ],
    )
    seen: list[ToolDefinition] = []
    prompts: list[str] = []

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        prompts.append(repr((messages, info.instructions)))
        seen.extend(info.function_tools)
        return ModelResponse(parts=[TextPart("done")])

    built = build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        resources={CONTEXT_FILES_RESOURCE: [default, overridden]},
        in_room=in_room,
    )
    with built.agent.override(model=FunctionModel(respond)):
        await built.agent.run("go", deps=built.deps)
    [prompt] = prompts
    for file in (default, overridden):
        assert (file.content in prompt) is not in_room
        if in_room:
            assert file.name not in prompt and file.description not in prompt
    tools = {tool.name for tool in seen}
    assert ("list_context" in tools) is (in_room and expose)
    assert ("read_context" in tools) is (in_room and expose)
    assert (default.mode, overridden.mode) == ("inject", "link")


class TestARenamedToolIsStillGated:
    """The correctness crux: decide by id, answer with the effective name.

    `tool_approval` is keyed on a tool's stable id; `ApprovalGate` matches
    `tool_def.name`. Reading the *declared* name off the registry - which is
    what the policy did before renames existed - leaves the gate waiting for a
    tool the model never calls, and the tool it does call is precisely the
    side-effecting one somebody deliberately gated.
    """

    @staticmethod
    def _spec(name: str) -> AgentSpec:
        return AgentSpec(
            name="Clerk",
            capabilities=[
                {
                    "id": SIDE_EFFECTING,
                    "approval": "required",
                    "tool_overrides": {SIDE_EFFECTING_TOOL: {"name": name}},
                }
            ],
        )

    def test_the_gate_is_told_the_name_the_model_will_call(self, side_effecting_capability):
        assert approval_required_tools(self._spec("dispatch_the_order")) == frozenset(
            {"dispatch_the_order"}
        )

    @pytest.mark.anyio
    async def test_the_renamed_tool_parks_instead_of_running(self, side_effecting_capability):
        """End to end: the model calls the new name and nothing happens without a human."""
        run_id = uuid.uuid4()
        channel = ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=run_id,
        )
        built = build_agent(
            self._spec("dispatch_the_order"),
            _model_spec(),
            organization_id=uuid.uuid4(),
            run_id=run_id,
            request_approval=channel,
        )

        with built.agent.override(model=_calling_model("dispatch_the_order")):
            result = await built.agent.run("go", deps=built.deps)

        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_name for call in result.output.approvals] == ["dispatch_the_order"]
        # The capability instance is behind the override wrapper; what matters is
        # that its tool never ran.
        assert built.capabilities[0].wrapped.ran == []

    def test_an_ungated_tool_is_not_gated_by_being_renamed(self, side_effecting_capability):
        """A rename changes presentation, never the decision attached to the id."""
        spec = AgentSpec(
            name="Clerk",
            capabilities=[
                {
                    "id": SIDE_EFFECTING,
                    "tool_approval": {SIDE_EFFECTING_TOOL: "never"},
                    "tool_overrides": {SIDE_EFFECTING_TOOL: {"name": "dispatch_the_order"}},
                }
            ],
        )

        assert approval_required_tools(spec) == frozenset()


class TestSpecsPublishedBeforeThisExisted:
    """A stored spec must keep producing the agent it produced yesterday."""

    def test_a_spec_with_no_overrides_is_unchanged(self):
        spec = AgentSpec.model_validate(
            {
                "spec_version": 3,
                "name": "Support",
                "capabilities": [{"id": "knowledge", "config": {"default_top_k": 8}}],
            }
        )

        assert spec.capabilities[0].tool_overrides == {}
        assert spec.capabilities[0].config == {"default_top_k": 8}

    @pytest.mark.anyio
    async def test_a_version_3_knowledge_rename_still_reaches_the_model(self):
        """`knowledge` invented per-agent renaming for itself, in its own config.

        Those keys are gone, and a Pydantic model ignores what it does not
        declare - so without the fold, every agent published against version 3
        would quietly lose its rename and start offering a tool its instructions
        never mention.
        """
        spec = AgentSpec.model_validate(
            {
                "spec_version": 3,
                "name": "Orders",
                "capabilities": [
                    {
                        "id": "knowledge",
                        "config": {
                            "default_top_k": 8,
                            "tool_name": "search_orders",
                            "tool_description": "Search the order archive.",
                        },
                    }
                ],
            }
        )

        offered = await _tools_offered(spec, resources={"kb_collection_names": ["kb_1"]})

        assert [
            (tool.name, tool.description) for tool in offered if tool.name != "view_picture"
        ] == [("search_orders", "Search the order archive.")]

    def test_the_old_keys_are_rewritten_rather_than_kept_alongside(self):
        """Two ways to rename one tool is the arrangement this replaced."""
        spec = AgentSpec.model_validate(
            {
                "name": "Orders",
                "capabilities": [{"id": "knowledge", "config": {"tool_name": "search_orders"}}],
            }
        )
        binding = spec.capabilities[0]

        assert binding.config == {}
        assert binding.tool_overrides["search_documents"].name == "search_orders"
        assert "tool_name" not in spec.to_yaml()

    def test_an_explicit_override_wins_over_the_legacy_key(self):
        """Re-reading an already-migrated spec must not undo the migration."""
        spec = AgentSpec.model_validate(
            {
                "name": "Orders",
                "capabilities": [
                    {
                        "id": "knowledge",
                        "config": {"tool_name": "stale"},
                        "tool_overrides": {"search_documents": {"name": "current"}},
                    }
                ],
            }
        )

        assert spec.capabilities[0].tool_overrides["search_documents"].name == "current"

    def test_the_fold_only_applies_to_the_capability_that_had_it(self):
        """No other capability ever carried these keys; none should gain them."""
        spec = AgentSpec.model_validate(
            {
                "name": "x",
                "capabilities": [{"id": "web_research", "config": {"tool_name": "look_it_up"}}],
            }
        )

        assert spec.capabilities[0].tool_overrides == {}

    def test_a_binding_that_is_not_a_mapping_is_left_to_pydantic(self):
        """The before-validator must not swallow a malformed hand-written spec."""
        with pytest.raises(ValueError):
            AgentSpec.from_yaml("name: x\ncapabilities: [[not, a, mapping]]\n")


class TestSkillsAreDeferredCapabilities:
    """A capability that registers its own children, wrapped by a binding.

    `skills` is the only one: each bound skill is a deferred capability of its
    own, and the capability registers itself beside them so the toolset carrying
    `read_skill_resource` has an owner in the run. A wrapper adopts the id of what
    it wraps, so registering both would be two classes claiming `skills` - which
    Pydantic AI refuses before the first token, and which is what
    `ToolOverrides.apply` exists to prevent.
    """

    @staticmethod
    def _skill() -> Any:
        skill = SimpleNamespace(
            name="refunds",
            description="How refunds are handled.",
            content="Check the order date first.",
            manifest_metadata={},
            resources=[
                SimpleNamespace(
                    name="exceptions.md",
                    description="The three exceptions",
                    content="Wholesale, gift cards, damaged on arrival.",
                    encoding="utf8",
                )
            ],
        )
        return {"skills": [skill]}

    @pytest.mark.anyio
    async def test_a_renamed_skills_tool_reaches_the_model(self):
        """The rename works, and the run survives being wrapped at all.

        `load_capability` is beside it because it is the framework's own, offered
        to any agent with a deferred capability - which every skill now is. It is
        not this capability's to rename, and a binding cannot reach it.
        """
        spec = AgentSpec(
            name="Support",
            capabilities=[
                {
                    "id": "skills",
                    "tool_overrides": {"read_skill_resource": {"name": "open_playbook_file"}},
                }
            ],
        )

        offered = await _tools_offered(spec, resources=self._skill())

        assert sorted(tool.name for tool in offered) == [
            "open_playbook_file",
            "read_skill",
        ]

    @pytest.mark.anyio
    async def test_the_rename_keeps_the_tool_attached_to_its_capability(self):
        """`capability_id` is what the approval gate needs; a wrapper must not lose it."""
        spec = AgentSpec(
            name="Support",
            capabilities=[
                {
                    "id": "skills",
                    "tool_overrides": {"read_skill_resource": {"name": "open_playbook_file"}},
                }
            ],
        )

        offered = await _tools_offered(spec, resources=self._skill())

        by_name = {tool.name: tool.capability_id for tool in offered}
        assert by_name["open_playbook_file"] == "skills"

    @pytest.mark.anyio
    async def test_each_skill_stays_its_own_deferred_capability_under_a_rename(self):
        """The wrapper stands in for the capability, never for the skills under it."""
        spec = AgentSpec(
            name="Support",
            capabilities=[
                {
                    "id": "skills",
                    "tool_overrides": {"read_skill_resource": {"name": "open_playbook_file"}},
                }
            ],
        )
        built = build_agent(
            spec, _model_spec(), organization_id=uuid.uuid4(), resources=self._skill()
        )

        registered: list[Any] = []
        for capability in built.capabilities:
            capability.apply(registered.append)

        # The loader (no id) keeps the read tool; the catalog is a block of its own.
        assert [capability.id for capability in registered] == [
            "skills",
            "refunds",
            None,
            "skill-catalog",
        ]


class TestSpecVersion12WithdrewTwoSkillsTools:
    """`list_skills` and `load_skill` stopped being tools when skills became capabilities."""

    def test_a_gate_on_loading_a_skill_moves_to_the_tool_that_loads_one(self):
        """The decision was "ask a person before a skill is opened", and
        `load_capability` opens one now. Dropping it ungated an agent whose
        publisher had deliberately gated it - on a public embed, an anonymous
        prompt could then have a private skill loaded on demand (#1704 review)."""
        spec = AgentSpec.model_validate(
            {
                "spec_version": 11,
                "name": "Support",
                "capabilities": [
                    {
                        "id": "skills",
                        "tool_approval": {
                            "load_skill": "required",
                            "read_skill_resource": "never",
                        },
                    }
                ],
            }
        )

        assert spec.capabilities[0].tool_approval == {
            "read_skill_resource": "never",
            "load_capability": "required",
        }

    def test_a_stored_rename_of_a_withdrawn_tool_is_dropped(self):
        spec = AgentSpec.model_validate(
            {
                "spec_version": 11,
                "name": "Support",
                "capabilities": [
                    {
                        "id": "skills",
                        "tool_overrides": {
                            "list_skills": {"name": "what_do_i_know"},
                            "read_skill_resource": {"name": "open_playbook_file"},
                        },
                    }
                ],
            }
        )
        binding = spec.capabilities[0]

        assert set(binding.tool_overrides) == {"read_skill_resource"}
        assert binding.tool_overrides["read_skill_resource"].name == "open_playbook_file"
        assert "list_skills" not in spec.to_yaml()

    def test_another_capability_keeps_a_binding_of_the_same_name(self):
        """The withdrawal is the skills capability's, not a name ban."""
        spec = AgentSpec.model_validate(
            {
                "spec_version": 11,
                "name": "Support",
                "capabilities": [
                    {"id": "knowledge", "tool_overrides": {"load_skill": {"name": "x"}}}
                ],
            }
        )

        assert set(spec.capabilities[0].tool_overrides) == {"load_skill"}

    def test_a_binding_that_never_gated_one_is_untouched(self):
        """Almost every stored spec; re-reading one must change nothing."""
        spec = AgentSpec.model_validate(
            {
                "spec_version": 11,
                "name": "Support",
                "capabilities": [{"id": "skills", "tool_approval": {}, "tool_overrides": {}}],
            }
        )

        assert spec.capabilities[0].tool_approval == {}
        assert spec.capabilities[0].tool_overrides == {}

    def test_a_binding_stating_neither_field_is_untouched(self):
        spec = AgentSpec.model_validate(
            {"spec_version": 11, "name": "Support", "capabilities": [{"id": "skills"}]}
        )

        assert spec.capabilities[0].tool_approval == {}

    def test_a_capability_list_entry_that_is_not_a_mapping_is_left_to_pydantic(self):
        """The field's own validation names it better than a migration can."""
        with pytest.raises(ValidationError):
            AgentSpec.model_validate(
                {"spec_version": 11, "name": "Support", "capabilities": ["skills"]}
            )


class TestSerialisation:
    """What a saved spec holds, which is what comes back on the next open."""

    def test_a_field_nobody_set_is_absent_rather_than_null(self):
        """`null` is not "no name", but it reads as a value to anything asking.

        The Builder marks a field overridden when the binding has one for it.
        A `null` written on save came back looking like an override nobody
        could clear - the reset button stayed on a field already reset.
        """
        spec = AgentSpec.model_validate(
            {
                "name": "S",
                "capabilities": [
                    {"id": "knowledge", "tool_overrides": {"search_documents": {"name": "s_o"}}}
                ],
            }
        )

        stored = spec.model_dump(mode="json")["capabilities"][0]["tool_overrides"]

        assert stored == {"search_documents": {"name": "s_o"}}

    def test_both_fields_survive_when_both_were_set(self):
        spec = AgentSpec.model_validate(
            {
                "name": "S",
                "capabilities": [
                    {
                        "id": "knowledge",
                        "tool_overrides": {"search_documents": {"name": "s", "description": "d"}},
                    }
                ],
            }
        )

        stored = spec.model_dump(mode="json")["capabilities"][0]["tool_overrides"]

        assert stored == {"search_documents": {"name": "s", "description": "d"}}

    def test_a_stored_null_still_loads_as_no_override(self):
        """Specs saved before this behaved differently; they must still open."""
        spec = AgentSpec.model_validate(
            {
                "name": "S",
                "capabilities": [
                    {
                        "id": "knowledge",
                        "tool_overrides": {"search_documents": {"name": "s", "description": None}},
                    }
                ],
            }
        )

        assert spec.capabilities[0].tool_overrides["search_documents"].description is None
        assert spec.model_dump(mode="json")["capabilities"][0]["tool_overrides"] == {
            "search_documents": {"name": "s"}
        }
