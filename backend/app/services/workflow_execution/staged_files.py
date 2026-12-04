"""Files a run starts with: an App task's inputs, files uploaded as it starts, and the
files a retry or a call hands on (#3712).

A run reads only a file it made or one it was started with (`workflow_file_repo.get_for_run`).
An App task's inputs are the task's own copies, kept apart from every run so that run
retention never takes them: each run gets its own copy, as one of its files, made in
the transaction that admits it. A file uploaded with the Start a run dialog or the API
becomes one of the run's files the same way, and nothing else keeps it, so it lives as
long as the run's files do. A declared `file` or `files` field takes only such a
staged or uploaded file - a reference a caller wrote into the input names nothing the
run may read, and is refused before the run exists.

A retry and a called workflow instead import what the run before them could read, as
the references a graph's own files are recorded with.
"""

import mimetypes
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.db.models.workflow_run import ResourceRefKind, WorkflowRun
from app.repositories import workflow_file as workflow_file_repo
from app.repositories import workflow_run as workflow_run_repo
from app.services.file_storage import delete_files_best_effort, get_file_storage
from app.services.workflow_execution.exceptions import (
    WorkflowFileQuotaError,
    WorkflowRunInputInvalidError,
)
from app.workflows.contracts.fields import FILE_FIELD_TYPES, MAX_FIELD_FILES
from app.workflows.contracts.io import FileRef, file_refs
from app.workflows.files import normalized_filename, sniff
from app.workflows.graph.model import WorkflowGraph
from app.workflows.triggers import DECLARES_FIELDS

NOT_SUPPLIED = "file_not_supplied"
NOT_A_FILE_FIELD = "not_a_file_field"
TOO_MANY_FILES = "too_many_files"

ALLOWED_SUFFIXES = frozenset(
    {
        "pdf",
        "doc",
        "docx",
        "odt",
        "rtf",
        "xls",
        "xlsx",
        "ods",
        "csv",
        "tsv",
        "ppt",
        "pptx",
        "odp",
        "txt",
        "md",
        "json",
        "xml",
        "html",
        "yaml",
        "yml",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "zip",
    }
)
"""What a file field takes: documents, spreadsheets, text and images."""

_TYPE_OF = {
    "md": "text/markdown",
    "yaml": "application/yaml",
    "yml": "application/yaml",
    "tsv": "text/tab-separated-values",
}


def input_name(filename: str | None) -> str:
    """A file's name as an input keeps it: its last segment, printable, never empty."""
    name = normalized_filename(filename) or "file"
    return "".join(c for c in name if c.isprintable()).strip() or "file"


def checked_input(name: str, data: bytes) -> str:
    """The media type of a file given for a file field, or why it is refused.

    The file may be up to `MAX_UPLOAD_SIZE_MB`, its name's suffix must be one a file
    field takes, and the bytes must not contradict it: a `.pdf` that is not a PDF, or
    an image that is not one, is refused.

    Raises:
        BadRequestError: An over-large, unsupported or mislabelled file.
    """
    if len(data) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise BadRequestError(
            message=f"A file input may be up to {settings.MAX_UPLOAD_SIZE_MB} MB",
            details={"filename": name, "size": len(data)},
        )
    suffix = name.rpartition(".")[2].lower() if "." in name else ""
    if suffix not in ALLOWED_SUFFIXES:
        raise BadRequestError(
            message="A file input takes documents, spreadsheets, text and images "
            f"({', '.join(sorted(ALLOWED_SUFFIXES))})",
            details={"filename": name},
        )
    sniffed = sniff(data)
    expected = _TYPE_OF.get(suffix) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if (suffix == "pdf") != (sniffed == "application/pdf") or (
        expected.startswith("image/") != sniffed.startswith("image/")
    ):
        raise BadRequestError(
            message="This file's contents do not match its name", details={"filename": name}
        )
    return expected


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


@dataclass(frozen=True)
class Upload:
    """A file a person sends for one of a run's file fields as they start it."""

    field: str
    filename: str | None
    data: bytes


@dataclass(frozen=True)
class UploadedFile:
    """An upload, checked and named, that becomes one of the run's files as it is admitted."""

    file_id: UUID
    data: bytes
    content_type: str
    filename: str

    @property
    def byte_size(self) -> int:
        return len(self.data)

    def ref(self) -> dict[str, Any]:
        return FileRef(
            file_id=self.file_id, content_type=self.content_type, byte_size=self.byte_size
        ).model_dump(mode="json")


def _file_field_types(graph: WorkflowGraph) -> dict[str, str]:
    entry = graph.node_by_id[graph.entry_node_id]
    if entry.definition_id not in DECLARES_FIELDS:
        return {}
    return {
        str(field.get("name")): str(field.get("type"))
        for field in entry.config.get("fields", [])
        if isinstance(field, dict) and field.get("type") in FILE_FIELD_TYPES
    }


def file_fields(graph: WorkflowGraph) -> list[str]:
    """The names of the `file` and `files` fields the graph's entry declares."""
    return list(_file_field_types(graph))


def place_uploads(
    graph: WorkflowGraph, payload: dict[str, Any], uploads: Sequence[Upload]
) -> tuple[dict[str, Any], list[UploadedFile]]:
    """`payload` with each upload's reference in the file field it was sent for.

    A `file` field takes one upload, a `files` field up to `MAX_FIELD_FILES`, in the
    order they were sent. An uploaded field replaces whatever the input held for it.

    Raises:
        WorkflowRunInputInvalidError: An upload names a field that is not a file field
            of the selected trigger, or a field is sent more files than it takes.
        BadRequestError: An upload is over-large, unsupported or mislabelled.
    """
    types = _file_field_types(graph)
    by_field: dict[str, list[UploadedFile]] = {}
    for upload in uploads:
        if upload.field not in types:
            raise WorkflowRunInputInvalidError(
                problems=[
                    {
                        "field": upload.field,
                        "message": "This field takes no file",
                        "type": NOT_A_FILE_FIELD,
                    }
                ]
            )
        name = input_name(upload.filename)
        by_field.setdefault(upload.field, []).append(
            UploadedFile(
                file_id=uuid4(),
                data=upload.data,
                content_type=checked_input(name, upload.data),
                filename=name,
            )
        )
    placed = dict(payload)
    for name, files in by_field.items():
        most = 1 if types[name] == "file" else MAX_FIELD_FILES
        if len(files) > most:
            raise WorkflowRunInputInvalidError(
                problems=[
                    {
                        "field": name,
                        "message": f"This field takes at most {most} file(s)",
                        "type": TOO_MANY_FILES,
                    }
                ]
            )
        refs = [item.ref() for item in files]
        placed[name] = refs[0] if types[name] == "file" else refs
    return placed, [item for files in by_field.values() for item in files]


def check_supplied(
    graph: WorkflowGraph, payload: dict[str, Any], staged: Sequence[StagedFile | UploadedFile]
) -> None:
    """Refuse a file field holding a reference that is not one of `staged`.

    Raises:
        WorkflowRunInputInvalidError: A file field names a file nobody staged for this run.
    """
    ids = {item.file_id for item in staged}
    problems = [
        {
            "field": name,
            "message": "Upload a file for this field, or give it through an App task",
            "type": NOT_SUPPLIED,
        }
        for name in file_fields(graph)
        if any(ref.file_id not in ids for ref in file_refs(payload.get(name)))
    ]
    if problems:
        raise WorkflowRunInputInvalidError(problems=problems)


async def materialize(
    db: AsyncSession, run: WorkflowRun, staged: Sequence[StagedFile | UploadedFile]
) -> None:
    """Copy each staged input and upload into `run`'s own files, in the transaction that
    admits it.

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
            data = (
                item.data
                if isinstance(item, UploadedFile)
                else await storage.load(item.source_path)
            )
            await storage.save_at(path, data)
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
