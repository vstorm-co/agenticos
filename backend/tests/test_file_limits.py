"""Deployment file quotas. File sizes are metadata, including the 3 GiB boundary."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from pydantic_ai.workspaces import Workspace
from pydantic_ai.workspaces.protocol import FileEntry
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import BadRequestError
from app.db.models.chat_file import ChatFile
from app.db.models.knowledge_base import KnowledgeBase
from app.schemas.deployment_settings import DeploymentSettingsUpdate
from app.services.agent_runner import AgentRunnerService
from app.services.authz.types import Credential, Execution, Principal
from app.services.deployment_settings import DeploymentSettingsService
from app.services.file_limits import MIB, check_chat_files, check_knowledge_upload
from app.services.file_upload import FileUploadService
from app.services.project import _check_project_upload

pytestmark = pytest.mark.anyio


def test_standard_upload_defaults() -> None:
    for field in (
        "MAX_UPLOAD_SIZE_MB",
        "CHAT_MAX_UPLOAD_SIZE_MB",
        "ML_MAX_UPLOAD_SIZE_MB",
    ):
        assert Settings.model_fields[field].default == 100
    assert Settings.model_fields["EMBED_MAX_UPLOAD_SIZE_MB"].default == 5
    assert Settings.model_fields["EMBED_MAX_PENDING_UPLOAD_MB"].default == 100
    for field in ("TABLES_MAX_IMPORT_BYTES", "DATASET_IMPORT_MAX_BYTES"):
        assert Settings.model_fields[field].default == 100 * MIB


def test_chat_inherits_and_zero_explicitly_removes_an_aggregate_quota() -> None:
    patch = DeploymentSettingsUpdate(max_project_files_mb=3072, max_chat_files_mb=None)
    assert patch.model_dump(exclude_unset=True) == {
        "max_project_files_mb": 3072,
        "max_chat_files_mb": None,
    }
    assert DeploymentSettingsUpdate(max_knowledge_base_files_mb=0).max_knowledge_base_files_mb == 0
    with pytest.raises(ValidationError):
        DeploymentSettingsUpdate(max_knowledge_base_files_mb=-1)


async def test_default_admin_values_match_the_file_and_storage_limits() -> None:
    db = MagicMock(spec=AsyncSession)
    db.execute.return_value = MagicMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    read = await DeploymentSettingsService(db).read()
    assert read.upload_ceiling_mb > 0
    assert read.chat_upload_ceiling_mb > 0
    assert read.stored_workspace_bytes > 0
    assert read.max_single_file_mb == 100
    assert read.max_project_files_mb == read.max_knowledge_base_files_mb == 3072
    assert read.max_chat_files_mb is None


def _entry(path: str, size: int | None, *, directory: bool = False) -> FileEntry:
    return FileEntry(path=path, name=path.rsplit("/", 1)[-1], is_dir=directory, size=size)


async def test_large_container_upload_still_obeys_remaining_project_capacity() -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.return_value = 256
    ws = MagicMock(spec=Workspace)
    ws.working_dir.return_value = "/work"
    ws.list_dir.return_value = [_entry("/work/existing.pdf", 128 * MIB)]

    await _check_project_upload(db, ws, "new.pdf", 128 * MIB, container_upload=True)
    with pytest.raises(BadRequestError, match="project is 256 MiB"):
        await _check_project_upload(db, ws, "new.pdf", 128 * MIB + 1, container_upload=True)


async def test_project_uses_metadata_counts_only_the_delta_and_allows_shrinking() -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.return_value = 3072
    ws = MagicMock(spec=Workspace)
    ws.working_dir.return_value = "/work"
    ws.realpath.return_value = "/work/docs"
    root = [
        _entry("/work/docs", None, directory=True),
        _entry("/work/.agenticos", None, directory=True),
    ]
    docs = [_entry(f"/work/docs/{i}.pdf", 100 * MIB) for i in range(30)] + [
        _entry("/work/docs/end.pdf", None)
    ]
    ws.stat.return_value = _entry("/work/docs/end.pdf", 72 * MIB)
    ws.list_dir.side_effect = [root, docs] * 4
    await _check_project_upload(db, ws, "docs/end.pdf", 72 * MIB)
    with pytest.raises(BadRequestError, match="3072 MiB") as error:
        await _check_project_upload(db, ws, "next.txt", 1)
    assert error.value.details is not None
    assert error.value.details["used_bytes"] == 3 * 1024**3
    with pytest.raises(BadRequestError, match="3072 MiB"):
        await _check_project_upload(db, ws, "docs/end.pdf", 72 * MIB + 1)
    db.scalar.return_value = 1
    await _check_project_upload(db, ws, "docs/end.pdf", 42)
    ws.read_bytes.assert_not_awaited()


@pytest.mark.parametrize(
    "entry",
    [
        _entry("/other/file", 1),
        _entry("/work/linked", None, directory=True),
        _entry("/work/unknown", None),
    ],
)
async def test_unmeasurable_projects_do_not_appear_to_have_free_space(entry: FileEntry) -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.return_value = 1
    ws = MagicMock(spec=Workspace)
    ws.working_dir.return_value = "/work"
    ws.list_dir.return_value = [entry]
    ws.realpath.return_value = "/elsewhere"
    ws.stat.return_value = entry
    with pytest.raises(BadRequestError, match="Cannot measure"):
        await _check_project_upload(db, ws, "new", 1)


async def test_a_chat_over_its_quota_is_refused_before_a_run_starts() -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.side_effect = [1, MIB]
    caller = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    item = ChatFile(id=uuid4(), user_id=caller.user_id, size=1, message_id=None)
    with pytest.raises(BadRequestError, match="chat"):
        await AgentRunnerService(db).execute(
            caller, uuid4(), "Read this", conversation_id=uuid4(), attachments=[item]
        )
    db.add.assert_not_called()


async def test_unlimited_chat_skips_link_accounting() -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.return_value = None
    await check_chat_files(db, [ChatFile(id=uuid4(), size=MIB)], message_id=uuid4())
    db.scalar.assert_awaited_once()
    db.execute.assert_not_awaited()


async def test_chat_link_serializes_and_counts_new_attachments_once() -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.side_effect = [1, MIB - 8, 1, MIB - 7, 1, None]
    db.execute.return_value = MagicMock()
    chat = uuid4()
    db.execute.return_value.scalar_one.return_value = chat
    item = ChatFile(id=uuid4(), size=8, message_id=None)
    await check_chat_files(db, [item, item], conversation_id=chat)
    db.execute.assert_not_awaited()
    with pytest.raises(BadRequestError, match="chat"):
        await check_chat_files(db, [item], message_id=uuid4())
    db.execute.assert_awaited_once()
    await check_chat_files(db, [item], message_id=uuid4())


async def test_knowledge_upload_counts_stored_originals_and_skips_accounting_when_unlimited() -> (
    None
):
    db = MagicMock(spec=AsyncSession)
    db.scalar.side_effect = [None, 2, MIB, None, 2, MIB]
    base = KnowledgeBase(id=uuid4(), organization_id=uuid4(), scope="org", collection_name="guides")
    await check_knowledge_upload(db, base, MIB)
    db.execute.assert_not_awaited()
    await check_knowledge_upload(db, base, MIB)
    with pytest.raises(BadRequestError, match="knowledge base"):
        await check_knowledge_upload(db, base, MIB + 1)
    assert db.execute.await_count == 2


async def test_single_file_ceiling_applies_before_storage_and_clears_independently() -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.return_value = 1
    workspace = MagicMock(spec=Workspace)
    knowledge = KnowledgeBase(
        id=uuid4(), organization_id=uuid4(), scope="org", collection_name="guides"
    )
    with pytest.raises(BadRequestError, match="single file"):
        await _check_project_upload(db, workspace, "notes.txt", MIB + 1)
    workspace.list_dir.assert_not_awaited()
    with pytest.raises(BadRequestError, match="single file"):
        await check_knowledge_upload(db, knowledge, MIB + 1)
    with pytest.raises(BadRequestError, match="single file"):
        await FileUploadService(db).upload(
            user_id=uuid4(),
            file_data=b"x" * (MIB + 1),
            filename="notes.txt",
            content_type="text/plain",
        )
    db.scalar.return_value = None
    await _check_project_upload(db, workspace, "notes.txt", MIB + 1)
    assert DeploymentSettingsUpdate(max_single_file_mb=None).model_dump(exclude_unset=True) == {
        "max_single_file_mb": None
    }
    for value in (0, 101):
        with pytest.raises(ValidationError):
            DeploymentSettingsUpdate(max_single_file_mb=value)
