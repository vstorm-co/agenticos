"""What the card of an archive, a sync change or a Keep says, read as the run's person."""

import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.agents.deps import AgentDeps
from app.agents.platform_describers import platform_describer
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.schemas.resource_usage import AgentUsage
from app.services.authz import PrincipalService

pytestmark = pytest.mark.anyio

ORG, PERSON, AGENT, ITEM, SOURCE = (uuid.uuid4() for _ in range(5))
DEPS = AgentDeps(organization_id=ORG, run_person=PERSON)


def _usage(*names: str) -> list[AgentUsage]:
    return [AgentUsage(id=uuid.uuid4(), name=name, slug=name.lower()) for name in names]


@pytest.fixture(autouse=True)
def services(monkeypatch: pytest.MonkeyPatch) -> dict[str, set[uuid.UUID]]:
    @asynccontextmanager
    async def context() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    async def member(
        _db: object, organization_id: object, user_id: str | None
    ) -> AuthContext | None:
        assert user_id is not None
        return AuthContext(user_id=uuid.UUID(user_id), organization_id=ORG, role="builder")

    acting: dict[str, set[uuid.UUID]] = {"ids": {ITEM}}

    async def actionable(
        _db: object, _ctx: object, _type: str, ids: list[uuid.UUID]
    ) -> set[uuid.UUID]:
        return set(ids) & acting["ids"]

    monkeypatch.setattr("app.agents.platform_describers.get_db_context", context)
    monkeypatch.setattr(PrincipalService, "for_agent_tool", member)
    monkeypatch.setattr("app.services.housekeeping.visibility.actionable_ids", actionable)
    monkeypatch.setattr(
        "app.repositories.housekeeping.resources",
        AsyncMock(return_value=[SimpleNamespace(id=ITEM, name="Old docs")]),
    )
    monkeypatch.setattr(
        "app.services.agent_registry.AgentRegistryService.get",
        AsyncMock(return_value=SimpleNamespace(id=AGENT, name="Support")),
    )
    return acting


async def _describe(tool: str, args: Mapping[str, object]) -> dict[str, str] | None:
    describe = platform_describer(f"agenticos_{tool}")
    assert describe is not None
    return await describe(DEPS, args)


async def test_an_agent_archive_names_the_agent_and_keeps_what_it_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.agent_archive.AgentArchiveService.impact",
        AsyncMock(return_value=SimpleNamespace(counts={"routine": 2, "watch": 0})),
    )

    described = await _describe("archive_agent", {"agent_id": str(AGENT)})

    assert described == {"agent": "Support", "routine": "2", "watch": "0"}


async def test_a_routine_archive_names_the_routine_and_its_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    weekly = uuid.uuid4()
    monkeypatch.setattr(
        "app.services.agent_trigger.AgentTriggerService.list_for_agent",
        AsyncMock(
            return_value=[
                SimpleNamespace(id=weekly, name="Weekly report"),
                SimpleNamespace(id=ITEM, name=None),
            ]
        ),
    )

    def call(routine_id: uuid.UUID) -> dict[str, object]:
        return {"agent_id": str(AGENT), "routine_id": str(routine_id)}

    assert await _describe("archive_routine", call(weekly)) == {
        "routine": "Weekly report",
        "named": "yes",
        "agent": "Support",
    }
    assert await _describe("archive_routine", call(ITEM)) == {
        "routine": "",
        "named": "no",
        "agent": "Support",
    }
    assert await _describe("archive_routine", call(uuid.uuid4())) is None


@pytest.mark.parametrize(
    ("agents", "hidden", "bound"),
    [
        (("Support", "Billing"), 0, {"bound": "named", "agents": "Support, Billing"}),
        ((), 2, {"bound": "hidden", "agents": ""}),
        ((), 0, {"bound": "none", "agents": ""}),
    ],
)
async def test_archiving_a_bound_resource_names_the_agents_that_will_skip_it(
    monkeypatch: pytest.MonkeyPatch,
    agents: tuple[str, ...],
    hidden: int,
    bound: dict[str, str],
) -> None:
    impact = SimpleNamespace(agents=_usage(*agents), hidden_agents=hidden)
    for target in (
        "app.services.knowledge_base.KnowledgeBaseService.archive_impact",
        "app.services.skills.SkillService.archive_impact",
        "app.services.mcp_connection.McpConnectionService.archive_impact",
        "app.services.mcp_connection.McpConnectionService.archive_impact_for_org",
    ):
        monkeypatch.setattr(target, AsyncMock(return_value=impact))

    for tool, args in (
        ("archive_knowledge_base", {"kb_id": str(ITEM)}),
        ("archive_skill", {"skill_id": str(ITEM)}),
        ("archive_mcp_connection", {"connection_id": str(ITEM), "personal": True}),
        ("archive_mcp_connection", {"connection_id": str(ITEM), "personal": False}),
    ):
        assert await _describe(tool, args) == {"name": "Old docs", **bound}, tool


async def test_a_workflow_archive_names_the_workflow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.workflow_registry.WorkflowRegistryService.get",
        AsyncMock(return_value=SimpleNamespace(name="Invoices")),
    )

    assert await _describe("archive_workflow", {"workflow_id": str(ITEM)}) == {
        "workflow": "Invoices"
    }


async def test_a_sync_change_names_the_source_and_its_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.knowledge_base.KnowledgeBaseService.get_for_write",
        AsyncMock(return_value=SimpleNamespace(name="Handbook")),
    )
    monkeypatch.setattr(
        "app.services.collection_access.CollectionAccessService.kb_sync_source",
        AsyncMock(return_value=SimpleNamespace(name="Drive folder")),
    )

    described = await _describe(
        "update_knowledge_source", {"kb_id": str(ITEM), "source_id": str(SOURCE), "active": False}
    )

    assert described == {"source": "Drive folder", "base": "Handbook"}


async def test_a_keep_names_the_resource_and_how_long() -> None:
    call = {"resource_type": "knowledge_base", "resource_id": str(ITEM), "duration": "6m"}

    assert await _describe("keep_resource", call) == {"name": "Old docs", "duration": "6m"}


@pytest.mark.security
async def test_a_resource_the_person_may_not_act_on_describes_nothing(
    monkeypatch: pytest.MonkeyPatch, services: dict[str, set[uuid.UUID]]
) -> None:
    services["ids"] = set()
    monkeypatch.setattr(
        "app.services.knowledge_base.KnowledgeBaseService.archive_impact",
        AsyncMock(return_value=SimpleNamespace(agents=[], hidden_agents=0)),
    )
    keep = {"resource_type": "knowledge_base", "resource_id": str(ITEM), "duration": "3m"}

    assert await _describe("keep_resource", keep) is None
    assert await _describe("archive_knowledge_base", {"kb_id": str(ITEM)}) is None


@pytest.mark.security
async def test_a_refused_impact_describes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.skills.SkillService.archive_impact",
        AsyncMock(side_effect=NotFoundError(message="Skill not found")),
    )

    assert await _describe("archive_skill", {"skill_id": str(ITEM)}) is None


@pytest.mark.security
async def test_a_personal_connection_needs_a_person(monkeypatch: pytest.MonkeyPatch) -> None:
    async def nobody(_db: object, organization_id: object, user_id: str | None) -> AuthContext:
        return AuthContext(user_id=None, organization_id=ORG, role="builder")

    monkeypatch.setattr(PrincipalService, "for_agent_tool", nobody)
    impact = AsyncMock()
    monkeypatch.setattr("app.services.mcp_connection.McpConnectionService.archive_impact", impact)

    call = {"connection_id": str(ITEM), "personal": True}
    assert await _describe("archive_mcp_connection", call) is None
    impact.assert_not_awaited()


@pytest.mark.parametrize(
    ("tool", "args", "expected"),
    [
        (
            "archive_skill_fork",
            {"skill_id": str(ITEM), "fork_id": str(ITEM)},
            {"fork": "Old docs", "skill": "Old docs"},
        ),
        ("deactivate_channel_bot", {"bot_id": str(ITEM)}, {"bot": "Old docs"}),
        ("archive_watch", {"watch_id": str(ITEM)}, {"watch": "Old docs"}),
    ],
)
async def test_a_fork_bot_or_watch_card_names_what_it_acts_on(
    tool: str, args: dict[str, str], expected: dict[str, str]
) -> None:
    assert await _describe(tool, args) == expected


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("archive_skill_fork", {"skill_id": str(ITEM), "fork_id": str(uuid.uuid4())}),
        ("deactivate_channel_bot", {"bot_id": str(uuid.uuid4())}),
        ("archive_watch", {"watch_id": str(uuid.uuid4())}),
    ],
)
async def test_a_fork_bot_or_watch_the_person_may_not_act_on_describes_nothing(
    tool: str, args: dict[str, str]
) -> None:
    assert await _describe(tool, args) is None
