"""`agent.run` in a real run: a pinned version, typed answers, grounded prompts (#1789).

The agent is created and published through the real registry, and the run goes
through the real `AgentRunnerService` - budgets, run history, transcripts - with
only the model replaced by a `FunctionModel` that answers in-process and records
what it was told. That is what lets these tests prove *which version* answered:
the instructions each version was published with reach the model or they do not.
"""

import uuid
from typing import Any
from unittest.mock import patch

import pytest
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.core.secret_kinds import ApiKeySecret, SecretKind, seal_secret
from app.core.vault import VaultScope
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.conversation import Conversation
from app.db.models.credential import ModelProfile
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.user import User
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus
from app.repositories import agent_repo
from app.services.agent_registry import AgentRegistryService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.rag.document_lookup import Reading
from app.services.rag.models import SearchResult
from app.services.workflow_agents import WorkflowAgentService
from app.workflows.contracts.io import Binding, LiteralValue, NodeOutputRef
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.validate import validate_graph
from app.workflows.nodes.knowledge_search import _handler as search_handler
from tests.authority_blocks import is_framework_text
from tests.integration.workflow_run_support import (
    SeededRun,
    drive,
    node_statuses,
    seed_member,
    seed_run,
)
from tests.retrieval_fakes import reads_everything

pytestmark = pytest.mark.anyio


class _Model:
    """What the model is told, and what it answers."""

    def __init__(self, answer: str | dict[str, Any] | list[dict[str, Any]]) -> None:
        # A list is one answer per model request, in order - an object the
        # agent is sent back to fix, then the one it fixes it with.
        self.answers = list(answer) if isinstance(answer, list) else [answer]
        self.instructions: list[str] = []
        self.prompts: list[str] = []
        self.pictures: list[str] = []

    def function_model(self) -> FunctionModel:
        async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            for message in messages:
                if isinstance(message, ModelRequest):
                    if message.instructions:
                        self.instructions.append(message.instructions)
                    for part in message.parts:
                        content = getattr(part, "content", None)
                        if isinstance(content, list):
                            self.prompts += [item for item in content if isinstance(item, str)]
                            self.pictures += [
                                item.media_type
                                for item in content
                                if isinstance(item, BinaryContent)
                            ]
                            continue
                        if not isinstance(content, str):
                            continue
                        if part.part_kind == "user-prompt" and not is_framework_text(content):
                            self.prompts.append(content)
                        elif part.part_kind == "system-prompt":
                            self.instructions.append(content)
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(answer, dict):
                return ModelResponse(
                    parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=answer)]
                )
            return ModelResponse(parts=[TextPart(answer)])

        return FunctionModel(respond)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch):
    def install(answer: str | dict[str, Any] | list[dict[str, Any]]) -> _Model:
        recorder = _Model(answer)
        monkeypatch.setattr(
            "app.agents.model_resolver.build_model", lambda *_args: recorder.function_model()
        )
        return recorder

    return install


async def _tenant(engine: AsyncEngine) -> tuple[User, Organization]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        member = await seed_member(db)
        await db.commit()
    return member


async def _profile(engine: AsyncEngine, org: Organization) -> uuid.UUID:
    sealed = seal_secret(
        ApiKeySecret(api_key="sk-test-key-0000"), scope=VaultScope.organization(org.id)
    )
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        secret = OrganizationSecret(
            id=uuid.uuid4(),
            organization_id=org.id,
            name="Key",
            purpose="openai",
            visibility="org",
            kind=SecretKind.API_KEY.value,
            sealed_secret=sealed.ciphertext,
            hint=sealed.hint,
        )
        db.add(secret)
        await db.flush()
        profile = ModelProfile(
            id=uuid.uuid4(),
            organization_id=org.id,
            label="Default",
            provider="openai",
            model="gpt-4.1",
            secret_id=secret.id,
        )
        db.add(profile)
        await db.commit()
    return profile.id


async def _published(
    engine: AsyncEngine,
    seeded_ctx: Any,
    profile_id: uuid.UUID,
    instructions: str,
    *,
    sandbox: bool = False,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A new agent published once with `instructions`: its id and that version's."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        registry = AgentRegistryService(db)
        agent = await registry.create(
            seeded_ctx,
            AgentSpec(
                name=f"Analyst {uuid.uuid4().hex[:6]}",
                instructions=instructions,
                capabilities=[
                    CapabilityBindingSpec(
                        id="sandbox", config={"backend": "state", "session_scope": "conversation"}
                    )
                ]
                if sandbox
                else [],
                model_profile_id=profile_id,
            ),
        )
        version = await registry.publish(seeded_ctx, agent.id)
        await db.commit()
    return agent.id, version.id


async def _republish(
    engine: AsyncEngine,
    seeded_ctx: Any,
    agent_id: uuid.UUID,
    profile_id: uuid.UUID,
    instructions: str,
) -> uuid.UUID:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        registry = AgentRegistryService(db)
        agent = await registry.get(seeded_ctx, agent_id)
        spec = AgentSpec.model_validate(agent.draft_spec)
        await registry.save_draft(
            seeded_ctx, agent_id, spec.model_copy(update={"instructions": instructions})
        )
        version = await registry.publish(seeded_ctx, agent_id)
        await db.commit()
    return version.id


def _node(definition_id: str, config: dict[str, Any] | None = None) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
    )


def _edge(source: NodeInstance, target: NodeInstance) -> Edge:
    return Edge(
        id=uuid.uuid4(),
        source_node_id=source.id,
        source_port="out",
        target_node_id=target.id,
        target_port="in",
    )


def _graph(agent_id: uuid.UUID, version_id: uuid.UUID, **config: Any) -> WorkflowGraph:
    entry = _node("core.input")
    ask = _node(
        "agent.run",
        {"agent": {"agent_id": str(agent_id), "version_id": str(version_id)}, **config},
    )
    output = _node("core.output")
    return WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, ask, output),
        edges=(_edge(entry, ask), _edge(ask, output)),
        bindings=(
            Binding(
                target_node_id=ask.id,
                target_field="prompt",
                source=NodeOutputRef(node_id=entry.id, port="out", field_path=("payload", "q")),
            ),
            Binding(
                target_node_id=output.id,
                target_field="text",
                source=NodeOutputRef(node_id=ask.id, port="out", field_path=("text",)),
            ),
            Binding(
                target_node_id=output.id,
                target_field="structured",
                source=NodeOutputRef(node_id=ask.id, port="out", field_path=("structured",)),
            ),
        ),
    )


async def _setup(
    engine: AsyncEngine, graph_for: Any, instructions: str = "Be brief.", *, sandbox: bool = False
) -> SeededRun:
    member = await _tenant(engine)
    profile_id = await _profile(engine, member[1])
    placeholder = await seed_run(
        engine,
        WorkflowGraph(entry_node_id=uuid.uuid4(), nodes=(_node("core.input"),)),
        member=member,
    )
    agent_id, version_id = await _published(
        engine, placeholder.ctx, profile_id, instructions, sandbox=sandbox
    )
    graph = graph_for(agent_id, version_id)
    seeded = await seed_run(engine, graph, run_input={"q": "Score this lead"}, member=member)
    async with async_sessionmaker(engine)() as db:
        await validate_graph(db, seeded.ctx, graph)
    return seeded


async def test_the_pinned_agent_answers_and_its_answer_is_the_runs_output(
    engine: AsyncEngine, model
):
    recorder = model("Warm lead.")
    seeded = await _setup(engine, _graph)

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert run.output is not None and run.output["text"] == "Warm lead."
    assert recorder.prompts == ["Score this lead"]
    async with seeded.factory() as db:
        (agent_run,) = (await db.execute(select(AgentRun))).scalars()
    assert agent_run.surface == RunSurface.WORKFLOW.value
    assert agent_run.status == RunStatus.COMPLETED.value
    assert agent_run.user_id == seeded.principal.id


async def test_a_step_keeps_running_the_version_it_pins_after_a_newer_one_is_published(
    engine: AsyncEngine, model
):
    recorder = model("ok")
    member = await _tenant(engine)
    profile_id = await _profile(engine, member[1])
    ctx_run = await seed_run(
        engine,
        WorkflowGraph(entry_node_id=uuid.uuid4(), nodes=(_node("core.input"),)),
        member=member,
    )
    agent_id, first = await _published(engine, ctx_run.ctx, profile_id, "Version one says hello.")
    await _republish(engine, ctx_run.ctx, agent_id, profile_id, "Version two says goodbye.")
    seeded = await seed_run(engine, _graph(agent_id, first), run_input={"q": "hi"}, member=member)

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert any("Version one says hello." in text for text in recorder.instructions)
    assert not any("Version two" in text for text in recorder.instructions)


async def test_a_structured_answer_is_parsed_and_checked_against_its_schema(
    engine: AsyncEngine, model
):
    model({"score": 87, "tier": "warm"})
    schema = {
        "type": "object",
        "properties": {"score": {"type": "integer"}, "tier": {"type": "string"}},
        "required": ["score"],
    }
    seeded = await _setup(engine, lambda a, v: _graph(a, v, structured_output_schema=schema))

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert run.output is not None
    assert run.output["structured"] == {"score": 87, "tier": "warm"}


async def test_an_answer_that_breaks_the_schema_is_sent_back_to_be_fixed(
    engine: AsyncEngine, model
):
    recorder = model([{"score": "high"}, {"score": 87}])
    schema = {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"]}
    seeded = await _setup(engine, lambda a, v: _graph(a, v, structured_output_schema=schema))

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert run.output is not None and run.output["structured"] == {"score": 87}
    assert recorder.answers == [{"score": 87}]


async def test_an_answer_that_never_fits_fails_before_the_next_step(engine: AsyncEngine, model):
    model({"score": "high"})
    schema = {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"]}
    seeded = await _setup(engine, lambda a, v: _graph(a, v, structured_output_schema=schema))

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.FAILED.value
    assert run.error is not None and run.error["code"] == "AGENT_RUN_FAILED"
    # The answer itself is not repeated in the error a viewer of the workflow reads.
    assert "high" not in str(run.error) and "warm" not in str(run.error)
    # Nothing downstream ran: the output step never got a node run at all.
    assert run.output is None
    assert seeded.graph.nodes[2].id not in await node_statuses(seeded)


async def test_sources_ground_the_prompt_as_numbered_context(engine: AsyncEngine, model):
    recorder = model("Thirty days [1].")
    sources = [
        {
            "filename": "policy.pdf",
            "collection": "handbook",
            "page": 4,
            "score": 0.9,
            "content": "Refunds within thirty days.",
        }
    ]

    def graph_for(agent_id: uuid.UUID, version_id: uuid.UUID) -> WorkflowGraph:
        graph = _graph(agent_id, version_id)
        ask = graph.nodes[1]
        return graph.model_copy(
            update={
                "bindings": (
                    *graph.bindings,
                    Binding(
                        target_node_id=ask.id,
                        target_field="sources",
                        source=LiteralValue(value=sources),
                    ),
                )
            }
        )

    seeded = await _setup(engine, graph_for)

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    (prompt,) = recorder.prompts
    assert prompt.startswith("Score this lead")
    assert "[1] policy.pdf, page 4\nRefunds within thirty days." in prompt


@pytest.mark.security
async def test_a_version_of_another_agent_cannot_be_pinned(engine: AsyncEngine, model):
    model("x")
    member = await _tenant(engine)
    profile_id = await _profile(engine, member[1])
    ctx_run = await seed_run(
        engine,
        WorkflowGraph(entry_node_id=uuid.uuid4(), nodes=(_node("core.input"),)),
        member=member,
    )
    agent_id, _own = await _published(engine, ctx_run.ctx, profile_id, "a")
    _other_agent, foreign_version = await _published(engine, ctx_run.ctx, profile_id, "b")
    graph = _graph(agent_id, foreign_version)
    seeded = await seed_run(engine, graph, member=member)

    with pytest.raises(GraphValidationError) as refused:
        async with async_sessionmaker(engine)() as db:
            await validate_graph(db, seeded.ctx, graph)

    ask = graph.nodes[1]
    assert f"nodes.{ask.id}.config.agent" in {p["field"] for p in refused.value.details["fields"]}


async def test_a_question_is_answered_through_retrieval_and_an_agent(
    engine: AsyncEngine, model, monkeypatch: pytest.MonkeyPatch
):
    """The acceptance journey: input -> knowledge.search -> agent.run -> output."""

    class _Retrieval:
        async def resolve_scope(self, name: str, organization_id: uuid.UUID) -> str:
            return name

        async def reading(self, scopes: Any, **asked: Any) -> Reading:
            return await reads_everything(scopes, **asked)

        async def retrieve(self, **_kwargs: Any) -> list[SearchResult]:
            return [
                SearchResult(
                    content="Refunds are accepted within thirty days.",
                    score=0.93,
                    metadata={"filename": "policy.pdf", "page_num": 4},
                )
            ]

    monkeypatch.setattr(search_handler, "get_retrieval_service", lambda: _Retrieval())
    recorder = model("Within thirty days [1].")
    member = await _tenant(engine)
    profile_id = await _profile(engine, member[1])
    ctx_run = await seed_run(
        engine,
        WorkflowGraph(entry_node_id=uuid.uuid4(), nodes=(_node("core.input"),)),
        member=member,
    )
    agent_id, version_id = await _published(engine, ctx_run.ctx, profile_id, "Answer from context.")
    name = f"kb_{uuid.uuid4().hex[:8]}"
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        kb = KnowledgeBase(
            id=uuid.uuid4(),
            name=name,
            scope=KBScope.ORG.value,
            collection_name=name,
            embedding_model="text-embedding-3-small",
            embedding_dim=1536,
            embedding_provider="openrouter",
            organization_id=member[1].id,
            owner_user_id=member[0].id,
            visibility="org",
        )
        db.add(kb)
        await db.commit()

    entry = _node("core.input")
    search = _node("knowledge.search", {"collection_ids": [str(kb.id)]})
    ask = _node("agent.run", {"agent": {"agent_id": str(agent_id), "version_id": str(version_id)}})
    output = _node("core.output")

    def ref(node: NodeInstance, *path: str) -> NodeOutputRef:
        return NodeOutputRef(node_id=node.id, port="out", field_path=path)

    graph = WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, search, ask, output),
        edges=(_edge(entry, search), _edge(search, ask), _edge(ask, output)),
        bindings=(
            Binding(
                target_node_id=search.id, target_field="query", source=ref(entry, "payload", "q")
            ),
            Binding(
                target_node_id=ask.id, target_field="prompt", source=ref(entry, "payload", "q")
            ),
            Binding(target_node_id=ask.id, target_field="sources", source=ref(search, "sources")),
            Binding(target_node_id=output.id, target_field="text", source=ref(ask, "text")),
            Binding(target_node_id=output.id, target_field="sources", source=ref(ask, "sources")),
        ),
    )
    seeded = await seed_run(
        engine, graph, run_input={"q": "How long do refunds take?"}, member=member
    )
    async with async_sessionmaker(engine)() as db:
        await validate_graph(db, seeded.ctx, graph)

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert run.output is not None
    assert run.output["text"] == "Within thirty days [1]."
    assert [source["filename"] for source in run.output["sources"]] == ["policy.pdf"]
    (prompt,) = recorder.prompts
    assert "Refunds are accepted within thirty days." in prompt


@pytest.mark.security
async def test_a_version_of_an_archived_agent_cannot_be_pinned(engine: AsyncEngine, model):
    model("x")
    member = await _tenant(engine)
    profile_id = await _profile(engine, member[1])
    ctx_run = await seed_run(
        engine,
        WorkflowGraph(entry_node_id=uuid.uuid4(), nodes=(_node("core.input"),)),
        member=member,
    )
    agent_id, version_id = await _published(engine, ctx_run.ctx, profile_id, "a")
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await AgentRegistryService(db).archive(ctx_run.ctx, agent_id)
        await db.commit()
    graph = _graph(agent_id, version_id)
    seeded = await seed_run(engine, graph, member=member)

    with pytest.raises(GraphValidationError) as refused:
        async with async_sessionmaker(engine)() as db:
            await validate_graph(db, seeded.ctx, graph)

    assert any("archived" in problem["message"] for problem in refused.value.details["fields"])


async def _picture(
    engine: AsyncEngine, seeded: SeededRun, tmp_path, data: bytes, content_type: str
):
    """An image an earlier run of the same member made, handed to this run."""
    from app.db.models.workflow_file import WorkflowFile
    from app.db.models.workflow_run import ResourceRef
    from app.services.file_storage import LocalFileStorage
    from app.workflows.contracts.io import FileRef

    storage = LocalFileStorage(tmp_path)
    earlier = await seed_run(
        engine,
        WorkflowGraph(entry_node_id=uuid.uuid4(), nodes=(_node("core.input"),)),
        member=(seeded.principal, seeded.org),
    )
    file_id = uuid.uuid4()
    path = f"workflow-files/{seeded.org.id}/{earlier.run.id}/{file_id}"
    await storage.save_at(path, data)
    ref = FileRef(file_id=file_id, content_type=content_type, byte_size=len(data))
    async with seeded.factory() as db:
        db.add(
            WorkflowFile(
                id=file_id,
                organization_id=seeded.org.id,
                workflow_run_id=earlier.run.id,
                storage_path=path,
                content_type=content_type,
                byte_size=len(data),
            )
        )
        db.add(
            ResourceRef(
                organization_id=seeded.org.id,
                workflow_run_id=seeded.run.id,
                kind="file",
                ref=ref.model_dump(mode="json"),
            )
        )
        await db.commit()
    return storage, ref


def _with_attachments(ref_holder: list[Any]):
    def graph_for(agent_id: uuid.UUID, version_id: uuid.UUID) -> WorkflowGraph:
        graph = _graph(agent_id, version_id)
        ask = graph.nodes[1]
        ref_holder.append(ask)
        return graph

    return graph_for


async def _bind_attachment(seeded: SeededRun, ask: NodeInstance, ref: Any) -> SeededRun:
    """Rebuild the run's graph with `ref` bound as the step's one attachment."""
    graph = seeded.graph.model_copy(
        update={
            "bindings": (
                *seeded.graph.bindings,
                Binding(
                    target_node_id=ask.id,
                    target_field="attachments",
                    source=LiteralValue(value=[ref.model_dump(mode="json")]),
                ),
            )
        }
    )
    async with seeded.factory() as db:
        run = await db.get(WorkflowRun, seeded.run.id)
        assert run is not None
        run.draft_graph_snapshot = graph.model_dump(mode="json")
        await db.commit()
    return SeededRun(
        run=seeded.run,
        graph=graph,
        principal=seeded.principal,
        org=seeded.org,
        factory=seeded.factory,
    )


async def test_an_image_reaches_the_agent_as_a_picture(engine: AsyncEngine, model, tmp_path):
    recorder = model("A bar chart.")
    held: list[Any] = []
    seeded = await _setup(engine, _with_attachments(held))
    storage, ref = await _picture(engine, seeded, tmp_path, b"\x89PNG\r\n\x1a\n", "image/png")
    seeded = await _bind_attachment(seeded, held[0], ref)

    with patch("app.workflows.files.get_file_storage", return_value=storage):
        run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert recorder.pictures == ["image/png"]
    assert recorder.prompts == ["Score this lead"]


async def test_a_document_is_not_an_attachment_an_agent_is_shown(
    engine: AsyncEngine, model, tmp_path
):
    model("unused")
    held: list[Any] = []
    seeded = await _setup(engine, _with_attachments(held))
    storage, ref = await _picture(engine, seeded, tmp_path, b"%PDF-1.7", "application/pdf")
    seeded = await _bind_attachment(seeded, held[0], ref)

    with patch("app.workflows.files.get_file_storage", return_value=storage):
        run = await drive(seeded)

    assert run.status == WorkflowRunStatus.FAILED.value
    assert run.error is not None and run.error["code"] == "UNSUPPORTED_ATTACHMENT_TYPE"


@pytest.mark.security
async def test_an_image_the_run_was_not_given_is_not_shown(engine: AsyncEngine, model):
    from app.workflows.contracts.io import FileRef

    model("unused")
    held: list[Any] = []
    seeded = await _setup(engine, _with_attachments(held))
    stranger = FileRef(file_id=uuid.uuid4(), content_type="image/png", byte_size=8)
    seeded = await _bind_attachment(seeded, held[0], stranger)

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.FAILED.value
    assert run.error is not None and run.error["code"] == "FILE_NOT_FOUND"


async def _inline_setup(engine: AsyncEngine, instructions: str) -> SeededRun:
    """A run of a graph whose `agent.run` step configures its agent in place."""
    member = await _tenant(engine)
    profile_id = await _profile(engine, member[1])
    spec = {
        "name": "Lead scorer",
        "instructions": instructions,
        "model_profile_id": str(profile_id),
    }

    def graph_for(_agent: uuid.UUID, _version: uuid.UUID) -> WorkflowGraph:
        graph = _graph(_agent, _version)
        ask = graph.nodes[1]
        inline = ask.model_copy(update={"config": {"inline": spec}})
        return graph.model_copy(update={"nodes": (graph.nodes[0], inline, graph.nodes[2])})

    return await seed_run(
        engine,
        graph_for(uuid.uuid4(), uuid.uuid4()),
        run_input={"q": "Score this lead"},
        member=member,
    )


async def test_an_agent_configured_in_the_step_answers_and_stays_out_of_the_catalog(
    engine: AsyncEngine, model
):
    recorder = model("Warm lead.")
    seeded = await _inline_setup(engine, "Score leads for the sales team.")

    run = await drive(seeded)

    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    assert any("Score leads for the sales team." in text for text in recorder.instructions)
    async with seeded.factory() as db:
        (agent,) = (
            await db.execute(select(Agent).where(Agent.workflow_id == seeded.run.workflow_id))
        ).scalars()
        (agent_run,) = (await db.execute(select(AgentRun))).scalars()
        listed, total = await AgentRegistryService(db).list_agents(seeded.ctx)
        counted = await agent_repo.count_for_organization(db, organization_id=seeded.org.id)
    assert agent.workflow_node_id == seeded.graph.nodes[1].id
    assert agent.status == "published" and agent.name == "Lead scorer"
    assert agent_run.agent_id == agent.id and agent_run.surface == RunSurface.WORKFLOW.value
    assert agent.id not in {row.id for row in listed} and total == 0
    assert counted == 0


async def test_an_unchanged_spec_reuses_its_version_and_a_changed_one_publishes(
    engine: AsyncEngine,
):
    seeded = await _inline_setup(engine, "First instructions.")
    node = seeded.graph.nodes[1]
    spec = AgentSpec.model_validate(node.config["inline"])
    workflow_id = seeded.run.workflow_id

    async with seeded.factory() as db:
        service = WorkflowAgentService(db)
        first = await service.version_for(
            seeded.ctx, workflow_id=workflow_id, node_id=node.id, spec=spec
        )
        again = await service.version_for(
            seeded.ctx, workflow_id=workflow_id, node_id=node.id, spec=spec
        )
        changed = await service.version_for(
            seeded.ctx,
            workflow_id=workflow_id,
            node_id=node.id,
            spec=spec.model_copy(update={"instructions": "Second instructions."}),
        )
        versions = await agent_repo.count_versions(
            db, agent_id=first[0], organization_id=seeded.org.id
        )
        await db.commit()

    assert again == first
    assert changed[0] == first[0] and changed[1] != first[1]
    assert versions == 2


async def test_a_spec_the_caller_cannot_publish_is_refused_before_a_version(engine: AsyncEngine):
    seeded = await _inline_setup(engine, "Whatever.")
    node = seeded.graph.nodes[1]
    no_model = AgentSpec(name="No model", instructions="x")

    async with seeded.factory() as db:
        service = WorkflowAgentService(db)
        assert await service.problems(seeded.ctx, no_model) == [
            "No model selected - pick one under Build > Model before publishing"
        ]
        assert (
            await service.problems(seeded.ctx, AgentSpec.model_validate(node.config["inline"]))
            == []
        )
        with pytest.raises(BadRequestError):
            await service.version_for(
                seeded.ctx, workflow_id=seeded.run.workflow_id, node_id=node.id, spec=no_model
            )


@pytest.mark.security
async def test_the_steps_agent_is_reached_through_its_workflow_and_changed_only_there(
    engine: AsyncEngine, model
):
    model("ok")
    seeded = await _inline_setup(engine, "Answer.")
    await drive(seeded)
    async with seeded.factory() as db:
        (agent,) = (
            await db.execute(select(Agent).where(Agent.workflow_id == seeded.run.workflow_id))
        ).scalars()
        outsider, _org = await seed_member(db)
        db.add(
            OrganizationMember(
                id=uuid.uuid4(), organization_id=seeded.org.id, user_id=outsider.id, role="member"
            )
        )
        await db.flush()
        registry = AgentRegistryService(db)

        assert (await registry.get(seeded.ctx, agent.id)).id == agent.id
        assert (await registry.get(seeded.ctx, agent.id, perm=Perm.AGENTS_RUN)).id == agent.id
        with pytest.raises(BadRequestError, match="configured in its workflow step"):
            await registry.get(seeded.ctx, agent.id, perm=Perm.AGENTS_EDIT)
        stranger = Principal(
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=outsider.id,
            organization_id=seeded.org.id,
            custom_role_id=None,
            role_perms=None,
        )
        with pytest.raises(NotFoundError):
            await registry.get(stranger, agent.id)


async def test_a_conversation_scoped_workspace_runs_inside_a_workflow(engine: AsyncEngine, model):
    from app.db.models.agent_workspace import AgentWorkspace
    from app.db.models.conversation import Conversation

    model("Workspace ready.")
    seeded = await _setup(engine, _graph, sandbox=True)
    run = await drive(seeded)
    assert run.status == WorkflowRunStatus.SUCCEEDED.value
    async with seeded.factory() as db:
        agent_run = (await db.execute(select(AgentRun))).scalar_one()
        assert agent_run.conversation_id is not None
        thread = await db.get(Conversation, agent_run.conversation_id)
        assert thread is not None and thread.origin == "workflow"
        assert thread.workflow_id == seeded.run.workflow_id and thread.user_id is None
        workspace = (await db.execute(select(AgentWorkspace))).scalar_one()
        assert workspace.conversation_id == thread.id


async def test_a_chat_step_keeps_history_without_intermediate_messages_in_the_user_chat(
    engine: AsyncEngine, model
):
    import dataclasses

    from app.db.models.conversation import Message
    from app.db.models.workflow_run import WorkflowRunMode, WorkflowRunTrigger
    from app.repositories import conversation as conversations
    from app.repositories import workflow_run as runs
    from app.services.workflow_execution import WorkflowExecutionService

    recorder = model("The final answer.")
    seeded = await _setup(engine, _graph, sandbox=True)
    async with seeded.factory() as db:
        source = await conversations.create_conversation(
            db, organization_id=seeded.org.id, user_id=seeded.principal.id
        )
        await conversations.create_message(
            db, conversation_id=source.id, role="user", content="First question"
        )
        stored = await runs.get_run(db, seeded.run.id, organization_id=seeded.org.id)
        await runs.update_run(db, run=stored, update_data={"reply_conversation_id": source.id})
        await db.commit()
        source_id = source.id
    assert (await drive(seeded)).status == WorkflowRunStatus.SUCCEEDED.value
    async with seeded.factory() as db:
        await conversations.create_message(
            db, conversation_id=source_id, role="user", content="Follow up"
        )
        second = await WorkflowExecutionService(db).start(
            seeded.ctx,
            seeded.run.workflow_id,
            mode=WorkflowRunMode.TEST,
            triggered_by=WorkflowRunTrigger.CHAT,
            run_input={"q": "Follow up"},
            reply_conversation_id=source_id,
        )
        await db.commit()
        second_row = await runs.get_run(db, second.id, organization_id=seeded.org.id)
    assert (
        await drive(dataclasses.replace(seeded, run=second_row))
    ).status == WorkflowRunStatus.SUCCEEDED.value
    async with seeded.factory() as db:
        agent_runs = list((await db.execute(select(AgentRun))).scalars())
        assert (
            len(agent_runs) == 2 and agent_runs[0].conversation_id == agent_runs[1].conversation_id
        )
        transcript = list(
            (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == source_id)
                    .order_by(Message.ordinal)
                )
            ).scalars()
        )
        assert [message.content for message in transcript] == [
            "First question",
            "The final answer.",
            "Follow up",
            "The final answer.",
        ]
        listed = await conversations.get_conversations_by_user(
            db, user_id=seeded.principal.id, organization_id=seeded.org.id
        )
        assert [thread.id for thread in listed] == [source_id]
        internal_id = agent_runs[0].conversation_id
        await db.delete(await db.get(Conversation, source_id))
        await db.commit()
        db.expire_all()
        assert await db.get(Conversation, internal_id) is None
    assert recorder.prompts.count("Score this lead") == 2
    assert "Follow up" in recorder.prompts


async def test_test_chat_sessions_keep_context_but_cannot_attach_to_a_real_chat(
    engine: AsyncEngine, model
):
    import dataclasses

    from app.db.models.conversation import Conversation, Message
    from app.db.models.workflow_run import WorkflowRunMode
    from app.repositories import conversation as conversations
    from app.repositories import workflow_run as runs
    from app.services.workflow_execution import WorkflowExecutionService

    def chat_graph(agent_id, version_id):
        graph = _graph(agent_id, version_id)
        entry = graph.nodes[0].model_copy(update={"definition_id": "trigger.chat"})
        prompt_binding = graph.bindings[0].model_copy(
            update={"source": NodeOutputRef(node_id=entry.id, port="out", field_path=("prompt",))}
        )
        return graph.model_copy(
            update={
                "nodes": (entry, *graph.nodes[1:]),
                "bindings": (prompt_binding, *graph.bindings[1:]),
            }
        )

    recorder = model("Ready.")
    seeded = await _setup(engine, chat_graph, sandbox=True)
    async with seeded.factory() as db:
        other_user, other_org = await seed_member(db)
        unrelated = await conversations.create_conversation(
            db, organization_id=other_org.id, user_id=other_user.id
        )
        await db.flush()
        token = unrelated.id
        payload = {
            "prompt": "First test message",
            "conversation_id": str(token),
            "user_id": str(seeded.principal.id),
        }
        stored = await runs.get_run(db, seeded.run.id, organization_id=seeded.org.id)
        await runs.update_run(db, run=stored, update_data={"input": payload})
        await db.commit()
    assert (await drive(seeded)).status == WorkflowRunStatus.SUCCEEDED.value
    for prompt, session in (("Second test message", token), ("New chat message", uuid.uuid4())):
        async with seeded.factory() as db:
            started = await WorkflowExecutionService(db).start(
                seeded.ctx,
                seeded.run.workflow_id,
                mode=WorkflowRunMode.TEST,
                run_input={**payload, "prompt": prompt, "conversation_id": str(session)},
            )
            await db.commit()
            row = await runs.get_run(db, started.id, organization_id=seeded.org.id)
        assert (
            await drive(dataclasses.replace(seeded, run=row))
        ).status == WorkflowRunStatus.SUCCEEDED.value
    async with seeded.factory() as db:
        actual = list((await db.execute(select(AgentRun).order_by(AgentRun.created_at))).scalars())
        assert actual[0].conversation_id == actual[1].conversation_id
        assert actual[2].conversation_id != actual[0].conversation_id
        assert actual[0].conversation_id != token
        internal = await db.get(Conversation, actual[0].conversation_id)
        assert internal.source_conversation_id is None
        assert not list(
            (await db.execute(select(Message).where(Message.conversation_id == token))).scalars()
        )
    assert recorder.prompts.count("First test message") == 2
    assert recorder.prompts.count("New chat message") == 1


@pytest.mark.security
@pytest.mark.parametrize("retry", [False, True])
async def test_a_real_workflow_refusal_marks_its_exact_chat_prompt(engine, model, retry):
    import dataclasses

    from app.db.models.agent import AgentVersion
    from app.db.models.conversation import Message
    from app.repositories import conversation as conversations
    from app.repositories import workflow_run as runs
    from app.services.conversation import ConversationService
    from app.services.message_history import REFUSED_TURN
    from app.services.workflow_execution import WorkflowExecutionService

    recorder = model("Should never answer")
    seeded = await _setup(engine, _graph)
    async with seeded.factory() as db:
        source = await conversations.create_conversation(
            db, organization_id=seeded.org.id, user_id=seeded.principal.id
        )
        prompt = await conversations.create_message(
            db, conversation_id=source.id, role="user", content="XYZZY classified"
        )
        good = await conversations.create_message(
            db, conversation_id=source.id, role="user", content="Hello"
        )
        version = (
            await db.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id
                    == uuid.UUID(seeded.graph.nodes[1].config["agent"]["agent_id"])
                )
            )
        ).scalar_one()
        version.spec = {
            **version.spec,
            "capabilities": [{"id": "guardrails", "config": {"blocked_keywords_in": "XYZZY"}}],
        }
        stored = await runs.get_run(db, seeded.run.id, organization_id=seeded.org.id)
        await runs.update_run(
            db,
            run=stored,
            update_data={
                "reply_conversation_id": source.id,
                "input": {
                    "q": prompt.content,
                    "conversation_id": str(source.id),
                },
                "triggered_by": "chat",
                "source_conversation_id": source.id,
                "source_message_id": prompt.id,
                "status": WorkflowRunStatus.CANCELLED.value if retry else stored.status,
            },
        )
        await db.commit()
        source_id, prompt_id, good_id = source.id, prompt.id, good.id
        if retry:
            retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            await db.commit()
            retry_row = await runs.get_run(db, retried.id, organization_id=seeded.org.id)
            assert retry_row.reply_conversation_id is None
            seeded = dataclasses.replace(seeded, run=retry_row)
    assert (await drive(seeded)).status == WorkflowRunStatus.FAILED.value
    assert recorder.prompts == []
    async with seeded.factory() as db:
        assert (await db.get(Message, prompt_id)).guardrail_refused is True
        assert (await db.get(Message, good_id)).guardrail_refused is False
        history = str(await ConversationService(db).model_history(source_id, limit=20))
        assert "XYZZY" not in history and REFUSED_TURN in history
        # A queued later attempt cannot ask a different agent to reconsider a
        # source already refused, even before the dispatcher settles siblings.
        retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
        await db.commit()
        retry_row = await runs.get_run(db, retried.id, organization_id=seeded.org.id)
        later = dataclasses.replace(seeded, run=retry_row)
    assert (await drive(later)).status == WorkflowRunStatus.FAILED.value
    assert recorder.prompts == []
    async with seeded.factory() as db:
        await db.delete(await db.get(Conversation, source_id))
        await db.commit()
        retried = await WorkflowExecutionService(db).retry(seeded.ctx, later.run.id)
        await db.commit()
        retry_row = await runs.get_run(db, retried.id, organization_id=seeded.org.id)
        assert retry_row.has_chat_source is True
        assert retry_row.source_conversation_id is retry_row.source_message_id is None
        deleted_source = dataclasses.replace(seeded, run=retry_row)
    assert (await drive(deleted_source)).status == WorkflowRunStatus.FAILED.value
    assert recorder.prompts == []
