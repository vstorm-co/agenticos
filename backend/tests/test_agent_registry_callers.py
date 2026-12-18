"""Publishing a delegate and moving the agents that pin it, in one decision.

A parent pins each delegate's version, so a fix to the delegate reaches nobody
until the parent is republished with the pin moved. `update_callers` makes that
one publish instead of one per caller, without weakening the rule that nothing
moves unless somebody named it: every caller is listed by id, each must be one
the publisher may see and republish, and any refusal refuses the whole publish.
"""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.agent import Agent, AgentStatus
from app.schemas.agent import AgentPublish
from app.services import agent_registry
from app.services.agent_registry import AgentRegistryService
from tests.test_agent_registry import _agent, _ctx, _db, _version

pytestmark = pytest.mark.anyio


def _pinning(delegate_id: UUID, version_id: UUID, *, name: str = "Lead") -> AgentSpec:
    return AgentSpec(
        name=name,
        subagents=[{"agent_id": str(delegate_id), "agent_version_id": str(version_id)}],
    )


def _row_version(agent_id: UUID, *, number: int, spec: AgentSpec | None = None) -> Any:
    version = _version(agent_id, number=number, spec=spec)
    # What a real row answers for the fields `AgentVersionRead` reads beyond the
    # columns: a MagicMock would answer a mock and fail validation.
    version.overrides = []
    version.published_by_email = None
    return version


class _World:
    """One delegate, published at v2, and the callers that pin its v1."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, ctx: AuthContext) -> None:
        self.ctx = ctx
        self.monkeypatch = monkeypatch
        self.delegate = _agent(ctx, name="Backend Developer", status=AgentStatus.PUBLISHED.value)
        self.old = _row_version(self.delegate.id, number=1)
        self.new = _row_version(self.delegate.id, number=2)
        self.delegate.current_version_id = self.new.id
        self.callers: dict[UUID, tuple[Any, Any]] = {}
        self.visible: set[UUID] | None = None
        self.visible_workflows: set[UUID] | None = None
        self.publishable: set[UUID] | None = None
        self.published: list[dict[str, Any]] = []
        monkeypatch.setattr(
            agent_registry.agent_repo, "pinning_callers", AsyncMock(side_effect=self._pairs)
        )
        self.get_agent = AsyncMock(side_effect=self._get)
        monkeypatch.setattr(agent_registry.agent_repo, "get", self.get_agent)
        monkeypatch.setattr(
            agent_registry.agent_repo, "get_many", AsyncMock(side_effect=self._many)
        )
        monkeypatch.setattr(
            agent_registry.agent_repo, "get_version", AsyncMock(side_effect=self._version)
        )
        monkeypatch.setattr(
            agent_registry.agent_repo,
            "get_versions_by_ids",
            AsyncMock(side_effect=self._versions),
        )
        monkeypatch.setattr(
            "app.services.authz.engine.AuthorizationService.accessible_ids",
            AsyncMock(side_effect=self._access),
        )
        monkeypatch.setattr(
            agent_registry.workflow_repo, "get_by_ids", AsyncMock(side_effect=self._workflows)
        )
        monkeypatch.setattr(
            agent_registry.organization_assistant_repo, "get", AsyncMock(return_value=None)
        )

    def caller(
        self, name: str = "Lead", *, pins: UUID | None = None, draft: AgentSpec | None = None
    ):
        row = _agent(self.ctx, name=name, status=AgentStatus.PUBLISHED.value)
        spec = _pinning(self.delegate.id, pins or self.old.id, name=name)
        version = _row_version(row.id, number=7, spec=spec)
        row.current_version_id = version.id
        row.draft_spec = (draft or spec).model_dump(mode="json")
        self.callers[row.id] = (row, version)
        return row

    async def _pairs(self, _db: Any, *, agent_id: UUID, organization_id: UUID):
        assert agent_id == self.delegate.id and organization_id == self.ctx.organization_id
        return list(self.callers.values())

    async def _get(self, _db: Any, agent_id: UUID, *, organization_id: UUID, **_: Any):
        if agent_id == self.delegate.id:
            return self.delegate
        pair = self.callers.get(agent_id)
        return pair[0] if pair else None

    async def _many(
        self, _db: Any, agent_ids: list[UUID], *, organization_id: UUID
    ) -> dict[UUID, Agent]:
        assert organization_id == self.ctx.organization_id
        return {
            agent_id: self.callers[agent_id][0]
            for agent_id in agent_ids
            if agent_id in self.callers
        }

    async def _version(self, _db: Any, version_id: UUID, *, organization_id: UUID):
        for _row, version in self.callers.values():
            if version.id == version_id:
                return version
        return None

    async def _versions(self, _db: Any, version_ids: list[UUID], *, organization_id: UUID):
        known = {self.old.id: self.old, self.new.id: self.new}
        return {version_id: known[version_id] for version_id in version_ids if version_id in known}

    async def _access(self, _principal: Any, action: Any, rows: Any):
        from app.services.authz import Action

        ids = {row.id for row in rows}
        allowed = {
            Action.AGENTS_VIEW: None,
            Action.AGENTS_CONFIGURATION: self.visible,
            Action.WORKFLOWS_VIEW: self.visible_workflows,
            Action.AGENTS_PUBLISH: self.publishable,
        }[action]
        return ids if allowed is None else ids & allowed

    async def _workflows(
        self, _db: Any, workflow_ids: list[UUID], *, organization_id: UUID
    ) -> list[SimpleNamespace]:
        assert organization_id == self.ctx.organization_id
        return [SimpleNamespace(id=workflow_id) for workflow_id in workflow_ids]

    def service(self) -> AgentRegistryService:
        service = AgentRegistryService(_db())
        self.monkeypatch.setattr(service, "get", AsyncMock(return_value=self.delegate))
        self.monkeypatch.setattr(service, "publish", AsyncMock(return_value=self.new))

        async def publish_spec(ctx, agent_id, spec, *, draft, note=None):
            self.published.append(
                {"agent_id": agent_id, "spec": spec, "draft": draft, "note": note}
            )
            return _row_version(agent_id, number=8, spec=spec)

        self.monkeypatch.setattr(service, "publish_spec", AsyncMock(side_effect=publish_spec))
        return service

    def refuse_publish(self, service: AgentRegistryService, error: BadRequestError) -> None:
        self.monkeypatch.setattr(service, "publish_spec", AsyncMock(side_effect=error))


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    return _World(monkeypatch, _ctx())


class TestListingCallers:
    async def test_each_caller_says_what_it_pins_and_whether_that_is_behind(self, world):
        behind = world.caller("Lead")
        current = world.caller("Reviewer", pins=world.new.id)

        listed = await world.service().callers(world.ctx, world.delegate.id)

        by_id = {item.agent_id: item for item in listed.items}
        assert by_id[behind.id].pinned_version == 1 and by_id[behind.id].stale
        assert by_id[current.id].pinned_version == 2 and not by_id[current.id].stale
        assert all(item.can_publish for item in listed.items)
        assert listed.hidden == 0

    @pytest.mark.security
    async def test_a_discoverable_callers_pin_requires_configuration_access(self, world):
        seen = world.caller("Lead")
        world.caller("Secret team")
        world.visible = {seen.id}
        world.publishable = set()

        listed = await world.service().callers(world.ctx, world.delegate.id)

        assert [item.agent_id for item in listed.items] == [seen.id]
        assert not listed.items[0].can_publish
        assert listed.hidden == 1

    async def test_a_pin_whose_version_is_gone_has_no_number(self, world):
        world.caller("Lead", pins=uuid4())

        listed = await world.service().callers(world.ctx, world.delegate.id)

        assert listed.items[0].pinned_version is None
        assert listed.items[0].stale

    async def test_a_workflow_step_s_agent_is_never_offered(self, world):
        """Only its workflow step changes it, so `publish_spec` would refuse and roll back."""
        step = world.caller("Step agent")
        step.workflow_id = uuid4()

        listed = await world.service().callers(world.ctx, world.delegate.id)

        assert [(item.agent_id, item.can_publish) for item in listed.items] == [(step.id, False)]

    @pytest.mark.security
    async def test_workflow_access_decides_if_a_step_agent_is_visible(self, world):
        seen = world.caller("Visible step")
        seen.workflow_id = uuid4()
        hidden = world.caller("Hidden step")
        hidden.workflow_id = uuid4()
        world.visible = {hidden.id}
        world.visible_workflows = {seen.workflow_id}

        listed = await world.service().callers(world.ctx, world.delegate.id)

        assert [(item.agent_id, item.can_publish) for item in listed.items] == [(seen.id, False)]
        assert listed.hidden == 1

    @pytest.mark.security
    async def test_a_builder_cannot_select_or_republish_the_ai_architect(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        world = _World(monkeypatch, _ctx(OrgRoleName.BUILDER))
        lead = world.caller("Lead")
        architect = world.caller("AI Architect")
        monkeypatch.setattr(
            agent_registry.organization_assistant_repo,
            "get",
            AsyncMock(return_value=SimpleNamespace(agent_id=architect.id)),
        )
        service = world.service()

        listed = await service.callers(world.ctx, world.delegate.id)

        assert {item.agent_id: item.can_publish for item in listed.items} == {
            lead.id: True,
            architect.id: False,
        }
        with pytest.raises(AuthorizationError) as refused:
            await service.publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[lead.id, architect.id]
            )
        assert refused.value.details == {"agent_ids": [architect.id]}
        assert world.published == []


class TestPublishingWithCallers:
    async def test_a_builder_can_republish_a_caller_without_an_installed_architect(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        world = _World(monkeypatch, _ctx(OrgRoleName.BUILDER))
        lead = world.caller("Lead")
        service = world.service()

        listed = await service.callers(world.ctx, world.delegate.id)
        assert [(item.agent_id, item.can_publish) for item in listed.items] == [(lead.id, True)]

        published = await service.publish_with_callers(
            world.ctx, world.delegate.id, note=None, update_callers=[lead.id]
        )
        assert [item.agent_id for item in published.callers_updated] == [lead.id]

    async def test_publish_locks_the_delegate_with_its_callers_in_id_order(self, world):
        lead = world.caller("Lead")
        reviewer = world.caller("Reviewer")
        service = world.service()

        async def publish(_ctx: AuthContext, agent_id: UUID, *, note: str | None):
            locked = [
                call.args[1]
                for call in world.get_agent.await_args_list
                if call.kwargs.get("for_update")
            ]
            assert locked == sorted([agent_id, lead.id, reviewer.id])
            return world.new

        world.monkeypatch.setattr(service, "publish", publish)
        await service.publish_with_callers(
            world.ctx, world.delegate.id, note=None, update_callers=[reviewer.id, lead.id]
        )

    async def test_no_callers_named_is_an_ordinary_publish(self, world):
        world.caller("Lead")
        service = world.service()

        result = await service.publish_with_callers(
            world.ctx, world.delegate.id, note="fix", update_callers=[]
        )

        service.publish.assert_awaited_once_with(world.ctx, world.delegate.id, note="fix")
        assert result.version == 2
        assert result.callers_updated == []
        assert world.published == []

    async def test_each_named_caller_is_republished_with_its_pin_and_draft_moved(self, world):
        draft = AgentSpec(
            name="Lead",
            instructions="An unfinished edit",
            subagents=[
                {"agent_id": str(world.delegate.id), "agent_version_id": str(world.old.id)},
            ],
        )
        lead = world.caller("Lead", draft=draft)

        result = await world.service().publish_with_callers(
            world.ctx, world.delegate.id, note=None, update_callers=[lead.id, lead.id]
        )

        [published] = world.published
        assert published["agent_id"] == lead.id
        assert published["spec"].subagents[0].agent_version_id == world.new.id
        assert published["draft"].subagents[0].agent_version_id == world.new.id
        assert published["draft"].instructions == "An unfinished edit"
        assert published["note"] == "Moved Backend Developer to version 2"
        assert [(c.agent_id, c.name, c.version) for c in result.callers_updated] == [
            (lead.id, "Lead", 8)
        ]

    async def test_a_draft_that_no_longer_pins_the_delegate_keeps_its_own_choice(self, world):
        lead = world.caller("Lead", draft=AgentSpec(name="Lead"))

        await world.service().publish_with_callers(
            world.ctx, world.delegate.id, note=None, update_callers=[lead.id]
        )

        assert world.published[0]["draft"].subagents == []

    async def test_an_agent_that_does_not_pin_it_is_refused_by_field(self, world):
        stranger = uuid4()

        with pytest.raises(BadRequestError) as refused:
            await world.service().publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[stranger]
            )

        assert "Backend Developer" in refused.value.message
        assert refused.value.details["fields"][0]["field"] == "update_callers"
        assert world.published == []

    @pytest.mark.parametrize("reason", ["hidden", "archived", "unpublished", "version gone"])
    async def test_a_caller_that_is_not_one_any_more_is_refused(self, world, reason):
        lead = world.caller("Lead")
        row, version = world.callers[lead.id]
        if reason == "hidden":
            world.visible = set()
        elif reason == "archived":
            row.status = AgentStatus.ARCHIVED.value
        elif reason == "unpublished":
            row.current_version_id = None
        else:
            version.id = uuid4()

        with pytest.raises(BadRequestError):
            await world.service().publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[lead.id]
            )
        assert world.published == []
        assert not any(call.kwargs.get("for_update") for call in world.get_agent.await_args_list)

    async def test_a_caller_republished_without_the_pin_is_refused(self, world):
        lead = world.caller("Lead")
        row, version = world.callers[lead.id]
        service = world.service()

        async def republished_while_locking(
            db: AsyncSession, agent_id: UUID, *, organization_id: UUID, for_update: bool = False
        ) -> Agent | None:
            if for_update and agent_id == lead.id:
                version.spec = AgentSpec(name="Lead").model_dump(mode="json")
            return await world._get(db, agent_id, organization_id=organization_id)

        world.get_agent.side_effect = republished_while_locking

        with pytest.raises(BadRequestError):
            await service.publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[row.id]
            )
        service.publish.assert_not_awaited()

    @pytest.mark.security
    async def test_a_caller_the_publisher_may_not_republish_refuses_the_whole_publish(self, world):
        lead = world.caller("Lead")
        reviewer = world.caller("Reviewer")
        world.publishable = {reviewer.id}

        with pytest.raises(AuthorizationError) as refused:
            await world.service().publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[lead.id, reviewer.id]
            )

        assert "'Lead'" in refused.value.message
        assert refused.value.details == {"agent_ids": [lead.id]}
        assert world.published == []
        assert not any(call.kwargs.get("for_update") for call in world.get_agent.await_args_list)

    @pytest.mark.security
    async def test_a_workflow_step_s_agent_refuses_the_publish_before_anything_moves(self, world):
        step = world.caller("Step agent")
        step.workflow_id = uuid4()

        with pytest.raises(AuthorizationError) as refused:
            await world.service().publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[step.id]
            )

        assert refused.value.details == {"agent_ids": [step.id]}
        assert world.published == []

    async def test_a_caller_that_does_not_publish_with_the_new_pin_is_named(self, world):
        lead = world.caller("Lead")
        service = world.service()
        world.refuse_publish(
            service,
            BadRequestError(message="Agent spec is invalid", details={"problems": ["a cycle"]}),
        )

        with pytest.raises(BadRequestError) as refused:
            await service.publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[lead.id]
            )

        assert refused.value.message.startswith(
            "'Lead' does not publish with 'Backend Developer' version 2"
        )
        assert refused.value.details == {"agent_id": lead.id, "problems": ["a cycle"]}

    async def test_a_refusal_with_no_details_still_reports_no_problems(self, world):
        lead = world.caller("Lead")
        service = world.service()
        world.refuse_publish(service, BadRequestError(message="Refused"))

        with pytest.raises(BadRequestError) as refused:
            await service.publish_with_callers(
                world.ctx, world.delegate.id, note=None, update_callers=[lead.id]
            )

        assert refused.value.details == {"agent_id": lead.id, "problems": []}


def test_repinning_leaves_other_delegates_alone() -> None:
    moved, kept, new = uuid4(), uuid4(), uuid4()
    other_version = uuid4()
    spec = AgentSpec(
        name="Lead",
        subagents=[
            {"agent_id": str(moved), "agent_version_id": str(uuid4())},
            {"agent_id": str(kept), "agent_version_id": str(other_version)},
        ],
    )

    repinned = agent_registry._repinned(spec, moved, new)

    assert [ref.agent_version_id for ref in repinned.subagents] == [new, other_version]
    assert agent_registry._pin_of(repinned, kept) == other_version
    assert agent_registry._pin_of(repinned, uuid4()) is None


def test_one_publish_names_at_most_fifty_callers() -> None:
    assert AgentPublish().update_callers == []
    with pytest.raises(ValidationError):
        AgentPublish(update_callers=[uuid4() for _ in range(51)])
