"""What the upload preview reads beside a parse: the original's pages and its pictures."""

import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import anyio
import pymupdf
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.routes.v1 import _stored_bytes as stored_bytes
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.rag_document import RAGDocument
from app.main import app
from app.repositories import rag_document_repo
from app.schemas.rag import RAGDocumentPage, RAGDocumentPages
from app.services import rag_document as rag_document_module
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.rag import page_render
from app.services.rag.parsed_snapshot import ParsedSnapshotChunk
from app.services.rag.vectorstore import BaseVectorStore
from app.services.rag_document import RAGDocumentService

pytestmark = pytest.mark.anyio

_JPEG = b"\xff\xd8\xff"


def _pdf(path: Path) -> Path:
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.new_page(width=595, height=842).set_rotation(90)
    doc.save(str(path))
    doc.close()
    return path


def test_pages_are_measured_as_displayed_from_a_path_or_bytes(tmp_path: Path) -> None:
    path = _pdf(tmp_path / "manual.pdf")

    assert page_render.page_sizes(path) == [(595.0, 842.0), (842.0, 595.0)]
    assert page_render.page_sizes(path.read_bytes()) == page_render.page_sizes(path)


@pytest.mark.parametrize(("asked", "drawn"), [(800, 800), (50, 200), (9000, 2000)])
def test_a_page_is_drawn_as_a_jpeg_of_the_width_asked_within_bounds(
    tmp_path: Path, asked: int, drawn: int
) -> None:
    image = page_render.render_page(_pdf(tmp_path / "manual.pdf"), 1, asked)

    assert image is not None and image.startswith(_JPEG)
    assert pymupdf.Pixmap(image).width == drawn


@pytest.mark.parametrize("page_num", [0, 3])
def test_a_page_past_either_end_is_none(tmp_path: Path, page_num: int) -> None:
    assert page_render.render_page(_pdf(tmp_path / "manual.pdf"), page_num, 800) is None


def _single_page_pdf(path: Path, width: float, height: float) -> Path:
    doc = pymupdf.open()
    doc.new_page(width=width, height=height)
    doc.save(str(path))
    doc.close()
    return path


@pytest.mark.parametrize(("width", "height"), [(10, 14_400), (14_400, 10), (3000, 14_400)])
def test_a_page_of_an_extreme_size_is_drawn_within_the_pixel_and_side_bounds(
    tmp_path: Path, width: float, height: float
) -> None:
    image = page_render.render_page(
        _single_page_pdf(tmp_path / "strip.pdf", width, height), 1, 2000
    )

    assert image is not None
    drawn = pymupdf.Pixmap(image)
    assert drawn.width * drawn.height <= page_render.MAX_PIXELS * 1.01
    assert max(drawn.width, drawn.height) <= page_render.MAX_SIDE + 1


def test_a_page_with_no_area_is_not_drawn(tmp_path: Path, monkeypatch) -> None:
    path = _single_page_pdf(tmp_path / "flat.pdf", 595, 842)
    monkeypatch.setattr(pymupdf.Page, "rect", property(lambda _page: pymupdf.Rect(0, 0, 595, 0)))

    assert page_render.render_page(path, 1, 800) is None


class _Storage:
    def __init__(self, *, path: Path | None, data: bytes = b"", exists: bool = True) -> None:
        self.path = path
        self.data = data
        self.present = exists

    async def exists(self, storage_path: str) -> bool:
        return self.present

    def get_full_path(self, storage_path: str) -> Path | None:
        return self.path

    async def load(self, storage_path: str) -> bytes:
        raise AssertionError("an original is streamed, never read whole")

    async def open_stream(self, storage_path: str) -> AsyncGenerator[bytes]:
        async def chunks() -> AsyncGenerator[bytes]:
            for start in range(0, len(self.data), 1024):
                yield self.data[start : start + 1024]

        return chunks()


def _service(monkeypatch: pytest.MonkeyPatch, doc: RAGDocument, storage: _Storage):
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=doc))
    monkeypatch.setattr(rag_document_module, "get_file_storage", lambda: storage)
    return RAGDocumentService(db=cast(AsyncSession, None))


def _doc(*, filetype: str = "pdf", storage_path: str | None = "kb/manual.pdf") -> RAGDocument:
    return RAGDocument(
        id=uuid.uuid4(),
        collection_name="docs",
        filename=f"manual.{filetype}",
        filesize=1,
        filetype=filetype,
        status="stored",
        storage_path=storage_path,
        ingestion_config={},
    )


async def test_a_local_original_is_read_in_place(tmp_path: Path, monkeypatch) -> None:
    service = _service(monkeypatch, _doc(), _Storage(path=_pdf(tmp_path / "manual.pdf")))

    pages = await service.original_pages(str(uuid.uuid4()))

    assert pages == RAGDocumentPages(
        pages=[
            RAGDocumentPage(page_num=1, width=595, height=842),
            RAGDocumentPage(page_num=2, width=842, height=595),
        ]
    )


async def test_an_original_in_an_object_store_is_streamed_to_a_file_it_then_removes(
    tmp_path: Path, monkeypatch
) -> None:
    """Never held whole: concurrent page requests each holding an upload add up."""
    data = _pdf(tmp_path / "manual.pdf").read_bytes()
    service = _service(monkeypatch, _doc(), _Storage(path=None, data=data))
    copies: list[Path] = []
    render = page_render.render_page

    def render_from_disk(source: Path | bytes, page_num: int, width: int) -> bytes | None:
        assert isinstance(source, Path) and source.read_bytes() == data
        copies.append(source)
        return render(source, page_num, width)

    monkeypatch.setattr(page_render, "render_page", render_from_disk)

    image = await service.render_original_page(str(uuid.uuid4()), 2, 400)

    assert image.startswith(_JPEG)
    assert len(copies) == 1 and not copies[0].exists()


async def test_the_streamed_copy_is_removed_when_the_render_fails(
    tmp_path: Path, monkeypatch
) -> None:
    data = _pdf(tmp_path / "manual.pdf").read_bytes()
    service = _service(monkeypatch, _doc(), _Storage(path=None, data=data))
    copies: list[Path] = []

    def broken(source: Path | bytes) -> list[tuple[float, float]]:
        assert isinstance(source, Path)
        copies.append(source)
        raise RuntimeError("unreadable")

    monkeypatch.setattr(page_render, "page_sizes", broken)

    with pytest.raises(RuntimeError):
        await service.original_pages(str(uuid.uuid4()))

    assert len(copies) == 1 and not copies[0].exists()


@pytest.mark.parametrize(
    ("doc", "storage"),
    [
        (_doc(filetype="docx"), _Storage(path=None)),
        (_doc(storage_path=None), _Storage(path=None)),
        (_doc(), _Storage(path=None, exists=False)),
    ],
    ids=["not-a-pdf", "nothing-stored", "file-gone"],
)
async def test_an_original_that_is_no_stored_pdf_has_no_pages(
    monkeypatch, doc: RAGDocument, storage: _Storage
) -> None:
    service = _service(monkeypatch, doc, storage)

    assert await service.original_pages(str(doc.id)) == RAGDocumentPages(pages=[])
    with pytest.raises(NotFoundError):
        await service.render_original_page(str(doc.id), 1, 800)


async def test_a_page_the_pdf_does_not_have_is_not_found(tmp_path: Path, monkeypatch) -> None:
    service = _service(monkeypatch, _doc(), _Storage(path=_pdf(tmp_path / "manual.pdf")))

    with pytest.raises(NotFoundError, match="No such page"):
        await service.render_original_page(str(uuid.uuid4()), 3, 800)


_PICTURE = {
    "page_num": 1,
    "fate": "described",
    "bbox": [10.0, 20.0, 110.0, 220.0],
    "page_size": [595.0, 842.0],
    "description": "A wiring diagram.",
}


def _parsed_doc(status: str) -> RAGDocument:
    doc = _doc()
    doc.status = status
    doc.parsed_content_path = "rag/docs/_parsed/manual.jsonl"
    doc.vector_document_id = "vec-1"
    doc.ingestion_config = {"pdf_parser": "pymupdf", "describe_images": True}
    doc.image_description_model = "openai:gpt-4.1"
    doc.parse_pictures = [_PICTURE]
    return doc


async def test_a_previewed_parse_carries_its_pictures_and_who_read_them(monkeypatch) -> None:
    async def snapshot(storage: object, path: str) -> AsyncIterator[ParsedSnapshotChunk]:
        yield ParsedSnapshotChunk(
            page_num=1,
            chunk_num=0,
            content="<image_description>A wiring diagram.</image_description>",
        )

    monkeypatch.setattr(rag_document_module, "stored_snapshot_chunks", snapshot)
    service = _service(monkeypatch, _parsed_doc("stored"), _Storage(path=None))

    parsed = await service.get_parsed_content(str(uuid.uuid4()), cast(BaseVectorStore, None))

    assert parsed.describes_pictures is True
    assert parsed.image_model == "openai:gpt-4.1"
    assert [picture.model_dump() for picture in parsed.pictures] == [
        {
            **_PICTURE,
            "bbox": (10.0, 20.0, 110.0, 220.0),
            "page_size": (595.0, 842.0),
            "scan": False,
            # Stored before skipped pictures had a reason: read back without one.
            "reason": None,
            "refers_to": None,
        }
    ]


async def test_an_indexed_document_shows_no_preview_pictures(monkeypatch) -> None:
    store = MagicMock(get_document_chunks=AsyncMock(return_value=[]))
    service = _service(monkeypatch, _parsed_doc("done"), _Storage(path=None))
    monkeypatch.setattr(service, "vector_scope", AsyncMock(return_value=None))

    parsed = await service.get_parsed_content(str(uuid.uuid4()), cast(BaseVectorStore, store))

    assert parsed.pictures == []


_KB = SimpleNamespace(id=uuid.uuid4())
_DOC = uuid.uuid4()


@pytest.fixture
def documents() -> MagicMock:
    svc = MagicMock(
        original_pages=AsyncMock(
            return_value=RAGDocumentPages(
                pages=[RAGDocumentPage(page_num=1, width=595, height=842)]
            )
        ),
        render_original_page=AsyncMock(return_value=_JPEG + b"page"),
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: MagicMock(
        get=AsyncMock(return_value=_KB)
    )
    app.dependency_overrides[deps.get_collection_access_service] = lambda: MagicMock(
        kb_document=AsyncMock(return_value=SimpleNamespace(id=_DOC))
    )
    app.dependency_overrides[deps.get_rag_document_service] = lambda: svc
    return svc


_URL = f"{settings.API_V1_STR}/kb/{_KB.id}/documents/{_DOC}/pages"


async def test_the_pages_route_lists_the_originals_pages(
    client: AsyncClient, documents: MagicMock
) -> None:
    response = await client.get(_URL)

    assert response.status_code == 200
    assert response.json() == {"pages": [{"page_num": 1, "width": 595.0, "height": 842.0}]}
    documents.original_pages.assert_awaited_once_with(str(_DOC))


async def test_a_page_is_served_as_a_cacheable_jpeg(
    client: AsyncClient, documents: MagicMock
) -> None:
    response = await client.get(f"{_URL}/2", params={"width": 640})

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "private, max-age=3600"
    assert response.content == _JPEG + b"page"
    documents.render_original_page.assert_awaited_once_with(str(_DOC), 2, 640)


@pytest.mark.parametrize("query", ["0?width=800", "1?width=100", "1?width=4000"])
async def test_a_page_or_width_out_of_bounds_is_refused(
    client: AsyncClient, documents: MagicMock, query: str
) -> None:
    response = await client.get(f"{_URL}/{query}")

    assert response.status_code == 422
    documents.render_original_page.assert_not_awaited()


@pytest.fixture
def picture_store(monkeypatch: pytest.MonkeyPatch) -> _Storage:
    """An object store holding the picture: streamed in chunks, never loaded whole."""
    store = _Storage(path=None, data=b"png-bytes")
    monkeypatch.setattr(stored_bytes, "get_file_storage", lambda: store)
    return store


async def test_a_kept_picture_is_served_by_its_id(
    client: AsyncClient, documents: MagicMock, picture_store: _Storage
) -> None:
    picture = uuid.uuid4()
    documents.document_picture = AsyncMock(return_value=("rag/pictures/p", "image/png"))

    response = await client.get(
        f"{settings.API_V1_STR}/kb/{_KB.id}/documents/{_DOC}/pictures/{picture}"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, max-age=86400"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content == b"png-bytes"
    documents.document_picture.assert_awaited_once_with(str(_DOC), picture)


async def test_a_picture_is_served_by_its_id_alone(
    client: AsyncClient, documents: MagicMock, picture_store: _Storage
) -> None:
    """The address a `![caption](picture:<id>)` reference is drawn from."""
    picture = uuid.uuid4()
    documents.readable_picture_file = AsyncMock(return_value=("rag/pictures/p", "image/png"))

    response = await client.get(f"{settings.API_V1_STR}/rag/pictures/{picture}")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == b"png-bytes"
    (_, asked), _ = documents.readable_picture_file.await_args
    assert asked == picture


async def test_a_picture_the_store_lost_is_not_found(
    client: AsyncClient, documents: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _Storage(path=None)

    async def missing(storage_path: str) -> AsyncGenerator[bytes]:
        raise FileNotFoundError(storage_path)

    monkeypatch.setattr(store, "open_stream", missing)
    monkeypatch.setattr(stored_bytes, "get_file_storage", lambda: store)
    documents.readable_picture_file = AsyncMock(return_value=("rag/pictures/p", "image/png"))

    response = await client.get(f"{settings.API_V1_STR}/rag/pictures/{uuid.uuid4()}")

    assert response.status_code == 404


@pytest.mark.security
async def test_a_picture_kept_as_another_type_is_not_served(
    client: AsyncClient, documents: MagicMock, picture_store: _Storage
) -> None:
    """Served from the console's origin, an HTML "picture" would run with the reader's session."""
    documents.readable_picture_file = AsyncMock(return_value=("rag/pictures/p", "text/html"))

    response = await client.get(f"{settings.API_V1_STR}/rag/pictures/{uuid.uuid4()}")

    assert response.status_code == 404


class TestAReadablePicture:
    """A picture by its id alone is held to the base's read rule and its scope."""

    @pytest.fixture
    def found(self, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
        kb = SimpleNamespace(id=uuid.uuid4())
        doc = SimpleNamespace(id=uuid.uuid4(), knowledge_base_id=kb.id)
        picture = SimpleNamespace(
            rag_document_id=doc.id, storage_path="rag/pictures/p", mime_type="image/png"
        )
        state = SimpleNamespace(
            picture=AsyncMock(return_value=picture),
            doc=AsyncMock(return_value=doc),
            kb=AsyncMock(return_value=kb),
            readable=AsyncMock(return_value=True),
            in_scope=AsyncMock(return_value=True),
            storage=MagicMock(load=AsyncMock(return_value=b"png")),
        )
        monkeypatch.setattr(rag_document_module.document_picture_repo, "get", state.picture)
        monkeypatch.setattr(rag_document_repo, "get_by_id", state.doc)
        monkeypatch.setattr(rag_document_module.knowledge_base_repo, "get_by_id", state.kb)
        monkeypatch.setattr(rag_document_module, "readable_kb", state.readable)
        monkeypatch.setattr(rag_document_repo, "is_in_collection_scope", state.in_scope)
        monkeypatch.setattr(rag_document_module.CollectionScope, "of", MagicMock())
        monkeypatch.setattr(rag_document_module, "get_file_storage", lambda: state.storage)
        return state

    @staticmethod
    def _service() -> RAGDocumentService:
        return RAGDocumentService(cast(AsyncSession, MagicMock()))

    @staticmethod
    def _ctx() -> Principal:
        return Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def test_a_reader_of_the_base_gets_the_picture(self, found: SimpleNamespace) -> None:
        assert await self._service().readable_picture(self._ctx(), uuid.uuid4()) == (
            b"png",
            "image/png",
        )
        found.storage.load.assert_awaited_once_with("rag/pictures/p")

    @pytest.mark.security
    @pytest.mark.parametrize("missing", ["picture", "doc", "kb", "no_base", "readable", "in_scope"])
    async def test_anything_out_of_reach_is_not_found(
        self, found: SimpleNamespace, missing: str
    ) -> None:
        if missing == "no_base":
            found.doc.return_value = SimpleNamespace(id=uuid.uuid4(), knowledge_base_id=None)
        elif missing in {"readable", "in_scope"}:
            getattr(found, missing).return_value = False
        else:
            getattr(found, missing).return_value = None

        with pytest.raises(NotFoundError):
            await self._service().readable_picture(self._ctx(), uuid.uuid4())
        found.storage.load.assert_not_awaited()


async def test_object_store_copies_on_this_host_are_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A burst of page requests waits for a copy to go rather than filling the disk."""
    monkeypatch.setattr(rag_document_module, "_ORIGINAL_COPIES", 2)
    monkeypatch.setattr(
        rag_document_module, "_copy_gates", rag_document_module.weakref.WeakKeyDictionary()
    )
    service = _service(
        monkeypatch, _doc(), _Storage(path=None, data=_pdf(tmp_path / "m.pdf").read_bytes())
    )
    held = anyio.Event()
    inside = 0
    most = 0

    async def hold() -> None:
        nonlocal inside, most
        async with service._pdf_original(str(uuid.uuid4())) as source:
            assert source is not None and source.exists()
            inside += 1
            most = max(most, inside)
            await held.wait()
            inside -= 1

    async with anyio.create_task_group() as tasks:
        for _ in range(4):
            tasks.start_soon(hold)
        await anyio.wait_all_tasks_blocked()
        assert inside == 2
        held.set()

    assert most == 2


@pytest.mark.security
async def test_page_renders_in_one_process_are_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A burst of page requests waits for a render rather than holding a pixmap each."""
    monkeypatch.setattr(rag_document_module, "_PAGE_RENDERS", 2)
    monkeypatch.setattr(
        rag_document_module, "_render_gates", rag_document_module.weakref.WeakKeyDictionary()
    )
    service = _service(monkeypatch, _doc(), _Storage(path=_pdf(tmp_path / "r.pdf")))
    held = anyio.Event()
    inside = 0
    most = 0

    async def render(*_: object) -> bytes:
        nonlocal inside, most
        inside += 1
        most = max(most, inside)
        await held.wait()
        inside -= 1
        return b"jpeg"

    monkeypatch.setattr(rag_document_module, "run_blocking", render)

    async with anyio.create_task_group() as tasks:
        for _ in range(4):
            tasks.start_soon(service.render_original_page, str(uuid.uuid4()), 1, 400)
        await anyio.wait_all_tasks_blocked()
        assert inside == 2
        held.set()

    assert most == 2
