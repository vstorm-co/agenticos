"""What an App task hands a run, without a database (#3712).

`tests/integration/test_app_tasks.py` runs the whole path on real rows. These pin
the refusals that path rarely reaches: the run's and the organization's file ceilings,
a copy that fails halfway, a reference the run before could not read, an entry that
declares no fields, a card origin naming the wrong place, and the two worker jobs; and
how files uploaded as a run starts are put in its fields and become its files.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.db.models.workflow_run import WorkflowRun
from app.schemas.presented_file import PresentedFileOrigin
from app.services.file_storage import LocalFileStorage
from app.services.workflow_execution import staged_files
from app.services.workflow_execution.exceptions import (
    WorkflowFileQuotaError,
    WorkflowRunInputInvalidError,
)
from app.worker.handlers import settle_ended
from app.worker.jobs import COLLECT_APP_TASK_RUN, CollectAppTaskRun
from app.worker.tasks import app_task_tasks
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph

pytestmark = pytest.mark.anyio


def _run() -> WorkflowRun:
    return WorkflowRun(id=uuid.uuid4(), organization_id=uuid.uuid4(), input={})


def _staged(size: int = 4, path: str = "app-tasks/one") -> staged_files.StagedFile:
    return staged_files.StagedFile(
        file_id=uuid.uuid4(),
        source_path=path,
        content_type="application/pdf",
        byte_size=size,
        filename="a.pdf",
    )


def test_an_entry_that_declares_no_fields_has_no_file_fields():
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        config={"message": "hi"},
        layout=NodePosition(x=0, y=0),
    )
    graph = WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))
    assert staged_files.file_fields(graph) == []
    staged_files.check_supplied(graph, {"source": "anything"}, [])


@pytest.mark.parametrize(
    ("origin", "valid"),
    [
        ({"kind": "task", "task_id": uuid.uuid4()}, True),
        ({"kind": "task"}, False),
        ({"kind": "project", "project_id": uuid.uuid4(), "task_id": uuid.uuid4()}, False),
    ],
)
def test_a_card_origin_names_exactly_its_own_place(origin: dict[str, object], valid: bool):
    if valid:
        assert PresentedFileOrigin.model_validate(origin).kind == "task"
    else:
        with pytest.raises(ValidationError, match="names exactly its own location"):
            PresentedFileOrigin.model_validate(origin)


async def test_nothing_staged_copies_nothing():
    db = MagicMock()
    await staged_files.materialize(db, _run(), [])
    db.assert_not_called()


async def test_the_run_and_organization_ceilings_hold_for_staged_copies():
    with pytest.raises(WorkflowFileQuotaError) as run_error:
        await staged_files.materialize(
            MagicMock(), _run(), [_staged(settings.WORKFLOW_RUN_MAX_FILE_BYTES + 1)]
        )
    assert run_error.value.details["scope"] == "run"

    full = AsyncMock(return_value=settings.WORKFLOW_ORG_MAX_FILE_BYTES)
    with (
        patch.object(staged_files.workflow_file_repo, "sum_bytes", full),
        pytest.raises(WorkflowFileQuotaError) as org_error,
    ):
        await staged_files.materialize(MagicMock(), _run(), [_staged()])
    assert org_error.value.details["scope"] == "organization"


async def test_a_copy_that_fails_halfway_leaves_nothing_stored(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    await storage.save_at("app-tasks/one", b"%PDF")
    run = _run()
    first, second = _staged(path="app-tasks/one"), _staged(path="app-tasks/two")
    with (
        patch.object(staged_files, "get_file_storage", return_value=storage),
        patch("app.services.file_storage.get_file_storage", return_value=storage),
        patch.object(staged_files.workflow_file_repo, "sum_bytes", AsyncMock(return_value=0)),
        patch.object(staged_files.workflow_file_repo, "create", AsyncMock()),
        pytest.raises(FileNotFoundError),
    ):
        await staged_files.materialize(MagicMock(), run, [first, second])
    copied = f"workflow-files/{run.organization_id}/{run.id}/{first.file_id}"
    assert not await storage.exists(copied)
    assert await storage.exists("app-tasks/one")


async def test_a_reference_the_run_before_could_not_read_is_not_handed_on():
    readable, unreadable = _staged(), _staged()
    target = _run()
    target.input = {"source": readable.ref(), "references": [unreadable.ref(), readable.ref()]}
    lookup = AsyncMock(side_effect=lambda _db, file_id, **_: file_id == readable.file_id or None)
    create = AsyncMock()
    with (
        patch.object(staged_files.workflow_file_repo, "get_for_run", lookup),
        patch.object(staged_files.workflow_run_repo, "create_resource_ref", create),
    ):
        await staged_files.import_input_files(
            MagicMock(),
            organization_id=target.organization_id,
            source_run_id=uuid.uuid4(),
            target=target,
        )
    assert lookup.await_count == 2
    assert [call.kwargs["ref"]["file_id"] for call in create.await_args_list] == [
        str(readable.file_id)
    ]


@asynccontextmanager
async def _worker_db() -> AsyncIterator[MagicMock]:
    yield MagicMock()


async def test_the_worker_jobs_collect_a_run_and_clear_idle_copies_after_commit():
    service = MagicMock(
        collect=AsyncMock(return_value=2),
        expire_scratch=AsyncMock(return_value=["app-tasks/a", "app-tasks/b"]),
    )
    payload = CollectAppTaskRun(organization_id=uuid.uuid4(), run_id=uuid.uuid4())
    with (
        patch.object(app_task_tasks, "get_worker_db_context", _worker_db),
        patch.object(app_task_tasks, "AppTaskService", return_value=service),
        patch.object(app_task_tasks, "spawn_after_commit") as spawn,
        patch.object(app_task_tasks, "delete_files_best_effort", MagicMock()) as delete,
    ):
        assert await app_task_tasks.collect_run(payload) == 2
        assert await app_task_tasks.expire_scratch() == 2
    service.collect.assert_awaited_once_with(
        payload.organization_id, payload.run_id, pause_after_reservation=True
    )
    service.collect.side_effect = [None, 1]
    with (
        patch.object(app_task_tasks, "get_worker_db_context", _worker_db),
        patch.object(app_task_tasks, "AppTaskService", return_value=service),
    ):
        assert await app_task_tasks.collect_run(payload) == 1
    delete.assert_called_once_with(["app-tasks/a", "app-tasks/b"])
    assert spawn.call_args.kwargs == {"name": "app-task-scratch"}


async def test_a_delivery_the_queue_gave_up_on_is_settled_on_its_task():
    service = MagicMock(settle_lost_delivery=AsyncMock(return_value=True))
    payload = CollectAppTaskRun(organization_id=uuid.uuid4(), run_id=uuid.uuid4())
    with (
        patch.object(app_task_tasks, "get_worker_db_context", _worker_db),
        patch.object(app_task_tasks, "AppTaskService", return_value=service),
    ):
        # Through the queue's own settlement of a dead job, whatever ended it.
        await settle_ended(
            COLLECT_APP_TASK_RUN.kind,
            COLLECT_APP_TASK_RUN.dump(payload),
            "TimeoutError: /srv/media/app-tasks/secret",
        )
    service.settle_lost_delivery.assert_awaited_once_with(payload.organization_id, payload.run_id)


def _declaring(*fields: tuple[str, str]) -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="core.input",
        definition_version=1,
        config={"fields": [{"name": name, "type": kind} for name, kind in fields]},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


_PDF = b"%PDF-1.7 a contract"


def test_uploads_are_put_in_their_fields_in_the_order_sent():
    graph = _declaring(("contract", "file"), ("annexes", "files"), ("note", "text"))
    placed, uploaded = staged_files.place_uploads(
        graph,
        {"note": "urgent", "contract": {"kind": "file", "file_id": str(uuid.uuid4())}},
        [
            staged_files.Upload(field="annexes", filename="b.txt", data=b"second"),
            staged_files.Upload(field="contract", filename="dir/c\x07.pdf", data=_PDF),
            staged_files.Upload(field="annexes", filename="a.csv", data=b"x,y"),
        ],
    )
    by_name = {item.filename: item for item in uploaded}
    assert set(by_name) == {"b.txt", "c.pdf", "a.csv"}
    assert placed["note"] == "urgent"
    # An uploaded field replaces what the input held for it.
    assert placed["contract"] == by_name["c.pdf"].ref()
    assert placed["annexes"] == [by_name["b.txt"].ref(), by_name["a.csv"].ref()]
    assert by_name["c.pdf"].content_type == "application/pdf"
    assert by_name["a.csv"].byte_size == 3
    staged_files.check_supplied(graph, placed, uploaded)


@pytest.mark.parametrize(
    ("uploads", "kind"),
    [
        ([("note", "a.txt")], staged_files.NOT_A_FILE_FIELD),
        ([("missing", "a.txt")], staged_files.NOT_A_FILE_FIELD),
        ([("contract", "a.txt"), ("contract", "b.txt")], staged_files.TOO_MANY_FILES),
        ([("annexes", f"{n}.txt") for n in range(21)], staged_files.TOO_MANY_FILES),
    ],
)
def test_a_file_for_a_field_that_takes_none_or_one_too_many_is_refused(
    uploads: list[tuple[str, str]], kind: str
):
    graph = _declaring(("contract", "file"), ("annexes", "files"), ("note", "text"))
    with pytest.raises(WorkflowRunInputInvalidError) as refused:
        staged_files.place_uploads(
            graph,
            {},
            [staged_files.Upload(field=field, filename=name, data=b"x") for field, name in uploads],
        )
    assert refused.value.details["problems"][0]["type"] == kind


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("a.exe", b"MZ", "A file input takes"),
        ("a.pdf", b"not a pdf", "do not match"),
        ("a.png", _PDF, "do not match"),
    ],
)
def test_an_unsupported_or_mislabelled_file_is_refused(name: str, data: bytes, message: str):
    with pytest.raises(BadRequestError) as refused:
        staged_files.checked_input(name, data)
    assert message in refused.value.message


def test_an_over_large_file_is_refused(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 0)
    with pytest.raises(BadRequestError) as refused:
        staged_files.checked_input("a.txt", b"x")
    assert refused.value.details == {"filename": "a.txt", "size": 1}


def test_a_nameless_upload_is_named_file():
    assert staged_files.input_name(None) == "file"
    assert staged_files.input_name("\x07") == "file"


async def test_an_upload_becomes_one_of_the_runs_files(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    run = _run()
    _, (upload,) = staged_files.place_uploads(
        _declaring(("contract", "file")),
        {},
        [staged_files.Upload(field="contract", filename="c.pdf", data=_PDF)],
    )
    create = AsyncMock()
    with (
        patch.object(staged_files, "get_file_storage", return_value=storage),
        patch.object(staged_files.workflow_file_repo, "sum_bytes", AsyncMock(return_value=0)),
        patch.object(staged_files.workflow_file_repo, "create", create),
    ):
        await staged_files.materialize(MagicMock(), run, [upload])
    path = f"workflow-files/{run.organization_id}/{run.id}/{upload.file_id}"
    assert await storage.load(path) == _PDF
    assert create.await_args.kwargs["workflow_run_id"] == run.id
    assert create.await_args.kwargs["byte_size"] == len(_PDF)
