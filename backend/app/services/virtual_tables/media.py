"""Pasted images use table access and the table storage quota.

A document picture an answer shows as `![caption](picture:<id>)` becomes one of
these when it is written into a Markdown column: copied under the writer's own
access to the knowledge base, so the table's readers see it under the table's
grants rather than the knowledge base's.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.virtual_table import VirtualTable, VirtualTableMedia
from app.repositories import virtual_table_repo
from app.schemas.virtual_table import CellValue, ColumnDef
from app.services.file_storage import sniff_image_header
from app.services.rag_document import RAGDocumentService
from app.services.virtual_tables._base import Operations
from app.services.virtual_tables.exceptions import InvalidRecordError
from app.services.virtual_tables.quotas import enforce_storage, lock_storage

MAX_IMAGE_BYTES = 100 * 1024 * 1024
IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})

# `![caption](picture:<id>)`: the id a picture's `<image_description>` tag names.
PICTURE_REFERENCE = re.compile(
    r"!\[(?P<alt>[^\]\n]*)\]\(picture:(?P<id>[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})\)"
)


def _shown_from(text: str, urls: Mapping[str, str]) -> str:
    """`text` with each picture reference pointing at the table's copy."""
    return PICTURE_REFERENCE.sub(
        lambda found: f"![{found['alt']}]({urls[str(UUID(found['id']))]})", text
    )


def media_url(*, organization_id: UUID, table_id: UUID, media_id: UUID) -> str:
    """Where the console reads a table image; an image element cannot send headers."""
    return f"/api/tables/{table_id}/media/{media_id}?organization_id={organization_id}"


MAX_PICTURE_LOADS = 20
"""Knowledge base pictures one request may read to copy into a table.

A batch can name the same picture in every cell of every record; each is read
once per request, and only this many distinct ones at all, so one write cannot
turn a few kilobytes of references into gigabytes of reads.
"""


@dataclass
class PictureCopies:
    """What one request has copied into tables already: a picture's copy by table."""

    media: dict[tuple[UUID, UUID], UUID] = field(default_factory=dict)
    loads: int = 0


def names_picture(values: Mapping[str, CellValue]) -> bool:
    """Whether writing `values` may copy a document picture into the table."""
    return any(isinstance(text, str) and PICTURE_REFERENCE.search(text) for text in values.values())


async def place_pictures(
    db: AsyncSession,
    ctx: AuthContext,
    table: VirtualTable,
    columns: Sequence[ColumnDef],
    values: Mapping[str, CellValue],
    copies: PictureCopies,
) -> dict[str, CellValue]:
    """`values` with each document picture a Markdown cell shows copied into the table.

    The caller holds the organization's storage lock and enforces the storage
    quota after the write, as for a pasted image. A picture already copied into
    this table, by its bytes, is shown from that copy rather than copied again,
    so writing the same answer twice changes nothing. `copies` carries what this
    request copied already, so a batch reads each picture once; a copy rolled
    back with a refused record is read and made again.

    Raises:
        InvalidRecordError: A picture is not within the writer's reach, is not an
            image a table holds, or the request names more than
            `MAX_PICTURE_LOADS` pictures to copy.
    """
    placed = dict(values)
    urls: dict[str, str] = {}
    for column in columns:
        key = str(column.id)
        text = values.get(key)
        if column.type != "rich_text" or not isinstance(text, str):
            continue
        for reference in PICTURE_REFERENCE.finditer(text):
            picture_id = UUID(reference["id"])
            if str(picture_id) in urls:
                continue
            media_id = await _copy(db, ctx, table, picture_id, copies, cell=key, label=column.label)
            urls[str(picture_id)] = media_url(
                organization_id=ctx.organization_id, table_id=table.id, media_id=media_id
            )
        if urls:
            placed[key] = _shown_from(text, urls)
    return placed


async def _copy(
    db: AsyncSession,
    ctx: AuthContext,
    table: VirtualTable,
    picture_id: UUID,
    copies: PictureCopies,
    *,
    cell: str,
    label: str,
) -> UUID:
    """The table's copy of a picture: this request's own, one with its bytes, or a new one."""
    known = copies.media.get((table.id, picture_id))
    if known is not None and await virtual_table_repo.media_exists(
        db, organization_id=ctx.organization_id, table_id=table.id, media_id=known
    ):
        return known

    def refused(message: str) -> InvalidRecordError:
        return InvalidRecordError([(f"values.{cell}", message)], names={f"values.{cell}": label})

    if copies.loads >= MAX_PICTURE_LOADS:
        raise refused(f"At most {MAX_PICTURE_LOADS} pictures can be copied in one write")
    copies.loads += 1
    try:
        data, mime = await RAGDocumentService(db).readable_picture(ctx, picture_id)
    except NotFoundError:
        raise refused(f"No picture {picture_id} is in a knowledge base you can read") from None
    if mime not in IMAGE_TYPES or len(data) > MAX_IMAGE_BYTES:
        raise refused(f"Picture {picture_id} is not an image a table can hold")
    media = await virtual_table_repo.find_media(
        db, organization_id=ctx.organization_id, table_id=table.id, data=data
    ) or await virtual_table_repo.create_media(
        db, organization_id=ctx.organization_id, table_id=table.id, mime_type=mime, data=data
    )
    copies.media[(table.id, picture_id)] = media.id
    return media.id


class MediaOperations(Operations):
    """Atomic bounded uploads retained with the table and its history."""

    async def upload_image(
        self, ctx: AuthContext, table_id: UUID, data: bytes
    ) -> VirtualTableMedia:
        """Authorize the editor, validate bytes and admit their stored size."""
        await lock_storage(self.db, ctx)
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, share=True)
        self._ensure_live(table)
        mime = sniff_image_header(data)
        if not data or len(data) > MAX_IMAGE_BYTES or mime not in IMAGE_TYPES:
            raise BadRequestError(
                message="Paste a PNG, JPEG, GIF or WebP image up to 100 MiB",
                details={"max_bytes": MAX_IMAGE_BYTES},
            )
        async with self.db.begin_nested():
            media = await virtual_table_repo.create_media(
                self.db,
                organization_id=ctx.organization_id,
                table_id=table.id,
                mime_type=mime,
                data=data,
            )
            await enforce_storage(self.db, ctx, table)
        return media

    async def read_image(
        self, ctx: AuthContext, table_id: UUID, media_id: UUID
    ) -> VirtualTableMedia:
        """Recheck table access on every read, including archived tables."""
        await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        media = await virtual_table_repo.get_media(
            self.db, organization_id=ctx.organization_id, table_id=table_id, media_id=media_id
        )
        if media is None:
            raise NotFoundError(message="Table image not found", details={"media_id": media_id})
        return media

    async def discard_image(self, ctx: AuthContext, table_id: UUID, media_id: UUID) -> None:
        """Release an unused upload without deleting images kept in record history."""
        await lock_storage(self.db, ctx)
        await self._load_table(ctx, table_id, Perm.TABLES_EDIT, share=True)
        await virtual_table_repo.delete_unused_media(
            self.db, organization_id=ctx.organization_id, table_id=table_id, media_id=media_id
        )
