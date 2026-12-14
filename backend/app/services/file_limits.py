"""Optional deployment limits on the combined size of user files."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.db.models.chat_file import ChatFile
from app.db.models.knowledge_base import KnowledgeBase
from app.repositories import chat_file_repo, deployment_settings_repo, rag_document_repo
from app.repositories.rag_document import CollectionScope

MIB = 1024 * 1024


def check_capacity(resource: str, limit_mb: int, used: int, added: int) -> None:
    """Let people shrink or replace files even after the administrator lowers a quota."""
    if added > 0 and used + added > limit_mb * MIB:
        raise BadRequestError(
            message=f"The file limit for this {resource} is {limit_mb} MiB",
            details={"limit_mb": limit_mb, "used_bytes": used, "additional_bytes": added},
        )


async def check_single_upload(db: AsyncSession, size: int) -> None:
    """Apply the deployment override in addition to the transport's own ceiling."""
    if size <= MIB:  # Every allowed override admits the first MiB.
        return
    limit = await deployment_settings_repo.file_limit_mb(db, "single")
    if limit is not None and size > limit * MIB:
        raise BadRequestError(
            message=f"A single file may be up to {limit} MiB",
            details={"limit_mb": limit, "size_bytes": size},
        )


async def check_chat_files(
    db: AsyncSession,
    files: Sequence[ChatFile],
    *,
    message_id: UUID | None = None,
    conversation_id: UUID | None = None,
) -> None:
    """Serialize links on the parent chat. Preflight a run without holding a lock across the model call."""
    limit = await deployment_settings_repo.file_limit_mb(db, "chat")
    if limit is None:
        return
    used = await chat_file_repo.attachment_bytes(
        db, message_id=message_id, conversation_id=conversation_id
    )
    sizes = {file.id: file.size for file in files if file.message_id is None}
    check_capacity("chat", limit, used, sum(sizes.values()))


async def check_knowledge_upload(db: AsyncSession, collection: KnowledgeBase, size: int) -> None:
    """Count the same originals the uploader sees, including stored, unindexed uploads."""
    await check_single_upload(db, size)
    limit = await deployment_settings_repo.file_limit_mb(db, "knowledge_base")
    if limit is None:
        return
    used = await rag_document_repo.uploaded_bytes(db, CollectionScope.of(collection))
    check_capacity("knowledge base", limit, used, size)
