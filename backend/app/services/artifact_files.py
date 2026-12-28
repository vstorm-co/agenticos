"""Validate and store immutable, App-scoped attachments distinct from draft source."""

import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from uuid import UUID, uuid4

import anyio
import anyio.to_process
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.artifact import Artifact
from app.db.models.artifact_workspace import ArtifactFile
from app.db.session import get_db_context
from app.repositories import artifact_workspace as repo
from app.schemas.artifact_workspace import APP_FILE_SOURCE, AppFileRead
from app.services import rate_limit

MAX_APP_BYTES = 500 * 1024 * 1024
MAX_ORGANIZATION_BYTES = 5 * 1024 * 1024 * 1024
MAX_ORGANIZATION_FILES = 10_000

_IMAGES = {".png": "PNG", ".jpeg": "JPEG", ".jpg": "JPEG", ".webp": "WEBP", ".gif": "GIF"}
_MEDIA = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
}


def file_limit() -> int:
    return min(settings.MAX_UPLOAD_SIZE_MB, 100) * 1024 * 1024


def _media_matches(ext: str, data: bytes) -> bool:
    if ext in {".mp4", ".m4a"}:
        return data[4:8] == b"ftyp" and len(data) >= 16 and b"moov" in data and b"mdat" in data
    if ext == ".webm":
        return data.startswith(b"\x1aE\xdf\xa3") and b"webm" in data[:128]
    if ext == ".wav":
        return data.startswith(b"RIFF") and data[8:12] == b"WAVE"
    if ext == ".mp3":
        return data.startswith((b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"))
    return data.startswith(b"OggS") and (b"OpusHead" in data[:128] or b"vorbis" in data[:128])


def media_type(ext: str, data: bytes) -> str | None:
    """Only recognize a supported recording when its container matches its extension."""
    if ext not in _MEDIA:
        return None
    if not _media_matches(ext, data):
        raise ValueError("Invalid media container")
    return _MEDIA[ext]


def inspect_file(ext: str, data: bytes) -> tuple[str, bytes | None]:
    """Run native decoders outside the API process. No active document enters the editor."""
    if ext in _IMAGES:
        with Image.open(BytesIO(data), formats=[_IMAGES[ext]]) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("Image too large")
            image.verify()
        with Image.open(BytesIO(data), formats=[_IMAGES[ext]]) as image:
            image.load()
        return "image/" + _IMAGES[ext].lower(), None
    if media := media_type(ext, data):
        return media, None
    if ext == ".pdf" and data.startswith(b"%PDF-"):
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or not pdf.page_count:
                raise ValueError("Unreadable PDF")
            page = pdf[0]
            scale = min(2.0, 1200 / max(page.rect.width, page.rect.height, 1))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            return "application/pdf", pix.tobytes("png")
    raise ValueError("Unsupported file")


async def prepare(name: str, data: bytes) -> tuple[str, bytes | None]:
    if not name or len(name) > 255 or any(c in "/\\" or not c.isprintable() for c in name):
        raise BadRequestError(message="Invalid file name", details={})
    if not data or len(data) > file_limit():
        raise BadRequestError(
            message="Empty file or upload limit exceeded", details={"limit": file_limit()}
        )
    ext = PurePosixPath(name).suffix.lower()
    try:
        with anyio.fail_after(20):
            return await anyio.to_process.run_sync(inspect_file, ext, data, cancellable=True)
    except (
        ValueError,
        RuntimeError,
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        anyio.BrokenWorkerProcess,
    ) as exc:
        raise BadRequestError(message="Unsupported or damaged App file", details={}) from exc


def _check_quota(usage: repo.FileUsage, size: int, count: int) -> None:
    if usage.app_bytes + size > MAX_APP_BYTES:
        raise BadRequestError(
            message="App file storage limit exceeded", details={"reason": "app_file_quota"}
        )
    if (
        usage.organization_bytes + size > MAX_ORGANIZATION_BYTES
        or usage.organization_files + count > MAX_ORGANIZATION_FILES
    ):
        raise BadRequestError(
            message="Organization App file storage limit exceeded",
            details={"reason": "organization_file_quota"},
        )


_REFERENCE = re.compile(APP_FILE_SOURCE)


async def copy_references(
    db: AsyncSession, source_id: UUID, destination: Artifact, content: str
) -> str:
    """Clone each referenced file once, in the same transaction as the first revision."""
    ids = {UUID(match[0].removeprefix("app-file:")) for match in _REFERENCE.finditer(content)}
    if not ids:
        return content

    usage = await repo.locked_file_usage(db, destination)
    # Bound SQL parameters before looking up a user-supplied set of IDs.
    _check_quota(usage, 0, len(ids))
    count, size = await repo.referenced_file_usage(db, destination.organization_id, source_id, ids)
    if count != len(ids):
        raise NotFoundError(message="App file not found", details={})
    _check_quota(usage, size, count)
    replacements = {old: uuid4() for old in ids}
    if await repo.copy_files(db, source_id, destination, replacements) != count:
        raise NotFoundError(message="App file no longer available", details={})

    def remap(match: re.Match[str]) -> str:
        old = UUID(match[0].removeprefix("app-file:"))
        return f"app-file:{replacements[old]}"

    return _REFERENCE.sub(remap, content)


async def store(
    db: AsyncSession, app: Artifact, name: str, data: bytes, mime: str, cover: bytes | None
) -> AppFileRead:
    """Admit the bytes and preview together while holding the tenant's file lock."""
    usage = await repo.locked_file_usage(db, app)
    size = len(data) + len(cover or b"")
    _check_quota(usage, size, 1)
    file = ArtifactFile(
        id=uuid4(),
        organization_id=app.organization_id,
        artifact_id=app.id,
        name=name,
        mime=mime,
        data=data,
        cover=cover,
    )
    await repo.add_file(db, file)
    return AppFileRead(src=f"app-file:{file.id}", name=name, mime=mime, size=len(data))


CHUNK_BYTES = 512 * 1024


@dataclass(frozen=True, slots=True)
class Download:
    """An authorized immutable attachment. No session survives into the response body."""

    key: repo.FileKey
    name: str
    size: int
    public: bool

    async def open_range(
        self, start: int, end: int, *, scope: AsyncExitStack
    ) -> AsyncIterator[bytes]:
        """Reserve the span for the request, even if the body iterator never starts."""
        transfer = await scope.enter_async_context(
            rate_limit.artifact_transfer(
                self.key.organization_id, end - start + 1, public=self.public
            )
        )
        return self._chunks(start, end, transfer)

    async def _chunks(
        self, start: int, end: int, transfer: rate_limit.ArtifactTransfer
    ) -> AsyncIterator[bytes]:
        for offset in range(start, end + 1, CHUNK_BYTES):
            length = min(CHUNK_BYTES, end - offset + 1)
            # Do not keep a transaction or pooled connection while waiting on a reader.
            async with get_db_context() as db:
                chunk = await repo.file_chunk(db, self.key, offset, length)
            if chunk is None or len(chunk) != length:
                raise NotFoundError(message="App file no longer available", details={})
            yield chunk
            # StreamingResponse resumes the iterator after ASGI send succeeds.
            transfer.sent += len(chunk)


async def read(
    db: AsyncSession, app: Artifact, file_id: UUID, *, cover: bool, public: bool
) -> Download:
    key = repo.FileKey(app.organization_id, app.id, file_id, cover)
    info = await repo.file_metadata(db, key)
    if info is None:
        raise NotFoundError(message="App file not found", details={})
    name, size = info
    return Download(key, "preview.png" if cover else name, size, public)
