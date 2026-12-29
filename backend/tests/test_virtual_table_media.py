"""Images inherit table grants and storage admission, including refusal paths."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.db.models.virtual_table import VirtualTable, VirtualTableMedia
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.virtual_tables import media
from app.services.virtual_tables.exceptions import QuotaExceededError, TableArchivedError

pytestmark = pytest.mark.anyio
PNG = b"\x89PNG\r\n\x1a\nexample"


@pytest.fixture
def context() -> Principal:
    return Principal(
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


@pytest.fixture
def setup(context: Principal, monkeypatch: pytest.MonkeyPatch):
    db = MagicMock(spec=AsyncSession)
    service = media.MediaOperations(db)
    table = VirtualTable(id=uuid4(), organization_id=context.organization_id, archived_at=None)
    loaded = AsyncMock(return_value=table)
    monkeypatch.setattr(service, "_load_table", loaded)
    monkeypatch.setattr(media, "lock_storage", AsyncMock())
    monkeypatch.setattr(media, "enforce_storage", AsyncMock())
    created = AsyncMock(
        return_value=VirtualTableMedia(
            id=uuid4(), table_id=table.id, data=PNG, mime_type="image/png"
        )
    )
    found = AsyncMock(return_value=created.return_value)
    monkeypatch.setattr(media.virtual_table_repo, "create_media", created)
    monkeypatch.setattr(media.virtual_table_repo, "get_media", found)
    return (service, table, loaded, created, found)


@pytest.mark.security
async def test_upload_and_read_use_table_permissions_and_tenant(context, setup):
    service, table, loaded, created, found = setup
    image = await service.upload_image(context, table.id, PNG)
    assert "VirtualTableMedia" in repr(image)
    loaded.assert_awaited_once_with(context, table.id, Perm.TABLES_EDIT, share=True)
    created.assert_awaited_once_with(
        service.db,
        organization_id=context.organization_id,
        table_id=table.id,
        data=PNG,
        mime_type="image/png",
    )
    assert await service.read_image(context, table.id, image.id) is image
    loaded.assert_awaited_with(context, table.id, Perm.TABLES_VIEW)
    found.assert_awaited_once_with(
        service.db, organization_id=context.organization_id, table_id=table.id, media_id=image.id
    )


@pytest.mark.parametrize("data", [b"", b"<svg></svg>", PNG + b"x" * media.MAX_IMAGE_BYTES])
async def test_invalid_or_oversized_images_write_nothing(context, setup, data):
    service, table, _, created, _ = setup
    with pytest.raises(BadRequestError):
        await service.upload_image(context, table.id, data)
    created.assert_not_awaited()


async def test_a_revoked_grant_never_reads_image_bytes(context, setup):
    service, table, loaded, created, found = setup
    loaded.side_effect = NotFoundError(message="Table not found")
    with pytest.raises(NotFoundError):
        await service.read_image(context, table.id, uuid4())
    found.assert_not_awaited()
    with pytest.raises(NotFoundError):
        await service.upload_image(context, table.id, PNG)
    created.assert_not_awaited()


async def test_missing_image_does_not_resolve_in_another_table(context, setup):
    service, table, _, _, found = setup
    found.return_value = None
    with pytest.raises(NotFoundError):
        await service.read_image(context, table.id, uuid4())


async def test_quota_refusal_exits_the_image_savepoint(context, setup, monkeypatch):
    service, table, _, _, _ = setup
    monkeypatch.setattr(
        media,
        "enforce_storage",
        AsyncMock(side_effect=QuotaExceededError(quota="storage_bytes", limit=1, message="Full")),
    )
    with pytest.raises(QuotaExceededError):
        await service.upload_image(context, table.id, PNG)
    service.db.begin_nested.return_value.__aexit__.assert_awaited_once()


async def test_archived_tables_refuse_uploads_but_still_allow_reads(context, setup):
    from datetime import UTC, datetime

    service, table, _, created, found = setup
    table.archived_at = datetime.now(UTC)
    with pytest.raises(TableArchivedError):
        await service.upload_image(context, table.id, PNG)
    created.assert_not_awaited()
    assert await service.read_image(context, table.id, uuid4()) is found.return_value


class TestPlacingDocumentPictures:
    """A document picture written into a Markdown cell becomes the table's own image."""

    PICTURE = "0b9c3a52-6f0e-4c1d-9a7b-2f1e0d3c4b5a"

    @pytest.fixture
    def placing(self, context: Principal, monkeypatch: pytest.MonkeyPatch):
        from app.schemas.virtual_table import ColumnDef

        table = VirtualTable(id=uuid4(), organization_id=context.organization_id)
        body = ColumnDef(id=uuid4(), label="Body", type="rich_text")
        title = ColumnDef(id=uuid4(), label="Title", type="text")
        copy = VirtualTableMedia(id=uuid4(), table_id=table.id, data=PNG, mime_type="image/png")
        readable = AsyncMock(return_value=(PNG, "image/png"))
        monkeypatch.setattr(media.RAGDocumentService, "readable_picture", readable)
        found = AsyncMock(return_value=None)
        created = AsyncMock(return_value=copy)
        monkeypatch.setattr(media.virtual_table_repo, "find_media", found)
        monkeypatch.setattr(media.virtual_table_repo, "create_media", created)
        exists = AsyncMock(return_value=True)
        monkeypatch.setattr(media.virtual_table_repo, "media_exists", exists)
        db = MagicMock(spec=AsyncSession)
        copies = media.PictureCopies()

        async def place(values):
            return await media.place_pictures(db, context, table, [body, title], values, copies)

        self.exists = exists
        return (place, body, title, table, copy, readable, found, created)

    async def test_a_picture_is_copied_once_and_shown_from_the_table(self, context, placing):
        place, body, title, table, copy, readable, _, created = placing
        text = f"See ![pump](picture:{self.PICTURE}) and ![again](picture:{self.PICTURE.upper()})"
        untouched = f"![pump](picture:{self.PICTURE})"
        placed = await place({str(body.id): text, str(title.id): untouched})
        url = media.media_url(
            organization_id=context.organization_id, table_id=table.id, media_id=copy.id
        )
        assert placed[str(body.id)] == f"See ![pump]({url}) and ![again]({url})"
        assert placed[str(title.id)] == untouched
        readable.assert_awaited_once()
        created.assert_awaited_once()

    async def test_a_picture_the_table_already_holds_is_not_copied_again(self, placing):
        place, body, _, _, copy, _, found, created = placing
        found.return_value = copy
        placed = await place({str(body.id): f"![](picture:{self.PICTURE})"})
        assert str(copy.id) in placed[str(body.id)]
        created.assert_not_awaited()

    async def test_text_without_pictures_is_left_alone(self, placing):
        place, body, *_, readable, _, _ = placing
        values = {str(body.id): "No pictures here", "other": None}
        assert await place(values) == values
        readable.assert_not_awaited()

    @pytest.mark.security
    async def test_a_picture_out_of_the_writers_reach_refuses_the_record(self, placing):
        place, body, *_, readable, _, created = placing
        readable.side_effect = NotFoundError(message="Picture not found")
        with pytest.raises(media.InvalidRecordError, match="Body"):
            await place({str(body.id): f"![](picture:{self.PICTURE})"})
        created.assert_not_awaited()

    async def test_a_picture_a_table_cannot_hold_refuses_the_record(self, placing):
        place, body, *_, readable, _, created = placing
        readable.return_value = (b"<svg/>", "image/svg+xml")
        with pytest.raises(media.InvalidRecordError, match="not an image a table can hold"):
            await place({str(body.id): f"![](picture:{self.PICTURE})"})
        created.assert_not_awaited()

    async def test_a_batch_reads_each_picture_once_across_records_and_columns(self, placing):
        place, body, title, *_, readable, _, created = placing
        title.type = "rich_text"
        cell = f"![](picture:{self.PICTURE})"
        for _ in range(3):
            await place({str(body.id): cell, str(title.id): cell})
        readable.assert_awaited_once()
        created.assert_awaited_once()

    async def test_a_copy_rolled_back_with_a_refused_record_is_made_again(self, placing):
        place, body, *_, readable, _, created = placing
        cell = f"![](picture:{self.PICTURE})"
        await place({str(body.id): cell})
        self.exists.return_value = False
        await place({str(body.id): cell})
        assert readable.await_count == 2
        assert created.await_count == 2

    @pytest.mark.security
    async def test_a_write_copies_only_so_many_pictures(self, placing, monkeypatch):
        place, body, *_, readable, _, _ = placing
        monkeypatch.setattr(media, "MAX_PICTURE_LOADS", 2)
        cell = " ".join(f"![](picture:{uuid4()})" for _ in range(3))
        with pytest.raises(media.InvalidRecordError, match="At most 2 pictures"):
            await place({str(body.id): cell})
        assert readable.await_count == 2
