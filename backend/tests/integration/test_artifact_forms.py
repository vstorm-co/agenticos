"""A page's form: declared at publish, submitted to from its public link, on real rows.

A version may name one workflow whose live version starts from a published Form
trigger. On the page's public link and in its embeds the page sends values to it;
the form's own checks decide, the run starts as the form's publisher, and the run
records the page. The refusals assert the sentence the model reads.
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError, RateLimitError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.artifact import ArtifactMediaType
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.models.workflow import Workflow
from app.db.models.workflow_exposure import WorkflowExposure
from app.db.models.workflow_run import WorkflowRun, WorkflowRunTrigger
from app.repositories import artifact_repo
from app.schemas.artifact import ActionRequest, ArtifactPublicLinkUpdate, PublicFormSubmission
from app.services import artifact as artifacts
from app.services import rate_limit
from app.services.artifact import ArtifactService
from app.services.artifact_actions import KEPT, LIVE_ACTIONS, NO_PERSON
from app.services.file_storage import LocalFileStorage
from app.services.workflow_execution.exceptions import WorkflowRunInputInvalidError
from tests.integration.test_workflow_exposures import (
    FORM,
    _ctx,
    _graph,
    _org,
    _publish,
    _user,
    _workflow,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[LocalFileStorage]:
    local = LocalFileStorage(tmp_path)
    with (
        patch("app.services.artifact.get_file_storage", return_value=local),
        patch("app.services.file_storage.get_file_storage", return_value=local),
    ):
        yield local


@dataclass
class _World:
    db: AsyncSession
    owner: User
    org: Organization
    agent: Agent
    form: Workflow
    exposure_id: uuid.UUID
    page_id: uuid.UUID | None = None

    @property
    def ctx(self) -> AuthContext:
        return _ctx(self.owner, self.org)

    async def bind(self, *workflows: Workflow) -> frozenset[uuid.UUID]:
        """The agent's current spec binds exactly these in its Workflows capability."""
        spec = AgentSpec(
            name="Reporter",
            capabilities=[
                {"id": "workflows", "config": {"workflow_ids": [str(w.id) for w in workflows]}}
            ],
        )
        number = len((await self.db.execute(select(AgentVersion))).all()) + 1
        version = AgentVersion(
            id=uuid.uuid4(),
            agent_id=self.agent.id,
            organization_id=self.org.id,
            version=number,
            spec=spec.model_dump(mode="json"),
        )
        self.db.add(version)
        await self.db.flush()
        self.agent.current_version_id = version.id
        await self.db.flush()
        return frozenset(w.id for w in workflows)

    async def publish(
        self,
        body: str = "<p>v1</p>",
        *,
        form: uuid.UUID | str | None = None,
        actions: list[ActionRequest] | None = None,
        allowed: tuple[Workflow, ...] | None = None,
        person: bool = True,
    ) -> artifacts.PublishedArtifact:
        published = await artifacts.publish_with(
            self.db,
            organization_id=self.org.id,
            agent_id=self.agent.id,
            owner_user_id=self.owner.id,
            run_id=None,
            name="contact",
            title="Contact",
            media_type=ArtifactMediaType.HTML,
            data=body.encode(),
            run_person=self.owner.id if person else None,
            actions=actions,
            workflow_ids=await self.bind(*(allowed if allowed is not None else (self.form,))),
            form=form,
        )
        self.page_id = published.artifact_id
        return published

    async def stored(self, number: int) -> list[dict]:
        assert self.page_id is not None
        version = await artifact_repo.get_version_by_number(self.db, self.page_id, number)
        assert version is not None
        return version.actions

    async def public_key(self, *, password: str | None = None) -> str:
        assert self.page_id is not None
        service = ArtifactService(self.db)
        detail = await service.set_public_link(self.ctx, self.page_id)
        if password is not None:
            await service.update_public_link(
                self.ctx, self.page_id, ArtifactPublicLinkUpdate(password=password)
            )
        assert detail.public_url is not None
        return detail.public_url.rsplit("/", 1)[1]

    async def pause(self) -> None:
        exposure = await self.db.get(WorkflowExposure, self.exposure_id)
        assert exposure is not None
        exposure.is_active = False
        await self.db.flush()


async def _world(db: AsyncSession) -> _World:
    owner = await _user(db)
    org = await _org(db, owner=owner)
    form = await _workflow(db, org=org, owner=owner)
    published = await _publish(db, _ctx(owner, org), form, _graph("trigger.form", FORM))
    assert published.exposure is not None
    agent = Agent(
        organization_id=org.id,
        name="Reporter",
        created_by_user_id=owner.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
        status=AgentStatus.PUBLISHED.value,
        draft_spec={"name": "Reporter"},
    )
    db.add(agent)
    await db.flush()
    return _World(db, owner, org, agent, form, published.exposure.id)


_FITS = {"name": "Ada", "topic": "Demo"}
"""Values the form's fields take."""


async def _runs(db: AsyncSession) -> list[WorkflowRun]:
    return list((await db.execute(select(WorkflowRun))).scalars().all())


class TestDeclaringAForm:
    async def test_a_bound_form_is_stored_beside_the_actions_and_echoed(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        exposure = await db.get(WorkflowExposure, world.exposure_id)
        assert exposure is not None

        published = await world.publish(form="Echo")

        assert published.form == "Echo"
        assert published.actions == []
        assert await world.stored(1) == [
            {"form_workflow_id": str(world.form.id), "node_id": str(exposure.node_instance_id)}
        ]

    async def test_republishing_without_it_keeps_it_and_an_empty_name_removes_it(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form=world.form.id)
        first = await world.stored(1)

        kept = await world.publish("<p>v2</p>")
        removed = await world.publish("<p>v3</p>", form="")

        assert kept.form == KEPT
        assert await world.stored(2) == first
        assert removed.form is None
        assert await world.stored(3) == []

    async def test_changing_the_actions_keeps_the_form(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        manual = await _workflow(db, org=world.org, owner=world.owner)
        manual.name = "Approve"
        await _publish(db, world.ctx, manual, _graph("trigger.manual"))
        await world.publish(form="Echo", allowed=(world.form, manual))
        form_row = (await world.stored(1))[0]

        published = await world.publish(
            "<p>v2</p>", actions=[ActionRequest(workflow="Approve")], allowed=(world.form, manual)
        )

        assert published.form == KEPT
        assert await world.stored(2) == [
            {"workflow_id": str(manual.id), "label": "Approve"},
            form_row,
        ]

    async def test_a_workflow_the_agent_does_not_bind_is_refused(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)

        with pytest.raises(BadRequestError) as refused:
            await world.publish(form="Echo", allowed=())

        assert "is not bound in this agent's Workflows capability" in refused.value.message

    async def test_a_workflow_that_does_not_start_from_a_form_is_refused(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        manual = await _workflow(db, org=world.org, owner=world.owner)
        manual.name = "Approve"
        await _publish(db, world.ctx, manual, _graph("trigger.manual"))

        with pytest.raises(BadRequestError) as refused:
            await world.publish(form="Approve", allowed=(manual,))

        assert refused.value.message == (
            "Workflow 'Approve' does not start from a Form trigger, so a page cannot send to it."
        )

    async def test_a_paused_form_is_refused(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.pause()

        with pytest.raises(BadRequestError) as refused:
            await world.publish(form="Echo")

        assert refused.value.message == (
            "Workflow 'Echo' has its form paused, so a page cannot send to it."
        )

    @pytest.mark.security
    async def test_a_run_with_nobody_behind_it_neither_declares_nor_removes_one(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)

        with pytest.raises(AuthorizationError) as declaring:
            await world.publish(form="Echo", person=False)
        await world.publish(form="Echo")
        with pytest.raises(AuthorizationError) as removing:
            await world.publish(form="", person=False)

        assert declaring.value.message == NO_PERSON
        assert removing.value.message == LIVE_ACTIONS

    @pytest.mark.security
    async def test_restoring_a_version_whose_form_was_paused_since_is_refused(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form="Echo")
        await world.publish("<p>v2</p>", form="")
        assert world.page_id is not None
        first = await artifact_repo.get_version_by_number(db, world.page_id, 1)
        assert first is not None
        await world.pause()

        with pytest.raises(AuthorizationError) as refused:
            await ArtifactService(db).restore_version(world.ctx, world.page_id, first.id)

        assert "has its form paused" in refused.value.message


class TestSendingFromThePublicLink:
    async def test_values_start_one_run_as_the_form_s_publisher_naming_the_page(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form="Echo")
        key = await world.public_key()
        values = {"name": "Ada", "seats": 3, "topic": "Demo"}

        thanks = await ArtifactService(db).submit_public_form(
            key, PublicFormSubmission(version=1, values=values)
        )

        assert thanks.message == "Thank you - your answers were sent."
        (run,) = await _runs(db)
        assert run.triggered_by == WorkflowRunTrigger.FORM.value
        assert (run.input, run.execution_principal_user_id) == (values, world.owner.id)
        assert (run.source_artifact_id, run.source_version_number) == (world.page_id, 1)

    async def test_values_that_do_not_fit_are_named_and_start_nothing(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form="Echo")
        key = await world.public_key()

        with pytest.raises(WorkflowRunInputInvalidError) as refused:
            await ArtifactService(db).submit_public_form(
                key, PublicFormSubmission(version=1, values={"seats": "3"})
            )

        assert {p["field"] for p in refused.value.details["problems"]} == {
            "name",
            "seats",
            "topic",
        }
        assert await _runs(db) == []

    @pytest.mark.security
    async def test_a_filled_in_trap_is_thanked_and_starts_nothing(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form="Echo")
        key = await world.public_key()

        await ArtifactService(db).submit_public_form(
            key, PublicFormSubmission(version=1, values={"name": "x"}, website="spam.example")
        )

        assert await _runs(db) == []

    @pytest.mark.security
    @pytest.mark.parametrize("case", ["paused", "link-off", "other-version", "no-form"])
    async def test_a_closed_form_a_dead_link_or_a_stale_page_sends_nothing(
        self, db: AsyncSession, storage: LocalFileStorage, case: str
    ) -> None:
        world = await _world(db)
        await world.publish(form=None if case == "no-form" else "Echo")
        key = await world.public_key()
        assert world.page_id is not None
        if case == "paused":
            await world.pause()
        if case == "link-off":
            await ArtifactService(db).clear_public_link(world.ctx, world.page_id)

        with pytest.raises(NotFoundError):
            await ArtifactService(db).submit_public_form(
                key,
                PublicFormSubmission(
                    version=2 if case == "other-version" else 1, values={"name": "Ada"}
                ),
            )

        assert await _runs(db) == []

    @pytest.mark.security
    async def test_a_link_behind_a_password_sends_only_with_it(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form="Echo")
        key = await world.public_key(password="open sesame")
        service = ArtifactService(db)

        with pytest.raises(AuthorizationError):
            await service.submit_public_form(
                key, PublicFormSubmission(version=1, values={"name": "Ada"})
            )
        await service.submit_public_form(
            key, PublicFormSubmission(version=1, values=_FITS, password="open sesame")
        )

        assert len(await _runs(db)) == 1

    @pytest.mark.security
    async def test_the_page_spends_the_form_s_own_allowance(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        """However many pages send to a form, it takes no more than its link would."""
        world = await _world(db)
        await world.publish(form="Echo")
        key = await world.public_key()
        exposure = await db.get(WorkflowExposure, world.exposure_id)
        assert exposure is not None
        spent = AsyncMock(return_value=rate_limit.Decision(allowed=False, retry_after_seconds=20))

        with (
            patch.object(rate_limit, "form_submission_allowed", new=spent),
            pytest.raises(RateLimitError),
        ):
            await ArtifactService(db).submit_public_form(
                key, PublicFormSubmission(version=1, values={"name": "Ada"})
            )

        spent.assert_awaited_once_with(exposure.form_token)
        assert await _runs(db) == []

    @pytest.mark.security
    async def test_only_the_public_address_of_a_page_with_a_form_may_submit(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world = await _world(db)
        await world.publish(form="Echo")
        key = await world.public_key()
        service = ArtifactService(db)

        public = await service.public_view(key)

        assert public.view is not None and public.view.form_enabled is True
        token = public.view.url.rsplit("/", 1)[1]
        served = await service.content(token)
        assert b'"form": true' in served.document
