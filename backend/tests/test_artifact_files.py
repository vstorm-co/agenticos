"""App file uploads, markup, sharing scope and byte-range delivery."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pymupdf
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from docx import Document
from fastapi import Request, Response
from fastapi.responses import StreamingResponse
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.api import deps
from app.api.routes.v1 import artifact_workspace as routes
from app.api.routes.v1._artifact_bytes import app_file_response
from app.api.routes.v1.artifacts import get_app_file
from app.clients.redis import RedisClient
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError, RateLimitError
from app.core.permissions import OrgRoleName
from app.core.security import create_artifact_view_token
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.artifact_workspace import ArtifactFile
from app.main import app
from app.schemas.artifact_workspace import AppFileBlock
from app.services import artifact, rate_limit
from app.services import artifact_files as files
from app.services.artifact_documents import export_docx
from app.services.artifact_workspace import ArtifactWorkspace
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio


@pytest.fixture
async def streams() -> AsyncIterator[AsyncExitStack]:
    async with AsyncExitStack() as stack:
        yield stack


def test_file_table() -> None:
    revision = ScriptDirectory("alembic").get_revision("0499_artifact_files")
    assert revision is not None
    output = StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(ctx):
        revision.module.upgrade()
        revision.module.downgrade()
    sql = output.getvalue()
    assert "CREATE TABLE artifact_files" in sql and "DROP TABLE artifact_files" in sql
    assert all(c.name in sql for c in ArtifactFile.__table__.columns)


@pytest.mark.parametrize(
    ("ext", "data", "mime"),
    [
        (".wav", b"RIFF1234WAVE", "audio/wav"),
        (".m4a", b"abcdftypmdatmoov", "audio/mp4"),
        (".mp4", b"abcdftypmdatmoov", "video/mp4"),
        (".webm", b"\x1aE\xdf\xa3webm", "video/webm"),
        (".mp3", b"ID3", "audio/mpeg"),
        (".opus", b"OggSOpusHead", "audio/ogg"),
        (".ogg", b"OggSvorbis", "audio/ogg"),
    ],
)
def test_container_signatures(ext: str, data: bytes, mime: str) -> None:
    assert files.inspect_file(ext, data) == (mime, None)
    with pytest.raises(ValueError, match="Invalid media container"):
        files.inspect_file(ext, b"not a media file")


@pytest.mark.parametrize("ext", [".html", ".pdf"])
def test_a_recording_signature_does_not_override_the_declared_extension(ext: str) -> None:
    with pytest.raises(ValueError, match="Unsupported file"):
        files.inspect_file(ext, b"abcdftypmdatmoov")


def _png() -> bytes:
    stream = BytesIO()
    Image.new("RGB", (4, 3)).save(stream, format="PNG")
    return stream.getvalue()


def test_decoders_generate_preview_in_worker() -> None:
    assert files.inspect_file(".png", _png()) == ("image/png", None)
    with pymupdf.open() as pdf:
        pdf.new_page(width=800, height=700)
        mime, cover = files.inspect_file(".pdf", pdf.tobytes())
    assert mime == "application/pdf" and cover
    with Image.open(BytesIO(cover)) as img:
        assert img.width == 1200


async def test_validation() -> None:
    for name, data in [
        ("", b"a"),
        ("../name.png", b"a"),
        ("bad.pdf", b""),
        ("fake.jpg", _png()),
        ("bad.svg", b"<svg>"),
        ("broken.pdf", b"%PDF-x"),
    ]:
        with pytest.raises(BadRequestError):
            await files.prepare(name, data)
    with patch.object(files, "file_limit", return_value=1), pytest.raises(BadRequestError):
        await files.prepare("large.jpg", b"ab")
    with patch.object(Image, "open") as opening, pytest.raises(ValueError, match="Image too large"):
        opening.return_value.__enter__.return_value.width = 40_000_001
        opening.return_value.__enter__.return_value.height = 1
        files.inspect_file(".png", b"file")
    with (
        patch.object(pymupdf, "open") as reading,
        pytest.raises(ValueError, match="Unreadable PDF"),
    ):
        reading.return_value.__enter__.return_value.needs_pass = True
        files.inspect_file(".pdf", b"%PDF-file")


async def test_pdf_cover_and_authority() -> None:
    with pymupdf.open() as pdf:
        pdf.new_page(width=100, height=100)
        data = pdf.tobytes()
    mime, cover = await files.prepare("test.PDF", data)
    assert mime == "application/pdf" and cover and cover.startswith(b"\x89PNG")
    db = MagicMock(spec=AsyncSession)
    page = Artifact(id=uuid4(), organization_id=uuid4())
    size = len(data) + len(cover)
    app_max = files.MAX_APP_BYTES
    org_max = files.MAX_ORGANIZATION_BYTES
    count_max = files.MAX_ORGANIZATION_FILES
    db.execute.return_value = MagicMock()
    db.execute.return_value.one.side_effect = [
        (app_max - size + 1, app_max, 10),
        (0, org_max - size + 1, 100),
        (0, 100_000, count_max),
        (app_max - size, org_max - size, count_max - 1),
    ]
    for reason in ("app_file_quota", "organization_file_quota", "organization_file_quota"):
        with pytest.raises(BadRequestError, match="storage limit") as exc:
            await files.store(db, page, "a.pdf", data, mime, cover)
        assert exc.value.details == {"reason": reason}
        db.add.assert_not_called()
    meta = await files.store(db, page, "a.pdf", data, mime, cover)
    db.add.assert_called_once()
    db.flush.assert_awaited_once()
    row = db.add.call_args.args[0]
    assert repr(row) == f"<ArtifactFile({page.id}, {row.id})>"
    assert meta.src == f"app-file:{row.id}" and meta.size == len(data)
    db.execute.return_value.one_or_none.side_effect = [
        ("a.pdf", len(cover)),
        ("a.pdf", len(data)),
        None,
        None,
    ]
    preview = await files.read(db, page, row.id, cover=True, public=False)
    assert (preview.name, preview.size) == ("preview.png", len(cover))
    assert preview.key == (page.organization_id, page.id, row.id, True)
    original = await files.read(db, page, row.id, cover=False, public=False)
    assert (original.name, original.size) == ("a.pdf", len(data))
    assert original.key == (page.organization_id, page.id, row.id, False)
    db.get.assert_not_awaited()
    for missing_cover in (True, False):
        with pytest.raises(NotFoundError):
            await files.read(db, page, row.id, cover=missing_cover, public=False)


@pytest.mark.security
async def test_copy_references_accounts_for_covers_and_rolls_back_missing_files() -> None:
    db = MagicMock(spec=AsyncSession)
    page = Artifact(id=uuid4(), organization_id=uuid4())
    source_id, file_id, other_id = uuid4(), uuid4(), uuid4()
    content = f'<figure data-app-file="app-file:{file_id}"></figure> app-file:{file_id} app-file:{other_id}'
    assert await files.copy_references(db, source_id, page, "plain text") == "plain text"
    db.execute.assert_not_awaited()
    db.execute.return_value = MagicMock()
    db.scalars.return_value = MagicMock()
    db.scalars.return_value.all.return_value = [uuid4(), uuid4()]
    with patch.object(
        files.repo, "locked_file_usage", return_value=files.repo.FileUsage(0, 0, 0)
    ) as usage:
        db.execute.return_value.one.return_value = (2, 34)
        copied = await files.copy_references(db, source_id, page, content)
        found = files._REFERENCE.findall(copied)
        assert len(found) == 3 and found[0] == found[1] and found[1] != found[2]
        assert not any(token in content for token in found)
        query = db.execute.await_args.args[0]
        assert "octet_length(artifact_files.cover)" in str(query)
        assert "artifact_files.organization_id =" in str(query)
        assert "artifact_files.artifact_id =" in str(query)
        assert "INSERT INTO artifact_files" in str(db.scalars.await_args.args[0])
        usage.return_value = files.repo.FileUsage(0, 0, files.MAX_ORGANIZATION_FILES - 1)
        with pytest.raises(BadRequestError, match="Organization App file storage"):
            await files.copy_references(db, source_id, page, content)
        db.execute.assert_awaited_once()
        usage.return_value = files.repo.FileUsage(0, files.MAX_ORGANIZATION_BYTES - 33, 0)
        with pytest.raises(BadRequestError, match="Organization App file storage"):
            await files.copy_references(db, source_id, page, content)
        usage.return_value = files.repo.FileUsage(0, 0, 0)
        db.execute.return_value.one.return_value = (1, 20)
        with pytest.raises(NotFoundError):
            await files.copy_references(db, source_id, page, content)
        db.scalars.assert_awaited_once()
        db.execute.return_value.one.return_value = (2, 34)
        db.scalars.return_value.all.return_value = [uuid4()]
        with pytest.raises(NotFoundError):
            await files.copy_references(db, source_id, page, content)


async def _body(response: Response, db: AsyncSession) -> bytes:
    assert isinstance(response, StreamingResponse)
    body = bytearray()
    with patch.object(files, "get_db_context") as context:
        context.return_value.__aenter__.return_value = db
        async for part in response.body_iterator:
            assert isinstance(part, bytes)
            body.extend(part)
    return bytes(body)


async def test_range_reads_only_the_requested_bytes_in_short_sessions(
    streams: AsyncExitStack,
) -> None:
    db = MagicMock(spec=AsyncSession)
    page = Artifact(id=uuid4(), organization_id=uuid4())
    file_id = uuid4()
    size = 100 * 1024 * 1024
    db.execute.return_value = MagicMock()
    db.execute.return_value.one_or_none.return_value = ("clip.mp4", size)
    download = await files.read(db, page, file_id, cover=False, public=False)
    stmt = db.execute.await_args.args[0]
    assert "octet_length(artifact_files.data)" in str(stmt)
    assert set(stmt.compile().params.values()) == {page.organization_id, page.id, file_id}
    invalid = await app_file_response(download, f"bytes={size}-", scope=streams, caller="reader")
    assert invalid.status_code == 416 and invalid.headers["content-range"] == f"bytes */{size}"
    db.scalar.assert_not_awaited()
    response = await app_file_response(download, "bytes=-1", scope=streams, caller="reader")
    assert response.status_code == 206 and response.headers["content-length"] == "1"
    assert response.headers["content-range"] == f"bytes {size - 1}-{size - 1}/{size}"
    db.scalar.assert_not_awaited()
    db.scalar.return_value = b"z"
    assert await _body(response, db) == b"z"
    stmt = db.scalar.await_args.args[0]
    assert "substr(artifact_files.data" in str(stmt)
    assert set(stmt.compile().params.values()) == {page.organization_id, page.id, file_id, size, 1}

    db.scalar.side_effect = [b"x" * files.CHUNK_BYTES, b"y"]
    with patch.object(files, "get_db_context") as context:
        context.return_value.__aenter__.return_value = db
        stream = await download.open_range(1, files.CHUNK_BYTES + 1, scope=streams)
        assert len(await anext(stream)) == files.CHUNK_BYTES
        context.return_value.__aexit__.assert_awaited_once()
        assert await anext(stream) == b"y"
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
        assert context.return_value.__aexit__.await_count == 2


@pytest.mark.parametrize("chunk", [None, b"x"])
async def test_a_missing_or_truncated_cover_fails_instead_of_switching_to_the_file(
    chunk: bytes | None,
    streams: AsyncExitStack,
) -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalar.return_value = chunk
    file = files.Download(
        files.repo.FileKey(uuid4(), uuid4(), uuid4(), True), "preview.png", 2, public=True
    )
    response = await app_file_response(file, None, scope=streams, caller="reader")
    with pytest.raises(NotFoundError):
        await _body(response, db)
    assert "substr(artifact_files.cover" in str(db.scalar.await_args.args[0])


@pytest.mark.security
async def test_attachment_admission_lasts_until_disconnect_and_frees_the_slot() -> None:
    org = uuid4()
    file = files.Download(
        files.repo.FileKey(org, uuid4(), uuid4(), False), "clip.mp4", 1000, public=True
    )
    live = deps.artifact_stream_scope()
    stack = await anext(live)
    try:
        for _ in range(6):
            await app_file_response(file, "bytes=0-9", scope=stack, caller="shared token")
        with pytest.raises(RateLimitError) as busy:
            await app_file_response(file, "bytes=0-9", scope=stack, caller="shared token")
        assert busy.value.details == {"retry_after_seconds": 1}
    finally:
        await live.aclose()
    with rate_limit.artifact_stream(org, public=True, caller="shared token"):
        pass


@pytest.mark.security
async def test_public_streams_leave_capacity_for_other_organizations_and_members(
    streams: AsyncExitStack,
) -> None:
    first, second, third = uuid4(), uuid4(), uuid4()

    def hold(org: UUID, caller: str, *, public: bool = True) -> None:
        streams.enter_context(rate_limit.artifact_stream(org, public=public, caller=caller))

    for i in range(8):
        hold(first, str(i))
    with pytest.raises(RateLimitError):
        hold(first, "fresh token")
    hold(second, "other")
    hold(second, "other")
    with pytest.raises(RateLimitError):
        hold(third, "public")
    hold(first, "member", public=False)
    hold(first, "member", public=False)
    with pytest.raises(RateLimitError):
        hold(first, "other member", public=False)
    for _ in range(4):
        hold(second, "editor", public=False)
    with pytest.raises(RateLimitError):
        hold(third, "editor", public=False)
    await streams.aclose()
    for _ in range(6):
        hold(first, "editor", public=False)
    with pytest.raises(RateLimitError):
        hold(first, "editor", public=False)
    hold(second, "editor", public=False)


@pytest.mark.security
async def test_public_downloads_refund_unsent_bytes_and_cannot_block_members() -> None:
    org = uuid4()
    key = files.repo.FileKey(org, uuid4(), uuid4(), False)
    file = files.Download(key, "clip.mp4", 6, public=True)
    member = files.Download(key, "clip.mp4", 6, public=False)
    db = MagicMock(spec=AsyncSession)
    db.scalar.side_effect = [b"abc", b"def", b"ghi"]
    with (
        patch.object(files, "CHUNK_BYTES", 3),
        patch.object(rate_limit, "_redis", None),
        patch.object(rate_limit, "ARTIFACT_BYTES_PER_AUDIENCE", 6),
        patch.object(rate_limit, "_artifact_bytes", rate_limit.LocalWindows()),
        patch.object(files, "get_db_context") as context,
    ):
        context.return_value.__aenter__.return_value = db
        # The response headers can be sent without ever starting the body.
        for _ in range(12):
            async with AsyncExitStack() as stack:
                await app_file_response(file, None, scope=stack, caller="public")
        db.scalar.assert_not_awaited()
        async with AsyncExitStack() as stack:
            response = await app_file_response(file, None, scope=stack, caller="public")
            assert isinstance(response, StreamingResponse)
            with pytest.raises(RateLimitError):
                await app_file_response(file, "bytes=0-0", scope=stack, caller="fresh URL")
            await app_file_response(member, None, scope=stack, caller="member")
            # Header and first chunk succeed. The next send sees a disconnect.
            send = AsyncMock(side_effect=[None, None, OSError("disconnected")])
            with pytest.raises(OSError):
                await response.stream_response(send)
        async with AsyncExitStack() as stack:
            with pytest.raises(RateLimitError):
                await app_file_response(file, "bytes=0-3", scope=stack, caller="public")
            last = await app_file_response(file, "bytes=0-2", scope=stack, caller="public")
            assert await _body(last, db) == b"ghi"
        async with AsyncExitStack() as stack:
            with pytest.raises(RateLimitError):
                await app_file_response(file, "bytes=0-0", scope=stack, caller="public")
            await app_file_response(member, None, scope=stack, caller="member")


@pytest.mark.security
async def test_download_reservations_follow_the_original_audience_across_redis_outages() -> None:
    redis = RedisClient()
    client = MagicMock()
    redis.client = client
    client.eval = AsyncMock(side_effect=[1, 0, 1, OSError(), TimeoutError()])
    org = uuid4()
    with (
        patch.object(rate_limit, "_redis", redis),
        patch.object(rate_limit, "ARTIFACT_BYTES_PER_AUDIENCE", 5),
        patch.object(rate_limit, "_artifact_bytes", rate_limit.LocalWindows()),
    ):
        async with rate_limit.artifact_transfer(org, 4, public=True) as transfer:
            transfer.sent = 3
            with pytest.raises(RateLimitError):
                async with rate_limit.artifact_transfer(org, 5, public=False):
                    pytest.fail("Redis denied admission")
        reserved, denied, settled = [call.args for call in client.eval.await_args_list]
        assert reserved[1:3] == (1, f"ratelimit:artifact_bytes:org:{org}:public")
        assert reserved[4:] == (4, 5, 60)
        assert denied[2] == f"ratelimit:artifact_bytes:org:{org}:members"
        assert settled[1:] == (1, reserved[2], reserved[3], 3)
        async with rate_limit.artifact_transfer(org, 2, public=True) as transfer:
            transfer.sent = 2
        with patch.object(rate_limit, "_redis", None):
            with pytest.raises(RateLimitError):
                async with rate_limit.artifact_transfer(org, 1, public=True):
                    pytest.fail("The local budget is exhausted")
            async with rate_limit.artifact_transfer(org, 5, public=False):
                pass
            async with rate_limit.artifact_transfer(uuid4(), 5, public=True):
                pass


@pytest.mark.security
async def test_late_disconnect_does_not_refund_the_next_minute() -> None:
    now = 0.0
    org = uuid4()
    with (
        patch.object(rate_limit, "_redis", None),
        patch.object(rate_limit, "ARTIFACT_BYTES_PER_AUDIENCE", 5),
        patch.object(rate_limit, "_artifact_bytes", rate_limit.LocalWindows(clock=lambda: now)),
    ):
        async with rate_limit.artifact_transfer(org, 5, public=True):
            now = 61.0
            async with rate_limit.artifact_transfer(org, 5, public=True) as current:
                current.sent = 5
        with pytest.raises(RateLimitError):
            async with rate_limit.artifact_transfer(org, 1, public=True):
                pytest.fail("The current window is full")


def _upload(data: bytes, field: str = "file") -> Request:
    wire = httpx.Request("POST", "http://test", files={field: ("a.PNG", data)})
    body = wire.read()
    return Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [(k.lower(), v) for k, v in wire.headers.raw],
        },
        receive=AsyncMock(
            side_effect=[
                {"type": "http.request", "body": body[:80], "more_body": True},
                {"type": "http.request", "body": body[80:], "more_body": False},
            ]
        ),
    )


@pytest.mark.security
@pytest.mark.parametrize("admitted", [False, True])
async def test_reject_app_upload_before_reading_any_bytes(
    client: httpx.AsyncClient, admitted: bool
) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    decisions = [rate_limit.Decision(True, 0), rate_limit.Decision(admitted, 12)]
    with (
        patch.object(
            rate_limit, "consume_with_local_floor", new=AsyncMock(side_effect=decisions)
        ) as meter,
        patch.object(
            ArtifactWorkspace,
            "editable",
            new=AsyncMock(side_effect=AuthorizationError(message="Denied", details={})),
        ) as check,
        patch.object(Request, "stream", side_effect=AssertionError("upload was read")) as stream,
    ):
        response = await client.post(
            f"{settings.API_V1_STR}/apps/{uuid4()}/files",
            files={"file": ("sample.png", b"private")},
        )
    first, second = meter.await_args_list
    assert first.kwargs["surface"] == second.kwargs["surface"] == "app_upload"
    assert first.kwargs["caller"].startswith(second.kwargs["caller"] + ":user:")
    assert response.status_code == (403 if admitted else 429)
    assert check.await_count == int(admitted)
    stream.assert_not_called()


@pytest.mark.security
async def test_upload_enforces_stream_and_spooled_size_before_file_read() -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    db = MagicMock(spec=AsyncSession)
    with (
        patch.object(ArtifactWorkspace, "editable", new=AsyncMock()),
        patch.object(routes, "file_limit", return_value=8),
        patch.object(UploadFile, "read", new=AsyncMock()) as read,
    ):
        for request in (
            _upload(b"small", "other"),
            _upload(b"a" * 9),
            _upload(b"a" * 65545),
            Request({"type": "http", "method": "POST", "headers": []}),
            Request(
                {
                    "type": "http",
                    "method": "POST",
                    "headers": [(b"content-type", b"multipart/form-data")],
                }
            ),
        ):
            with pytest.raises(BadRequestError):
                await routes.upload_app_file(uuid4(), ctx, db, request)
        read.assert_not_awaited()


@pytest.mark.security
async def test_draft_file_needs_edit_and_rechecks_after_validation(streams: AsyncExitStack) -> None:
    ctx = Principal(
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
    page = Artifact(id=uuid4(), organization_id=ctx.organization_id)
    db = MagicMock(spec=AsyncSession)
    db.execute.return_value = MagicMock()
    db.execute.return_value.one.return_value = (0, 0, 0)
    data = _png()
    with patch.object(ArtifactWorkspace, "editable", new=AsyncMock(return_value=page)) as edit:
        upload = _upload(data)
        meta = await routes.upload_app_file(page.id, ctx, db, upload)
        assert meta.mime == "image/png"
        edit.assert_awaited_with(ctx, page.id, lock=True)
        db.execute.return_value.one_or_none.return_value = ("image.png", len(data))
        db.scalar.return_value = data[:5]
        res = await routes.get_draft_file(
            page.id, UUID(meta.src[9:]), ctx, db, streams, False, "bytes=0-4"
        )
        assert not (
            await ArtifactWorkspace(db).file(ctx, page.id, UUID(meta.src[9:]), cover=False)
        ).public
        assert res.status_code == 206 and await _body(res, db) == data[:5]
        assert res.headers["content-type"] == "image/png"
        assert res.headers["cache-control"] == "private, no-store"
        edit.side_effect = AuthorizationError(message="Denied", details={})
        with pytest.raises(AuthorizationError):
            await ArtifactWorkspace(db).file(ctx, page.id, uuid4(), cover=False)
        with pytest.raises(AuthorizationError):
            await ArtifactWorkspace(db).add_file(ctx, page.id, "bad", b"")
        db.add.assert_called_once()


@pytest.mark.security
async def test_published_version_can_only_serve_its_own_files(streams: AsyncExitStack) -> None:
    db = MagicMock(spec=AsyncSession)
    service = artifact.ArtifactService(db)
    page = Artifact(id=uuid4(), organization_id=uuid4(), title="Deck", public_key="key")
    version = ArtifactVersion(
        id=uuid4(), artifact_id=page.id, media_type="text/html", bindings=[], actions=[]
    )
    file_id = uuid4()
    token = create_artifact_view_token(
        version.id,
        expires_in=timedelta(minutes=1),
        nonce="",
        live=False,
        audience="public",
        public_key="key",
    )
    db.execute.return_value = MagicMock()
    db.execute.return_value.one_or_none.return_value = ("demo.mp4", 4)
    db.scalar.return_value = b"demo"
    with (
        patch.object(
            artifact.artifact_repo,
            "get_version_with_artifact",
            new=AsyncMock(return_value=(version, page)),
        ),
        patch.object(
            artifact, "_load_version", new=AsyncMock(return_value=f"app-file:{file_id}".encode())
        ),
    ):
        with pytest.raises(NotFoundError):
            await service.view_file(token, uuid4(), cover=False)
        db.execute.assert_not_awaited()
        assert (await service.view_file(token, file_id, cover=False)).public
        member_token = create_artifact_view_token(
            version.id,
            expires_in=timedelta(minutes=1),
            nonce="",
            live=False,
            audience="member",
            user_id=uuid4(),
            organization_id=page.organization_id,
        )
        assert not (await service.view_file(member_token, file_id, cover=False)).public
        response = await get_app_file(token, file_id, service, streams, False, None)
        assert (
            await _body(response, db) == b"demo" and response.headers["content-type"] == "video/mp4"
        )
        served = await service.content(token)
        assert served.file_path.strip() == artifact.content_address(f"{token}/files/")
        assert (
            artifact.content_security_policy(file_path=served.file_path).count(served.file_path)
            == 2
        )
        page.public_key = "rotated"
        with pytest.raises(NotFoundError):
            await service.view_file(token, file_id, cover=False)


def test_portable_file_markup_and_word_caption() -> None:
    file = AppFileBlock(
        src=f"app-file:{uuid4()}", name='a"><x>.pdf', mime="application/pdf", size=500, width=50
    )
    source = "~~~agenticos-file\n" + file.model_dump_json() + "\n~~~\n\n~~~agenticos-file\n{}\n~~~"
    version = ArtifactVersion(media_type="text/markdown", bindings=[])
    body = artifact.render(version, source.encode(), title="Doc", nonce="", live=False).decode()
    assert '<figure data-app-file="' + file.src + '"' in body and 'data-width="50"' in body
    assert "<x>" not in body and 'data-name="a&quot;&gt;&lt;x&gt;.pdf"' in body
    assert '<code class="language-agenticos-file">{' in body
    assert Document(BytesIO(export_docx(source))).paragraphs[0].text == file.name
