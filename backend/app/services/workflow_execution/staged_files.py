"""Files a run starts with: an App task's inputs, and the files a retry or a call hands on (#3712).

A run reads only a file it made or one it was started with (`workflow_file_repo.get_for_run`).
An App task's inputs are the task's own copies, kept apart from every run so that run
retention never takes them: each run gets its own copy, as one of its files, made in
the transaction that admits it. A declared `file` or `files` field takes only such a
staged file - a reference a caller wrote into the input names nothing the run may read,
and is refused before the run exists.

A retry and a called workflow instead import what the run before them could read, as
the references a graph's own files are recorded with.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models.workflow_run import ResourceRefKind, WorkflowRun
from app.repositories import workflow_file as workflow_file_repo
from app.repositories import workflow_run as workflow_run_repo
from app.services.file_storage import delete_files_best_effort, get_file_storage
from app.services.workflow_execution.exceptions import (
    WorkflowFileQuotaError,
    WorkflowRunInputInvalidError,
)
from app.workflows.contracts.fields import FILE_FIELD_TYPES
from app.workflows.contracts.io import FileRef, file_refs
from app.workflows.graph.model import WorkflowGraph
from app.workflows.triggers import DECLARES_FIELDS

NOT_SUPPLIED = "file_not_supplied"


@dataclass(frozen=True)
class StagedFile:
    """One input an App task hands a run: the id its reference names, and where its bytes are."""

    file_id: UUID
    source_path: str
    content_type: str
    byte_size: int
    filename: str

    def ref(self) -> dict[str, Any]:
        return FileRef(
            file_id=self.file_id, content_type=self.content_type, byte_size=self.byte_size
        ).model_dump(mode="json")


def file_fields(graph: WorkflowGraph) -> list[str]:
    """The names of the `file` and `files` fields the graph's entry declares."""
    entry = graph.node_by_id[graph.entry_node_id]
    if entry.definition_id not in DECLARES_FIELDS:
        return []
    return [
        str(field.get("name"))
        for field in entry.config.get("fields", [])
        if isinstance(field, dict) and field.get("type") in FILE_FIELD_TYPES
    ]


def check_supplied(
    graph: WorkflowGraph, payload: dict[str, Any], staged: Sequence[StagedFile]
) -> None:
    """Refuse a file field holding a reference that is not one of `staged`.

    Raises:
        WorkflowRunInputInvalidError: A file field names a file nobody staged for this run.
    """
    ids = {item.file_id for item in staged}
    problems = [
        {
            "field": name,
            "message": "A file is given through an App task",
            "type": NOT_SUPPLIED,
        }
        for name in file_fields(graph)
        if any(ref.file_id not in ids for ref in file_refs(payload.get(name)))
    ]
    if problems:
        raise WorkflowRunInputInvalidError(problems=problems)


async def materialize(db: AsyncSession, run: WorkflowRun, staged: Sequence[StagedFile]) -> None:
    """Copy each staged input into `run`'s own files, in the transaction that admits it.

    The caller holds the organization's file-bytes lock (`_admit` takes it), so the
    ceilings are checked against a sum nobody else is changing.

    Raises:
        WorkflowFileQuotaError: The copies would pass the run's or the organization's
            stored-bytes ceiling. Nothing is left stored.
    """
    if not staged:
        return
    requested = sum(item.byte_size for item in staged)
    if requested > settings.WORKFLOW_RUN_MAX_FILE_BYTES:
        raise WorkflowFileQuotaError(
            scope="run", limit=settings.WORKFLOW_RUN_MAX_FILE_BYTES, stored=0, requested=requested
        )
    stored = await workflow_file_repo.sum_bytes(db, organization_id=run.organization_id)
    if stored + requested > settings.WORKFLOW_ORG_MAX_FILE_BYTES:
        raise WorkflowFileQuotaError(
            scope="organization",
            limit=settings.WORKFLOW_ORG_MAX_FILE_BYTES,
            stored=stored,
            requested=requested,
        )
    storage = get_file_storage()
    written: list[str] = []
    try:
        for item in staged:
            path = f"workflow-files/{run.organization_id}/{run.id}/{item.file_id}"
            await storage.save_at(path, await storage.load(item.source_path))
            written.append(path)
            await workflow_file_repo.create(
                db,
                file_id=item.file_id,
                organization_id=run.organization_id,
                workflow_run_id=run.id,
                producing_node_run_id=None,
                storage_path=path,
                content_type=item.content_type,
                byte_size=item.byte_size,
                filename=item.filename,
            )
    except BaseException:
        await delete_files_best_effort(written)
        raise


async def import_input_files(
    db: AsyncSession, *, organization_id: UUID, source_run_id: UUID, target: WorkflowRun
) -> None:
    """Let `target` read the files in its input that `source_run_id` could read.

    A retry starts from its original's input, and a called workflow from what its
    caller handed it; a reference `source_run_id` could not read is left as it is,
    and reads as missing in `target` too.
    """
    for ref in {ref.file_id: ref for ref in file_refs(target.input)}.values():
        readable = await workflow_file_repo.get_for_run(
            db, ref.file_id, organization_id=organization_id, workflow_run_id=source_run_id
        )
        if readable is None:
            continue
        await workflow_run_repo.create_resource_ref(
            db,
            organization_id=organization_id,
            workflow_run_id=target.id,
            kind=ResourceRefKind.FILE.value,
            ref=ref.model_dump(mode="json"),
        )
