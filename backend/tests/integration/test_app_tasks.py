"""App tasks on real rows (#3712): a member's work through an App, kept as one thing.

The acceptance path: a member opens an App in a Project, gives it files, saves answers
and starts processing; another member finds the task under the Project, sees its state
and opens its results, which are the same Project files the App shows. Replacing an
input makes a visible revision, and cleaning up an idle task's copies keeps its results.
"""

import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import Perm
from app.db.models.app_task import AppTask, AppTaskEvent, AppTaskFile
from app.db.models.artifact import ArtifactMediaType
from app.db.models.background_job import BackgroundJob
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel
from app.db.models.workflow import Workflow
from app.db.models.workflow_file import WorkflowFile
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus
from app.repositories import resource_grant as resource_grant_repo
from app.repositories import workflow_file as workflow_file_repo
from app.repositories import workflow_log_entry as workflow_log_repo
from app.schemas.app_task import AppTaskCreate, AppTaskDestination
from app.schemas.artifact import ArtifactActionRunCreate
from app.schemas.workflow_log_entry import LogFilters
from app.services import artifact as artifacts
from app.services import artifact_actions
from app.services.app_task import AppTaskService
from app.services.artifact import ArtifactService
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.file_storage import LocalFileStorage
from app.services.project import ProjectService
from app.services.workflow_execution import WorkflowExecutionService
from app.services.workflow_execution.delivery import deliver_result
from app.services.workflow_execution.exceptions import (
    WorkflowRunInputInvalidError,
    WorkflowRunNotFoundError,
)
from app.services.workflow_execution.staged_files import Upload
from tests.integration.test_artifact_action_runs import _live, _page, _served_id, _viewer
from tests.integration.test_artifact_actions import _World, _world

pytestmark = pytest.mark.anyio

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"
FIELDS = [
    {"name": "source", "type": "file"},
    {"name": "references", "type": "files", "required": False},
    {"name": "brief", "type": "text", "required": False},
]


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[LocalFileStorage]:
    local = LocalFileStorage(tmp_path)
    with (
        patch("app.services.artifact.get_file_storage", return_value=local),
        patch("app.services.file_storage.get_file_storage", return_value=local),
        patch("app.services.app_task.get_file_storage", return_value=local),
        patch("app.services.workflow_execution.staged_files.get_file_storage", return_value=local),
    ):
        yield local


async def _project(world: _World) -> Project:
    project = Project(
        id=uuid.uuid4(),
        organization_id=world.org.id,
        owner_user_id=world.boss.user_id,
        name="Quotes",
        instructions="",
        backend="state",
        visibility="org",
    )
    world.db.add(project)
    await world.db.flush()
    return project


async def _setup(db: AsyncSession) -> tuple[_World, Workflow, uuid.UUID, Project]:
    world = await _world(db)
    workflow = await _live(world, "Quote", fields=FIELDS)
    page_id = await _page(world, workflow)
    return world, workflow, page_id, await _project(world)


async def _task(
    db: AsyncSession, ctx: Principal, page_id: uuid.UUID, project: Project | None
) -> uuid.UUID:
    artifact = await ArtifactService(db).get(ctx, page_id)
    destination = (
        AppTaskDestination(kind="project", project_id=project.id, folder="quotes/acme")
        if project is not None
        else AppTaskDestination(kind="personal")
    )
    created = await AppTaskService(db).create(
        ctx, artifact, AppTaskCreate(title="  ACME \n quote ", destination=destination)
    )
    return created.id


async def _submit(
    db: AsyncSession,
    ctx: Principal,
    page_id: uuid.UUID,
    workflow: Workflow,
    task_id: uuid.UUID,
    run_input: dict,
    key: str | None = None,
) -> uuid.UUID:
    started = await ArtifactService(db).start_action(
        ctx,
        page_id,
        await _served_id(db, ctx, page_id),
        workflow.id,
        ArtifactActionRunCreate(input=run_input, task_id=task_id, idempotency_key=key),
    )
    return started.run_id


async def _finish(
    db: AsyncSession, storage: LocalFileStorage, run_id: uuid.UUID, *names: str
) -> WorkflowRun:
    """End the run as succeeded, its output naming files it made."""
    run = await db.get(WorkflowRun, run_id)
    assert run is not None
    refs = []
    for index, name in enumerate(names):
        file_id = uuid.uuid4()
        path = f"workflow-files/{run.organization_id}/{run.id}/{file_id}"
        # Each its own bytes: a file holding what another of the name holds is not copied.
        body = f"result {name}" + (f" #{index + 1}" if names.index(name) != index else "")
        await storage.save_at(path, body.encode())
        row = await workflow_file_repo.create(
            db,
            file_id=file_id,
            organization_id=run.organization_id,
            workflow_run_id=run.id,
            producing_node_run_id=None,
            storage_path=path,
            content_type="text/plain",
            byte_size=len(body),
            filename=name,
        )
        refs.append(
            {
                "kind": "file",
                "file_id": str(row.id),
                "content_type": row.content_type,
                "byte_size": row.byte_size,
            }
        )
    run.status = WorkflowRunStatus.SUCCEEDED.value
    run.ended_at = datetime.now(UTC)
    run.output = {"text": "Done", "structured": {"files": refs}}
    await db.flush()
    return run


class TestTheAcceptancePath:
    @pytest.mark.security
    async def test_collaborators_submitting_the_same_inputs_each_get_their_own_run(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        task_id = await _task(db, world.olga, page_id, project)
        upload = await AppTaskService(db).add_upload(
            world.olga, task_id, field="source", filename="quote.pdf", data=PDF
        )
        inputs = {"source": str(upload.id)}
        first = await _submit(db, world.olga, page_id, workflow, task_id, inputs, key="first")
        with pytest.raises(ConflictError, match="The workflow run for this submission"):
            await _submit(db, world.boss, page_id, workflow, task_id, inputs, key="first")

        second = await _submit(db, world.boss, page_id, workflow, task_id, inputs, key="second")

        assert second != first
        artifact = await ArtifactService(db).get(world.boss, page_id)
        state = await artifact_actions.run_state(db, world.boss, artifact, second)
        assert state.task_id == task_id
        with pytest.raises(NotFoundError, match="Run not found"):
            await artifact_actions.run_state(db, world.boss, artifact, first)
        assert (
            await _submit(db, world.boss, page_id, workflow, task_id, inputs, key="second")
            == second
        )

    async def test_inputs_answers_a_run_and_its_results_are_one_task_in_the_project(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        member = world.olga
        service = AppTaskService(db)
        task_id = await _task(db, member, page_id, project)

        source = await service.add_upload(
            member, task_id, field="source", filename="spec.pdf", data=PDF
        )
        # The original is a Project file, beside the task's work; a second of the same
        # name is kept beside it, never over it.
        files = ProjectService(db)
        assert await files.file_bytes(member, project.id, path="quotes/acme/inputs/spec.pdf") == PDF
        again = await service.add_upload(
            member, task_id, field="references", filename="spec.pdf", data=PDF
        )
        assert again.presented is not None
        assert again.presented.path == "quotes/acme/inputs/spec (2).pdf"

        saved = await service.save_state(
            member, task_id, state={"margin": 12}, version=0, confirmed=True
        )
        assert saved.state == {"margin": 12} and saved.state_version == 1
        with pytest.raises(ConflictError):
            await service.save_state(member, task_id, state={}, version=0, confirmed=False)

        run_id = await _submit(
            db,
            member,
            page_id,
            workflow,
            task_id,
            {"source": str(source.id), "references": [str(again.id)], "brief": "Quote it"},
            key="click-1",
        )
        run = await db.get(WorkflowRun, run_id)
        assert run is not None
        assert run.project_id == project.id and run.app_task_id == task_id
        assert run.execution_principal_user_id == member.user_id
        # The run reads its own copy of each input, under an id the task never handed out.
        ref = run.input["source"]
        assert ref["kind"] == "file" and ref["file_id"] != str(source.id)
        copy = await workflow_file_repo.get_for_run(
            db, uuid.UUID(ref["file_id"]), organization_id=world.org.id, workflow_run_id=run.id
        )
        assert copy is not None and await storage.load(copy.storage_path) == PDF
        assert len(run.input["references"]) == 1

        # A double click and a reconnect start nothing new.
        assert await _submit(db, member, page_id, workflow, task_id, {}, key="click-1") == run_id
        assert (
            await _submit(
                db,
                member,
                page_id,
                workflow,
                task_id,
                {"source": str(source.id), "references": [str(again.id)], "brief": "Quote it"},
            )
            == run_id
        )

        await _finish(db, storage, run_id, "quote.xlsx", "quote.xlsx")
        await deliver_result(db, run=run)
        queued = (
            (
                await db.execute(
                    select(BackgroundJob).where(BackgroundJob.kind == "collect-app-task-run")
                )
            )
            .scalars()
            .all()
        )
        assert [job.payload["run_id"] for job in queued] == [str(run_id)]
        artifact = await ArtifactService(db).get(member, page_id)
        state = await artifact_actions.run_state(db, member, artifact, run_id)
        assert state.delivering is True and state.files == []

        assert await service.collect(world.org.id, run_id) == 2
        # Delivered once: the job retried finds the run already delivered for.
        assert await service.collect(world.org.id, run_id) == 0
        # A worker that died after writing the files but before its commit left the
        # Project files and no record: the retry finds the same bytes and copies nothing.
        for row in (
            await db.execute(select(AppTaskFile).where(AppTaskFile.workflow_run_id == run_id))
        ).scalars():
            await db.delete(row)
        for event in (
            await db.execute(
                select(AppTaskEvent).where(
                    AppTaskEvent.workflow_run_id == run_id, AppTaskEvent.kind == "delivered"
                )
            )
        ).scalars():
            await db.delete(event)
        await db.flush()
        assert await service.collect(world.org.id, run_id) == 2
        with pytest.raises(NotFoundError):
            await files.file_bytes(member, project.id, path="quotes/acme/results/quote (3).xlsx")
        state = await artifact_actions.run_state(db, member, artifact, run_id)
        assert state.delivering is False and state.task_id == task_id
        assert [file.name for file in state.files] == ["quote.xlsx", "quote (2).xlsx"]
        assert (
            await files.file_bytes(member, project.id, path="quotes/acme/results/quote.xlsx")
            == b"result quote.xlsx"
        )

        # Another member finds the same task, its state and the same Project files.
        other = await _viewer(world)
        listed = await service.list_for_project(other, project.id)
        assert [item.id for item in listed.items] == [task_id]
        assert listed.items[0].status == "completed" and listed.items[0].title == "ACME quote"
        task = await service.read(other, task_id)
        assert task.can_continue is True and task.can_delete is False
        assert [d.presented.path for d in task.deliverables if d.presented] == [
            "quotes/acme/results/quote.xlsx",
            "quotes/acme/results/quote (2).xlsx",
        ]
        # The Project keeps them, not the task, and the page may still open them.
        assert all(d.available for d in task.deliverables)
        assert task.runs[0].started_by_user_id == member.user_id
        assert task.runs[0].revision == 1
        kinds = [event.kind for event in task.events]
        assert kinds == [
            "created",
            "file_added",
            "file_added",
            "answers_saved",
            "submitted",
            "delivered",
        ]
        # The history names what was done, never an answer's value.
        assert task.events[3].details == {"keys": ["margin"]}

    async def test_each_submit_key_replays_the_same_run_even_after_it_finishes(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, _ = await _setup(db)
        member = world.olga
        service = AppTaskService(db)
        task_id = await _task(db, member, page_id, None)
        source = await service.add_upload(
            member, task_id, field="source", filename="spec.pdf", data=PDF
        )
        payload = {"source": str(source.id)}

        run_id = await _submit(db, member, page_id, workflow, task_id, payload, key="click-1")
        assert (
            await _submit(db, member, page_id, workflow, task_id, payload, key="click-2") == run_id
        )
        run = await _finish(db, storage, run_id)
        for key in ("click-1", "click-2"):
            assert await _submit(db, member, page_id, workflow, task_id, payload, key=key) == run_id

        task = await service.read(member, task_id)
        assert task.run_count == 1
        assert [event.kind for event in task.events] == ["created", "file_added", "submitted"]

        await db.delete(run)
        await db.flush()
        for key in ("click-1", "click-2"):
            with pytest.raises(ConflictError, match="workflow run for this submission"):
                await _submit(db, member, page_id, workflow, task_id, payload, key=key)

    async def test_replacing_an_input_after_a_run_is_a_new_revision(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        first = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        draft = await service.add_upload(
            world.olga, task_id, field="references", filename="b.pdf", data=PDF
        )
        # Before any run, taking an input out deletes it.
        await service.remove_input(world.olga, task_id, draft.id)
        assert await db.get(AppTaskFile, draft.id) is None

        await _submit(db, world.olga, page_id, workflow, task_id, {"source": str(first.id)})
        await service.remove_input(world.olga, task_id, first.id)
        second = await service.add_upload(
            world.olga, task_id, field="source", filename="a2.pdf", data=PDF
        )

        task = await service.read(world.olga, task_id)
        assert task.revision == 2
        kept = {row.id: row for row in task.inputs}
        assert kept[first.id].revision == 1 and kept[first.id].superseded_in == 2
        assert kept[second.id].revision == 2 and kept[second.id].superseded_in is None
        # A run on the new revision cannot name the replaced input.
        with pytest.raises(BadRequestError):
            await _submit(db, world.olga, page_id, workflow, task_id, {"source": str(first.id)})
        await _submit(db, world.olga, page_id, workflow, task_id, {"source": str(second.id)})
        task = await service.read(world.olga, task_id)
        assert [run.revision for run in task.runs] == [1, 2]
        with pytest.raises(NotFoundError):
            await service.remove_input(world.olga, task_id, first.id)


class TestWhoMayDoWhat:
    async def test_a_personal_task_is_its_creators_alone(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        mine = await _task(db, world.olga, page_id, None)
        theirs = await _task(db, world.boss, page_id, project)
        upload = await service.add_upload(
            world.olga, mine, field="source", filename="notes.txt", data=b"plain notes"
        )
        assert upload.presented is not None and upload.presented.origin.kind == "task"
        assert upload.presented.path == f"{upload.id}/notes.txt"

        for outsider in (world.boss, await _viewer(world)):
            with pytest.raises(NotFoundError):
                await service.read(outsider, mine)
        artifact = await ArtifactService(db).get(world.boss, page_id)
        listed = await service.list_for_app(world.boss, artifact)
        assert [item.id for item in listed.items] == [theirs]
        # Nor does a personal task appear in any Project.
        assert [i.id for i in (await service.list_for_project(world.olga, project.id)).items] == [
            theirs
        ]
        assert (await service.listing(world.olga, mine))[0].filename == "notes.txt"
        assert (
            await service.file_bytes(world.olga, mine, path=f"{upload.id}/notes.txt")
            == b"plain notes"
        )
        for wrong in ("not-an-id/x", f"{uuid.uuid4()}/x"):
            with pytest.raises(NotFoundError):
                await service.file_bytes(world.olga, mine, path=wrong)

        run_id = await _submit(db, world.olga, page_id, workflow, mine, {"source": str(upload.id)})
        run = await db.get(WorkflowRun, run_id)
        assert run is not None and run.project_id is None
        await _finish(db, storage, run_id, "summary.html", "style.css")
        assert await service.collect(world.org.id, run_id) == 2
        task = await service.read(world.olga, mine)
        delivered = task.deliverables[0]
        assert delivered.presented is not None and delivered.presented.origin.kind == "task"
        # A delivered page's relative stylesheet resolves beside it, as in a Project folder;
        # a name nothing delivered, or one only an input holds, does not.
        assert (
            await service.file_bytes(world.olga, mine, path=f"{delivered.id}/style.css")
            == b"result style.css"
        )
        for wrong in (f"{delivered.id}/other.css", f"{delivered.id}/notes.txt"):
            with pytest.raises(NotFoundError):
                await service.file_bytes(world.olga, mine, path=wrong)
        with pytest.raises(NotFoundError):
            await service.file_bytes(world.olga, mine, path=f"{upload.id}/style.css")
        await service.delete_deliverable(world.olga, mine, delivered.id)
        task = await service.read(world.olga, mine)
        assert task.deliverables[0].available is False
        with pytest.raises(NotFoundError):
            await service.delete_deliverable(world.olga, mine, delivered.id)

        await service.delete(world.olga, mine)
        assert await db.get(AppTask, mine) is None

    async def test_reading_a_project_task_is_not_continuing_it(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        project.visibility = "private"
        await db.flush()
        service = AppTaskService(db)
        task_id = await _task(db, world.boss, page_id, project)
        # An org member who cannot see the private Project sees no task in it.
        with pytest.raises(NotFoundError):
            await service.read(world.olga, task_id)
        with pytest.raises(NotFoundError):
            await service.list_for_project(world.olga, project.id)
        with pytest.raises(NotFoundError):
            await service.add_upload(
                world.olga, task_id, field="source", filename="a.pdf", data=PDF
            )
        # Once the Project is the organization's, she reads the task; deleting it stays
        # its creator's or a Project editor's.
        project.visibility = "org"
        await db.flush()
        assert (await service.read(world.olga, task_id)).can_delete is False
        with pytest.raises(AuthorizationError):
            await service.delete(world.olga, task_id)

    async def test_a_page_cannot_hand_a_run_a_file_of_its_own(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        forged = {
            "kind": "file",
            "file_id": str(uuid.uuid4()),
            "content_type": "application/pdf",
            "byte_size": 3,
        }
        # Without a task, a file field takes nothing a caller wrote.
        with pytest.raises(WorkflowRunInputInvalidError) as refused:
            await WorkflowExecutionService(db).start(
                world.olga, workflow.id, run_input={"source": forged}
            )
        assert refused.value.details is not None
        assert refused.value.details["problems"][0]["type"] == "file_not_supplied"
        task_id = await _task(db, world.olga, page_id, project)
        other_task = await _task(db, world.olga, page_id, project)
        other = await AppTaskService(db).add_upload(
            world.olga, other_task, field="source", filename="x.pdf", data=PDF
        )
        for value in (forged, str(other.id), [str(other.id)]):
            with pytest.raises(BadRequestError):
                await _submit(db, world.olga, page_id, workflow, task_id, {"source": value})

    async def test_a_person_starting_a_run_uploads_its_files_with_it(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, _page_id, _project = await _setup(db)
        started = await WorkflowExecutionService(db).start(
            world.olga,
            workflow.id,
            run_input={"brief": "Quote it"},
            uploads=[
                Upload(field="source", filename="quote.pdf", data=PDF),
                Upload(field="references", filename="terms.txt", data=b"Net 30"),
            ],
        )
        run = await db.get(WorkflowRun, started.id)
        assert run is not None and run.input["brief"] == "Quote it"
        source = run.input["source"]
        (reference,) = run.input["references"]
        for ref, data in ((source, PDF), (reference, b"Net 30")):
            kept = await workflow_file_repo.get_for_run(
                db,
                uuid.UUID(ref["file_id"]),
                organization_id=world.org.id,
                workflow_run_id=run.id,
            )
            # One of the run's own files: run retention is what removes it.
            assert kept is not None and kept.workflow_run_id == run.id
            assert await storage.load(kept.storage_path) == data
        with pytest.raises(WorkflowRunInputInvalidError) as refused:
            await WorkflowExecutionService(db).start(
                world.olga,
                workflow.id,
                uploads=[Upload(field="brief", filename="a.txt", data=b"x")],
            )
        assert refused.value.details is not None
        assert refused.value.details["problems"][0]["type"] == "not_a_file_field"


class TestFiles:
    @pytest.mark.parametrize(
        ("name", "data"),
        [
            ("tool.exe", b"MZ\x90\x00"),
            ("fake.pdf", b"not a pdf at all"),
            ("photo.png", PDF),
            ("noext", b"text"),
        ],
    )
    async def test_an_unsupported_or_mislabelled_file_is_refused(
        self, db: AsyncSession, storage: LocalFileStorage, name: str, data: bytes
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        task_id = await _task(db, world.olga, page_id, project)
        with pytest.raises(BadRequestError):
            await AppTaskService(db).add_upload(
                world.olga, task_id, field="source", filename=name, data=data
            )

    async def test_an_existing_project_file_is_taken_as_it_is_now(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        files = ProjectService(db)
        await files.add_file(world.olga, project.id, path="specs/plan.md", data=b"# v1")
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        chosen = await service.add_project_file(
            world.olga, task_id, field="source", project_id=project.id, path="specs/plan.md"
        )
        # The Project file itself is the original; nothing is copied beside it.
        assert chosen.presented is not None and chosen.presented.path == "specs/plan.md"
        await files.add_file(world.olga, project.id, path="specs/plan.md", data=b"# v2")
        row = await db.get(AppTaskFile, chosen.id)
        assert row is not None and row.storage_path is not None
        assert await storage.load(row.storage_path) == b"# v1"

        personal = await _task(db, world.olga, page_id, None)
        taken = await service.add_project_file(
            world.olga, personal, field="source", project_id=project.id, path="specs/plan.md"
        )
        # A personal task keeps its own copy, and points at no Project.
        assert taken.presented is not None and taken.presented.origin.kind == "task"

    async def test_an_over_large_file_is_refused(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        task_id = await _task(db, world.olga, page_id, project)
        with (
            patch("app.services.app_task.settings.MAX_UPLOAD_SIZE_MB", 0),
            pytest.raises(BadRequestError),
        ):
            await AppTaskService(db).add_upload(
                world.olga, task_id, field="source", filename="a.pdf", data=PDF
            )


class TestDelivery:
    @pytest.mark.parametrize("project_task", [False, True])
    async def test_saving_again_skips_a_result_that_was_delivered(
        self, db: AsyncSession, storage: LocalFileStorage, project_task: bool
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project if project_task else None)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="input.txt", data=b"input"
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        await _finish(db, storage, run_id, "first.txt", "second.txt")
        second = (
            await db.execute(
                select(WorkflowFile).where(
                    WorkflowFile.workflow_run_id == run_id, WorkflowFile.filename == "second.txt"
                )
            )
        ).scalar_one()
        await storage.delete(second.storage_path)
        assert await service.collect(world.org.id, run_id) == 1
        partial = await service.read(world.olga, task_id)
        assert partial.runs[0].delivery == "failed"
        assert [file.filename for file in partial.deliverables] == ["first.txt"]

        await storage.save_at(second.storage_path, b"result second.txt")
        saved = await service.redeliver(world.olga, task_id, run_id)
        assert saved.runs[0].delivery == "delivered"
        assert [file.filename for file in saved.deliverables] == ["first.txt", "second.txt"]
        assert saved.deliverables[0].id == partial.deliverables[0].id
        assert saved.events[-1].details["count"] == 2

    async def test_retained_html_resolves_only_assets_from_its_own_run(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, _project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, None)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="input.txt", data=b"input"
        )
        payload = {"source": str(source.id)}
        first_id = await _submit(db, world.olga, page_id, workflow, task_id, payload)
        first = await _finish(db, storage, first_id, "report.html", "style.css")
        assert await service.collect(world.org.id, first_id) == 2
        first_page = (await service.read(world.olga, task_id)).deliverables[0]

        second_id = await _submit(db, world.olga, page_id, workflow, task_id, payload)
        second = await _finish(db, storage, second_id, "report.html", "style.css", "extra.css")
        new_style = (
            await db.execute(
                select(WorkflowFile).where(
                    WorkflowFile.workflow_run_id == second_id, WorkflowFile.filename == "style.css"
                )
            )
        ).scalar_one()
        await storage.save_at(new_style.storage_path, b"different style!")
        assert await service.collect(world.org.id, second_id) == 3
        await db.delete(first)
        await db.delete(second)
        await db.flush()

        assert (
            await service.file_bytes(world.olga, task_id, path=f"{first_page.id}/style.css")
            == b"result style.css"
        )
        with pytest.raises(NotFoundError):
            await service.file_bytes(world.olga, task_id, path=f"{first_page.id}/extra.css")

    async def test_a_principal_who_left_delivers_nothing_and_the_task_says_so(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        await _finish(db, storage, run_id, "out.txt")
        with patch.object(PrincipalService, "for_member", return_value=None):
            assert await service.collect(world.org.id, run_id) == 0
        event = (
            await db.execute(
                select(AppTaskEvent).where(
                    AppTaskEvent.task_id == task_id, AppTaskEvent.kind == "delivery_failed"
                )
            )
        ).scalar_one()
        assert "no longer a member" in event.details["reason"]
        artifact = await ArtifactService(db).get(world.olga, page_id)
        state = await artifact_actions.run_state(db, world.olga, artifact, run_id)
        assert state.delivering is False and state.delivery_error is not None
        task = await service.read(world.olga, task_id)
        assert (task.runs[0].delivery, task.runs[0].delivery_error) == (
            "failed",
            "The person who started this run is no longer a member",
        )

        # Whoever may continue the task saves them again, as themselves, without a new run.
        with pytest.raises(AuthorizationError):
            await service.redeliver(await _viewer(world, "viewer"), task_id, run_id)
        with pytest.raises(NotFoundError):
            await service.redeliver(world.olga, task_id, uuid.uuid4())
        saved = await service.redeliver(world.boss, task_id, run_id)
        assert (saved.runs[0].delivery, saved.runs[0].delivery_error) == ("delivered", None)
        assert [file.filename for file in saved.deliverables] == ["out.txt"]
        assert saved.events[-1].kind == "delivered"
        assert saved.events[-1].actor_user_id == world.boss.user_id
        state = await artifact_actions.run_state(db, world.olga, artifact, run_id)
        assert state.delivery_error is None and [f.name for f in state.files] == ["out.txt"]
        # Saved once: there is nothing left to save again.
        with pytest.raises(ConflictError):
            await service.redeliver(world.boss, task_id, run_id)

    async def test_a_run_whose_files_are_gone_is_not_saved_again(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, _project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, None)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.txt", data=b"plain notes"
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        # Not ready: the run has not ended, so nothing failed to save.
        with pytest.raises(ConflictError):
            await service.redeliver(world.olga, task_id, run_id)
        await _finish(db, storage, run_id, "out.txt")
        with patch.object(PrincipalService, "for_member", return_value=None):
            await service.collect(world.org.id, run_id)
        for row in (
            await db.execute(select(WorkflowFile).where(WorkflowFile.workflow_run_id == run_id))
        ).scalars():
            await db.delete(row)
        await db.flush()
        with pytest.raises(BadRequestError, match="no longer kept"):
            await service.redeliver(world.olga, task_id, run_id)

    async def test_a_delivery_the_queue_gave_up_on_stops_the_page_waiting(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        await _finish(db, storage, run_id, "out.txt")
        artifact = await ArtifactService(db).get(world.olga, page_id)
        assert (await artifact_actions.run_state(db, world.olga, artifact, run_id)).delivering

        # Every attempt of the collect job failed, timed out or was killed.
        assert await service.settle_lost_delivery(world.org.id, run_id) is True
        state = await artifact_actions.run_state(db, world.olga, artifact, run_id)
        assert state.delivering is False
        assert state.delivery_error is not None and "start the run again" in state.delivery_error
        assert (await service.read(world.olga, task_id)).events[-1].kind == "delivery_failed"
        # Settled once; a late attempt delivers nothing over it.
        assert await service.settle_lost_delivery(world.org.id, run_id) is False
        assert await service.collect(world.org.id, run_id) == 0
        # A run no task holds, or none at all, is left alone.
        await service.delete(world.olga, task_id)
        assert await service.settle_lost_delivery(world.org.id, run_id) is False
        assert await service.settle_lost_delivery(world.org.id, uuid.uuid4()) is False

    async def test_a_write_the_principal_may_not_make_is_recorded(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        await _finish(db, storage, run_id, "out.txt")
        with patch.object(
            ProjectService,
            "add_file_beside",
            side_effect=AuthorizationError(message="You can see this project but not change it"),
        ):
            assert await service.collect(world.org.id, run_id) == 0
        task = await service.read(world.olga, task_id)
        assert task.events[-1].kind == "delivery_failed"
        assert task.events[-1].details["reason"] == "You can see this project but not change it"

    async def test_a_run_with_no_files_and_a_failed_run_deliver_nothing(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        empty = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        await _finish(db, storage, empty)
        assert await service.collect(world.org.id, empty) == 0
        artifact = await ArtifactService(db).get(world.olga, page_id)
        assert (
            await artifact_actions.run_state(db, world.olga, artifact, empty)
        ).delivering is False

        failed = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id), "brief": "2"}
        )
        run = await db.get(WorkflowRun, failed)
        assert run is not None
        run.status = WorkflowRunStatus.FAILED.value
        run.error = {"message": "The sheet had no prices\nTraceback ..."}
        await db.flush()
        assert await service.collect(world.org.id, failed) == 0
        task = await service.read(world.olga, task_id)
        assert task.status == "failed"
        assert task.runs[-1].error_message == "The sheet had no prices"
        await service.add_upload(
            world.olga, task_id, field="source", filename="corrected.pdf", data=PDF
        )
        # A retry stays with the original inputs and their revision even after a replacement.
        retried = await WorkflowExecutionService(db).retry(world.olga, failed)
        retry = await db.get(WorkflowRun, retried.id)
        assert retry is not None and retry.app_task_id == task_id
        copy = retry.input["source"]["file_id"]
        assert (
            await workflow_file_repo.get_for_run(
                db, uuid.UUID(copy), organization_id=world.org.id, workflow_run_id=retry.id
            )
            is not None
        )
        task = await service.read(world.olga, task_id)
        assert task.revision == 2 and task.run_count == 3
        assert task.runs[-1].id == retry.id and task.runs[-1].revision == 1
        assert task.events[-1].kind == "submitted" and task.events[-1].details["retry"] is True
        # Nothing to deliver for a run that is gone, or one no task started.
        assert await service.collect(world.org.id, uuid.uuid4()) == 0

    async def test_a_retry_without_a_recorded_submission_preserves_the_task_link(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        original_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        original = await db.get(WorkflowRun, original_id)
        assert original is not None
        original.status = WorkflowRunStatus.FAILED.value
        await db.execute(delete(AppTaskEvent).where(AppTaskEvent.workflow_run_id == original_id))
        before = await service.read(world.olga, task_id)

        result = await WorkflowExecutionService(db).retry(world.olga, original_id)

        retry = await db.get(WorkflowRun, result.id)
        assert retry is not None and retry.app_task_id == task_id
        after = await service.read(world.olga, task_id)
        assert after.run_count == before.run_count
        assert after.events == before.events


@pytest.fixture
def scratch_days(monkeypatch: pytest.MonkeyPatch) -> int:
    """An operator who opted in to removing idle tasks' input copies after 30 days."""
    monkeypatch.setattr(settings, "APP_TASK_SCRATCH_DAYS", 30)
    return 30


class TestCleanup:
    async def test_by_default_an_idle_tasks_copies_stay(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        task = await db.get(AppTask, task_id)
        assert task is not None
        task.last_activity_at = datetime.now(UTC) - timedelta(days=3650)
        await db.flush()

        assert await service.expire_scratch(now=datetime.now(UTC)) == []
        read = await service.read(world.olga, task_id)
        assert read.scratch_expired_at is None and read.inputs[0].available
        await _submit(db, world.olga, page_id, workflow, task_id, {"source": str(source.id)})

    async def test_an_idle_tasks_copies_go_and_its_results_stay(
        self, db: AsyncSession, storage: LocalFileStorage, scratch_days: int
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        row = await db.get(AppTaskFile, source.id)
        assert row is not None and row.storage_path is not None
        kept_path = row.storage_path
        task = await db.get(AppTask, task_id)
        assert task is not None
        task.last_activity_at = datetime.now(UTC) - timedelta(days=31)
        await db.flush()

        paths = await service.expire_scratch(now=datetime.now(UTC))

        assert paths == [kept_path]
        read = await service.read(world.olga, task_id)
        assert read.scratch_expired_at is not None
        assert read.inputs[0].available is False
        # Its original is still the Project's.
        assert read.inputs[0].presented is not None
        assert read.events[-1].kind == "scratch_expired"
        with pytest.raises(BadRequestError, match="removed after the task stayed idle"):
            await _submit(db, world.olga, page_id, workflow, task_id, {"source": str(source.id)})
        assert await service.expire_scratch(now=datetime.now(UTC)) == []

    async def test_deleting_a_project_or_an_app_takes_its_tasks(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        in_project = await _task(db, world.boss, page_id, project)
        personal = await _task(db, world.boss, page_id, None)
        await service.add_upload(world.boss, personal, field="source", filename="a.pdf", data=PDF)
        await ProjectService(db).delete(world.boss, project.id)
        await db.flush()
        assert await db.get(AppTask, in_project) is None
        await ArtifactService(db).delete(world.boss, page_id)
        await db.flush()
        assert await db.get(AppTask, personal) is None
        assert (
            await db.execute(
                select(WorkflowFile).where(WorkflowFile.organization_id == world.org.id)
            )
        ).first() is None


class TestTheEdges:
    async def test_who_is_asking_decides_what_a_task_shows(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        hidden = Project(
            id=uuid.uuid4(),
            organization_id=world.org.id,
            owner_user_id=world.boss.user_id,
            name="Board",
            instructions="",
            backend="state",
            visibility="private",
        )
        db.add(hidden)
        await db.flush()
        await _task(db, world.boss, page_id, hidden)
        shared = await _task(db, world.boss, page_id, project)

        with pytest.raises(NotFoundError):
            await service.read(world.olga, uuid.uuid4())
        # A Project the reader cannot see keeps its tasks out of the App's list.
        artifact = await ArtifactService(db).get(world.olga, page_id)
        assert [i.id for i in (await service.list_for_app(world.olga, artifact)).items] == [shared]
        # A view-scoped key reads like its issuer but cannot change or delete a task.
        key = replace(
            world.boss, api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.PROJECTS_VIEW.value})
        )
        key_task = await service.read(key, shared)
        assert key_task.id == shared and not key_task.can_delete
        with pytest.raises(AuthorizationError, match="acting as themselves"):
            await service.save_state(key, shared, state={}, version=0, confirmed=False)
        with pytest.raises(AuthorizationError, match="acting as themselves"):
            await service.delete(key, shared)
        assert (await service.list_for_app(replace(key, user_id=None), artifact)).total == 0

    async def test_an_apps_tasks_are_found_by_title_a_page_at_a_time(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        artifact = await ArtifactService(db).get(world.olga, page_id)
        for title in ("Q3 contract", "Q4 contract", "100% done", "Invoices"):
            await service.create(
                world.olga,
                artifact,
                AppTaskCreate(
                    title=title,
                    destination=AppTaskDestination(
                        kind="project", project_id=project.id, folder="contracts"
                    ),
                ),
            )

        async def titles(q: str) -> tuple[list[str], int]:
            listed = await service.list_for_app(world.olga, artifact, q=q)
            return sorted(item.title for item in listed.items), listed.total

        assert await titles("CONTRACT") == (["Q3 contract", "Q4 contract"], 2)
        # A wildcard is a character like any other.
        assert await titles("%") == (["100% done"], 1)
        first = await service.list_for_app(world.olga, artifact, limit=2)
        rest = await service.list_for_app(world.olga, artifact, skip=2, limit=2)
        assert (len(first.items), first.total) == (2, 4)
        assert len({item.id for item in first.items + rest.items}) == 4

    async def test_a_projects_task_list_narrows_to_what_was_asked(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        idle = await _task(db, world.olga, page_id, project)
        now = datetime.now(UTC)

        async def ids(
            statuses: list[str] | None = None,
            workflow_id: uuid.UUID | None = None,
            since: datetime | None = None,
            until: datetime | None = None,
        ) -> list[uuid.UUID]:
            listed = await service.list_for_project(
                world.olga,
                project.id,
                statuses=statuses or (),
                workflow_id=workflow_id,
                since=since,
                until=until,
            )
            return [item.id for item in listed.items]

        assert await ids(statuses=["queued", "running"], workflow_id=workflow.id) == [task_id]
        assert set(await ids(since=now - timedelta(hours=1), until=now + timedelta(hours=1))) == {
            task_id,
            idle,
        }
        assert await ids(statuses=["draft"]) == [idle]
        assert await ids(statuses=["completed"]) == []
        assert await ids(workflow_id=uuid.uuid4()) == []
        assert await ids(since=now + timedelta(hours=1)) == []

        # The run moves on while the task's stored status still says it is not: the filter
        # reads the task as it is now, as its row in the list does.
        run = await db.get(WorkflowRun, run_id)
        assert run is not None
        run.status = WorkflowRunStatus.WAITING_FOR_USER.value
        await db.flush()
        stored = await db.get(AppTask, task_id)
        assert stored is not None
        was = stored.status
        assert was in {"queued", "running"}
        assert await ids(statuses=["waiting_for_answers"]) == [task_id]
        assert await ids(statuses=[was]) == []
        run.status = WorkflowRunStatus.WAITING_RETRY.value
        await db.flush()
        assert await ids(statuses=["running"]) == [task_id]

    async def test_answers_are_bounded_and_saved_quietly_when_unconfirmed(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)

        with pytest.raises(BadRequestError, match="KiB"):
            await service.save_state(
                world.olga, task_id, state={"notes": "x" * 70_000}, version=0, confirmed=True
            )
        saved = await service.save_state(
            world.olga, task_id, state={"draft": True}, version=0, confirmed=False
        )
        assert saved.state_version == 1
        assert [event.kind for event in saved.events] == ["created"]

    async def test_an_input_that_fails_halfway_leaves_no_stored_copy(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, _workflow, page_id, _project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, None)
        stored: list[str] = []
        save_at = storage.save_at

        async def recording(path: str, data: bytes) -> None:
            stored.append(path)
            await save_at(path, data)

        with (
            patch.object(storage, "save_at", side_effect=recording),
            patch("app.repositories.app_task.add_event", side_effect=RuntimeError("database gone")),
            pytest.raises(RuntimeError),
        ):
            await service.add_upload(
                world.olga, task_id, field="source", filename="a.pdf", data=PDF
            )
        assert len(stored) == 1 and not await storage.exists(stored[0])
        with pytest.raises(NotFoundError):
            await service.remove_input(world.olga, task_id, uuid.uuid4())

    async def test_a_task_is_run_only_by_the_app_it_belongs_to(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        other = await artifacts.publish_with(
            db,
            organization_id=world.org.id,
            agent_id=world.agent.id,
            owner_user_id=world.olga.user_id,
            run_id=None,
            name="other",
            title="Other",
            media_type=ArtifactMediaType.HTML,
            data=b"<p>other</p>",
            run_person=world.olga.user_id,
            actions=None,
            workflow_ids=frozenset(),
        )
        task_id = await _task(db, world.olga, other.artifact_id, project)
        with pytest.raises(NotFoundError):
            await _submit(db, world.olga, page_id, workflow, task_id, {"brief": "x"})
        # Nor for a workflow the page does not offer: it has no fields to fill from the task.
        own = await _task(db, world.olga, page_id, project)
        with pytest.raises(NotFoundError, match="not available on this page"):
            await ArtifactService(db).start_action(
                world.olga,
                page_id,
                await _served_id(db, world.olga, page_id),
                uuid.uuid4(),
                ArtifactActionRunCreate(input={}, task_id=own),
            )

    async def test_delivery_skips_what_the_run_did_not_make_and_survives_lost_bytes(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, _project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, None)
        source = await service.add_upload(
            world.olga, task_id, field="source", filename="a.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(source.id)}
        )
        run = await _finish(db, storage, run_id, "quote.txt")
        assert run.output is not None
        forged = {
            "kind": "file",
            "file_id": str(uuid.uuid4()),
            "content_type": "text/plain",
            "byte_size": 3,
        }
        run.output = {
            **run.output,
            "structured": {"files": [*run.output["structured"]["files"], forged]},
        }
        await db.flush()

        assert await service.collect(world.org.id, run_id) == 1
        task = await service.read(world.olga, task_id)
        kept = task.deliverables[0]
        row = await db.get(AppTaskFile, kept.id)
        assert row is not None and row.storage_path is not None
        await storage.delete(row.storage_path)
        with pytest.raises(NotFoundError):
            await service.file_bytes(world.olga, task_id, path=f"{kept.id}/{kept.filename}")
        await service.delete_deliverable(world.olga, task_id, kept.id)
        with pytest.raises(NotFoundError):
            await service.file_bytes(world.olga, task_id, path=f"{kept.id}/{kept.filename}")

    async def test_an_idle_task_with_nothing_kept_is_only_marked(
        self, db: AsyncSession, storage: LocalFileStorage, scratch_days: int
    ) -> None:
        world, _workflow, page_id, project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, project)
        task = await db.get(AppTask, task_id)
        assert task is not None
        task.last_activity_at = datetime.now(UTC) - timedelta(days=31)
        await db.flush()

        assert await service.expire_scratch(now=datetime.now(UTC)) == []
        read = await service.read(world.olga, task_id)
        assert read.scratch_expired_at is not None
        assert [event.kind for event in read.events] == ["created"]
        # A Project with no tasks deletes as before.
        empty = await _project(world)
        await ProjectService(db).delete(world.boss, empty.id)


class TestATasksRunsAreReadAsTheTask:
    """A task's run carries its inputs, so seeing the workflow is not enough to read it."""

    @pytest.mark.security
    async def test_read_only_project_access_does_not_allow_retrying_a_tasks_run(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        project.visibility = "private"
        assert world.olga.user_id is not None
        await resource_grant_repo.upsert(
            db,
            organization_id=world.org.id,
            subject_user_id=world.olga.user_id,
            resource_type="project",
            resource_id=project.id,
            level=GrantLevel.READ,
        )
        task_id = await _task(db, world.boss, page_id, project)
        upload = await AppTaskService(db).add_upload(
            world.boss, task_id, field="source", filename="quote.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.boss, page_id, workflow, task_id, {"source": str(upload.id)}
        )
        run = await db.get(WorkflowRun, run_id)
        assert run is not None
        run.status = WorkflowRunStatus.FAILED.value
        await db.flush()
        runs = WorkflowExecutionService(db)
        assert (await runs.get(world.olga, run_id)).id == run_id

        with pytest.raises(AuthorizationError, match="You can see this project but not work in it"):
            await runs.retry(world.olga, run_id)

        assert (await AppTaskService(db).read(world.boss, task_id)).run_count == 1

    async def test_a_private_projects_run_is_not_its_workflows_audiences(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        project.visibility = "private"
        await db.flush()
        task_id = await _task(db, world.boss, page_id, project)
        upload = await AppTaskService(db).add_upload(
            world.boss, task_id, field="source", filename="contract.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.boss, page_id, workflow, task_id, {"source": str(upload.id)}
        )
        runs = WorkflowExecutionService(db)
        staged = (await runs.run_files(world.boss, run_id)).items
        assert [row.filename for row in staged] == ["contract.pdf"]

        # Olga may view the workflow, not the Project the task is in.
        with pytest.raises(WorkflowRunNotFoundError):
            await runs.get(world.olga, run_id)
        with pytest.raises(WorkflowRunNotFoundError):
            await runs.run_files(world.olga, run_id)
        with pytest.raises(WorkflowRunNotFoundError):
            await runs.run_file(world.olga, run_id, staged[0].id)
        with pytest.raises(WorkflowRunNotFoundError):
            await runs.retry(world.olga, run_id)
        for listing in (
            await runs.list(world.olga),
            await runs.list(world.olga, workflow_id=workflow.id),
        ):
            assert run_id not in {item.id for item in listing.items}
        assert run_id in {item.id for item in (await runs.list(world.boss)).items}
        # A builder outside the private Project reads it through `runs:view`.
        builder = await _viewer(world, "builder")
        assert (await runs.get(builder, run_id)).id == run_id
        assert run_id in {item.id for item in (await runs.list(builder)).items}

        project.visibility = "org"
        await db.flush()
        assert (await runs.get(world.olga, run_id)).id == run_id
        assert run_id in {item.id for item in (await runs.list(world.olga)).items}

    async def test_a_tasks_quick_log_lines_are_read_as_its_run(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, project = await _setup(db)
        project.visibility = "private"
        await db.flush()
        task_id = await _task(db, world.boss, page_id, project)
        upload = await AppTaskService(db).add_upload(
            world.boss, task_id, field="source", filename="contract.pdf", data=PDF
        )
        run_id = await _submit(
            db, world.boss, page_id, workflow, task_id, {"source": str(upload.id)}
        )
        await workflow_log_repo.create(
            db,
            organization_id=world.org.id,
            workflow_id=workflow.id,
            run_id=run_id,
            node_instance_id=uuid.uuid4(),
            step_label="Read",
            outcome="ok",
            status="ok",
            message="Contract of Jan Kowalski",
            is_test=False,
            is_pinned=False,
        )
        runs = WorkflowExecutionService(db)

        async def lines(ctx: Principal) -> tuple[set[str], set[str]]:
            listed = await runs.workflow_logs(ctx, workflow.id, filters=LogFilters())
            recent = await runs.recent_logs(ctx)
            return {row.message for row in listed.items}, {row.message for row in recent.items}

        # Olga views the workflow, not the private Project; a builder holds `runs:view`.
        assert await lines(world.olga) == (set(), set())
        line = {"Contract of Jan Kowalski"}
        assert await lines(await _viewer(world, "builder")) == (line, line)
        assert await lines(world.boss) == (line, line)

    async def test_a_personal_tasks_runs_stay_its_principals_after_the_task_goes(
        self, db: AsyncSession, storage: LocalFileStorage
    ) -> None:
        world, workflow, page_id, _project = await _setup(db)
        service = AppTaskService(db)
        task_id = await _task(db, world.olga, page_id, None)
        upload = await service.add_upload(
            world.olga, task_id, field="source", filename="notes.txt", data=b"plain notes"
        )
        run_id = await _submit(
            db, world.olga, page_id, workflow, task_id, {"source": str(upload.id)}
        )
        run = await db.get(WorkflowRun, run_id)
        assert run is not None
        run.status = WorkflowRunStatus.FAILED.value
        run.ended_at = datetime.now(UTC)
        await db.flush()
        runs = WorkflowExecutionService(db)
        retried = await runs.retry(world.olga, run_id)

        await service.delete(world.olga, task_id)
        await db.refresh(run)
        assert run.app_task_id is None and run.for_app_task
        # A colleague who sees the workflow does not read them; an owner, holding
        # `runs:view`, does, as it reads every agent's run.
        colleague = await _viewer(world)
        for each in (run_id, retried.id):
            assert (await runs.get(world.olga, each)).id == each
            assert (await runs.get(world.boss, each)).id == each
            with pytest.raises(WorkflowRunNotFoundError):
                await runs.get(colleague, each)
        assert not {item.id for item in (await runs.list(colleague)).items} & {run_id, retried.id}
        assert {run_id, retried.id} <= {item.id for item in (await runs.list(world.boss)).items}
