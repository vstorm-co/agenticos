"""Stored document pictures: who keeps them, who may open them, and the tool that does."""

import io
import json
import uuid
from types import TracebackType
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image
from pydantic_ai import Agent, BinaryContent, ModelRetry, RunContext, ToolReturn
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.agents.capabilities._generated import MediaSlot, StoredMedia
from app.agents.capabilities.knowledge._toolset import (
    MAX_PICTURE_BYTES,
    PICTURES_PER_RUN,
    build_knowledge_toolset,
)
from app.agents.deps import AgentDeps
from app.core.exceptions import NotFoundError
from app.db.models.rag_document import RAGDocument
from app.db.models.rag_document_picture import RAGDocumentPicture
from app.db.vector_tables import VectorScope, VectorWriterKind
from app.services.rag.image_describer import DescriptionKey
from app.services.rag_document import AgentPicture, RAGDocumentService
from app.worker.tasks import rag_tasks

pytestmark = pytest.mark.anyio


def _png(width: int = 4, height: int = 4) -> bytes:
    out = io.BytesIO()
    # One bit a pixel, so a canvas past the limit costs the test little memory.
    Image.new("1", (width, height)).save(out, format="PNG")
    return out.getvalue()


PNG = _png()

ORG = uuid.uuid4()
OTHER_ORG = uuid.uuid4()
KB = uuid.uuid4()
DOC = uuid.uuid4()
PICTURE = uuid.uuid4()
SHA = "a" * 64
SERVICE = "app.services.rag_document"
TOOLSET = "app.agents.capabilities.knowledge._toolset"


def _doc(**overrides: Any) -> RAGDocument:
    fields: dict[str, Any] = {
        "id": DOC,
        "collection_name": "handbook",
        "filename": "manual.pdf",
        "organization_id": ORG,
        "knowledge_base_id": KB,
        "writer_kind": VectorWriterKind.DOCUMENT,
    }
    fields.update(overrides)
    return RAGDocument(**fields)


def _picture(**overrides: Any) -> RAGDocumentPicture:
    fields: dict[str, Any] = {
        "id": PICTURE,
        "rag_document_id": DOC,
        "image_sha256": SHA,
        "mime_type": "image/png",
        "page_num": 4,
        "storage_path": f"rag/pictures/{DOC}/{SHA}",
    }
    fields.update(overrides)
    return RAGDocumentPicture(**fields)


def _storage(data: bytes = b"png") -> MagicMock:
    return MagicMock(
        load=AsyncMock(return_value=data),
        save_at=AsyncMock(),
        size=AsyncMock(return_value=len(data)),
    )


class TestKeepingAPicture:
    async def test_it_is_written_to_the_path_of_the_kept_row(self) -> None:
        storage = _storage()
        path = f"rag/pictures/{DOC}/{SHA}"
        keep = AsyncMock(return_value=(PICTURE, path))
        db = MagicMock(scalar=AsyncMock(return_value=DOC))
        with (
            patch(f"{SERVICE}.get_file_storage", return_value=storage),
            patch(f"{SERVICE}.document_picture_repo.keep", keep),
        ):
            # Declared as something else, kept as what its bytes say.
            picture_id = await RAGDocumentService(db).keep_picture(
                str(DOC), SHA, PNG, mime_type="image/jpeg", page_num=4, attempt=1
            )

        assert picture_id == str(PICTURE)
        storage.save_at.assert_awaited_once_with(path, PNG)
        assert keep.await_args.args == (db,)
        proposed_path = keep.await_args.kwargs["storage_path"]
        assert proposed_path.startswith(f"rag/pictures/{DOC}/") and proposed_path != path
        assert keep.await_args.kwargs == {
            "rag_document_id": DOC,
            "image_sha256": SHA,
            "mime_type": "image/png",
            "page_num": 4,
            "storage_path": proposed_path,
        }

    async def test_a_new_rows_file_is_removed_if_the_transaction_rolls_back(self) -> None:
        """A retry allocates a fresh path, so an uncommitted file would be left with no row."""
        storage = _storage()
        db = MagicMock(scalar=AsyncMock(return_value=DOC))

        async def keep_new(*_args: Any, storage_path: str, **_kwargs: Any) -> tuple[uuid.UUID, str]:
            return PICTURE, storage_path

        undo = MagicMock()
        delete = MagicMock(return_value="unlink")
        with (
            patch(f"{SERVICE}.get_file_storage", return_value=storage),
            patch(f"{SERVICE}.document_picture_repo.keep", AsyncMock(side_effect=keep_new)),
            patch(f"{SERVICE}.spawn_after_rollback", undo),
            patch(f"{SERVICE}.delete_files_best_effort", delete),
        ):
            await RAGDocumentService(db).keep_picture(
                str(DOC), SHA, PNG, mime_type="image/png", page_num=1, attempt=1
            )

        path = storage.save_at.await_args.args[0]
        delete.assert_called_once_with([path])
        undo.assert_called_once_with(db, "unlink", name="remove an uncommitted document picture")

    async def test_an_existing_rows_file_is_kept_if_the_transaction_rolls_back(self) -> None:
        """The row that already held the path survives a rollback, so its file must too."""
        storage = _storage()
        db = MagicMock(scalar=AsyncMock(return_value=DOC))
        undo = MagicMock()
        with (
            patch(f"{SERVICE}.get_file_storage", return_value=storage),
            patch(
                f"{SERVICE}.document_picture_repo.keep",
                AsyncMock(return_value=(PICTURE, f"rag/pictures/{DOC}/{SHA}")),
            ),
            patch(f"{SERVICE}.spawn_after_rollback", undo),
        ):
            await RAGDocumentService(db).keep_picture(
                str(DOC), SHA, PNG, mime_type="image/png", page_num=1, attempt=1
            )

        undo.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize(
        "data",
        [
            b"<html><script>alert(1)</script>",
            b"%PDF-1.7",
            b"",
            b"\x89PNG\r\n\x1a\nnot really",
            _png(8_000, 6_000),
        ],
        ids=["html", "pdf", "empty", "broken", "huge canvas"],
    )
    async def test_bytes_that_are_not_an_image_are_not_kept(self, data: bytes) -> None:
        """A parser service can label anything an image; the console would serve it inline."""
        storage = _storage()
        keep = AsyncMock(return_value=PICTURE)
        with (
            patch(f"{SERVICE}.get_file_storage", return_value=storage),
            patch(f"{SERVICE}.document_picture_repo.keep", keep),
        ):
            picture_id = await RAGDocumentService(MagicMock()).keep_picture(
                str(DOC), SHA, data, mime_type="image/png", page_num=1, attempt=1
            )

        assert picture_id is None
        keep.assert_not_awaited()
        storage.save_at.assert_not_awaited()

    async def test_retaining_hands_back_the_files_to_unlink(self) -> None:
        retain = AsyncMock(return_value=["rag/pictures/x/b"])
        with patch(f"{SERVICE}.document_picture_repo.retain", retain):
            db = MagicMock(scalar=AsyncMock(return_value=DOC))
            dropped = await RAGDocumentService(db).retain_pictures(str(DOC), [SHA], attempt=1)

        assert dropped == ["rag/pictures/x/b"]
        assert retain.await_args.kwargs == {"rag_document_id": DOC, "digests": [SHA]}


class TestTheConsoleOpeningAPicture:
    async def test_a_picture_of_this_document_is_served(self) -> None:
        picture = _picture()
        with patch(f"{SERVICE}.document_picture_repo.get", AsyncMock(return_value=picture)):
            found = await RAGDocumentService(MagicMock()).document_picture(str(DOC), PICTURE)

        assert found == (picture.storage_path, "image/png")

    @pytest.mark.security
    @pytest.mark.parametrize("picture", [None, _picture(rag_document_id=uuid.uuid4())])
    async def test_another_documents_picture_is_not_found(
        self, picture: RAGDocumentPicture | None
    ) -> None:
        """The route checks access to the document in the path, so the picture must be its own."""
        with (
            patch(f"{SERVICE}.document_picture_repo.get", AsyncMock(return_value=picture)),
            pytest.raises(NotFoundError),
        ):
            await RAGDocumentService(MagicMock()).document_picture(str(DOC), PICTURE)


async def _for_agent(
    doc: RAGDocument | None,
    *,
    scopes: dict[str, VectorScope] | None = None,
    collections: tuple[str, ...] = ("handbook",),
    picture_id: str = str(PICTURE),
) -> AgentPicture:
    with (
        patch(f"{SERVICE}.document_picture_repo.get", AsyncMock(return_value=_picture())),
        patch(f"{SERVICE}.rag_document_repo.get_by_id", AsyncMock(return_value=doc)),
        patch(f"{SERVICE}.get_file_storage", return_value=_storage()),
    ):
        return await RAGDocumentService(MagicMock()).picture_for_agent(
            picture_id,
            organization_id=ORG,
            collection_names=collections,
            vector_scopes={"handbook": VectorScope(tenant=ORG, knowledge_base_id=KB)}
            if scopes is None
            else scopes,
        )


class TestWhatAnAgentMayOpen:
    async def test_a_picture_of_its_bound_base_opens(self) -> None:
        picture = await _for_agent(_doc())

        assert picture.storage_path == f"rag/pictures/{DOC}/{SHA}"
        assert (picture.size, picture.mime_type, picture.document.filename, picture.page) == (
            3,
            "image/png",
            "manual.pdf",
            4,
        )

    async def test_a_picture_of_an_additional_bound_base_opens(self) -> None:
        other = uuid.uuid4()
        scope = VectorScope(
            tenant=ORG, knowledge_base_id=KB, additional_knowledge_base_ids=(other,)
        )

        await _for_agent(_doc(knowledge_base_id=other), scopes={"handbook": scope})

    @pytest.mark.security
    async def test_an_unfiled_document_of_the_tenant_opens_where_the_base_takes_them(self) -> None:
        await _for_agent(_doc(knowledge_base_id=None))

    async def test_an_operator_written_unfiled_document_opens_for_a_public_read(self) -> None:
        scope = VectorScope(tenant=None, knowledge_base_id=KB, operator_unfiled_only=True)

        await _for_agent(
            _doc(
                knowledge_base_id=None, organization_id=None, writer_kind=VectorWriterKind.OPERATOR
            ),
            scopes={"handbook": scope},
        )

    @pytest.mark.security
    async def test_a_scope_with_no_base_reads_its_tenant(self) -> None:
        await _for_agent(
            _doc(knowledge_base_id=None),
            scopes={"handbook": VectorScope(tenant=ORG, knowledge_base_id=None)},
        )

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("doc", "scopes", "collections"),
        [
            (None, None, ("handbook",)),
            (_doc(), None, ("other",)),
            (_doc(knowledge_base_id=uuid.uuid4()), None, ("handbook",)),
            (_doc(knowledge_base_id=None, organization_id=OTHER_ORG), None, ("handbook",)),
            (
                _doc(knowledge_base_id=None),
                {"handbook": VectorScope(tenant=ORG, knowledge_base_id=KB, takes_unfiled=False)},
                ("handbook",),
            ),
            (
                _doc(knowledge_base_id=None, organization_id=None),
                {
                    "handbook": VectorScope(
                        tenant=None, knowledge_base_id=KB, operator_unfiled_only=True
                    )
                },
                ("handbook",),
            ),
            (_doc(knowledge_base_id=None, organization_id=OTHER_ORG), {}, ("handbook",)),
            (_doc(knowledge_base_id=None), {}, ("handbook",)),
            (
                _doc(),
                {
                    "handbook": VectorScope(
                        tenant=ORG, knowledge_base_id=None, operator_unfiled_only=True
                    )
                },
                ("handbook",),
            ),
        ],
        ids=[
            "document-gone",
            "collection-not-bound",
            "another-base-same-name",
            "another-organizations-unfiled",
            "base-takes-no-unfiled",
            "member-written-unfiled-on-public-read",
            "another-organization-no-base",
            "name-with-no-scope",
            "filed-document-on-operator-only-read",
        ],
    )
    async def test_anything_outside_the_agents_search_is_not_found(
        self,
        doc: RAGDocument | None,
        scopes: dict[str, VectorScope] | None,
        collections: tuple[str, ...],
    ) -> None:
        with pytest.raises(NotFoundError):
            await _for_agent(doc, scopes=scopes, collections=collections)

    @pytest.mark.security
    async def test_an_id_that_is_not_a_uuid_is_not_found(self) -> None:
        with pytest.raises(NotFoundError):
            await _for_agent(_doc(), picture_id="../../etc/passwd")

    @pytest.mark.security
    async def test_an_unknown_picture_is_not_found(self) -> None:
        with (
            patch(f"{SERVICE}.document_picture_repo.get", AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await RAGDocumentService(MagicMock()).picture_for_agent(
                str(PICTURE), organization_id=ORG, collection_names=["handbook"], vector_scopes={}
            )


class _Session:
    def __init__(self, exit_error: BaseException | None = None) -> None:
        self.exit_error = exit_error

    async def __aenter__(self) -> MagicMock:
        return MagicMock()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self.exit_error is not None:
            raise self.exit_error


class TestTheWorkersPictureStore:
    async def test_keeping_stores_through_the_service(self) -> None:
        documents = MagicMock(keep_picture=AsyncMock(return_value=str(PICTURE)))
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch(f"{SERVICE}.RAGDocumentService", return_value=documents),
        ):
            kept = await rag_tasks._DocumentPictures(str(DOC), 1).keep(SHA, b"png", "image/png", 4)

        assert kept == str(PICTURE)
        documents.keep_picture.assert_awaited_once_with(
            str(DOC), SHA, b"png", mime_type="image/png", page_num=4, attempt=1
        )

    @pytest.mark.parametrize("where", ["write", "commit"])
    async def test_a_document_deleted_mid_parse_gets_no_id(self, where: str) -> None:
        violation = IntegrityError("INSERT ...", {}, Exception("foreign key"))
        documents = MagicMock(
            keep_picture=AsyncMock(
                side_effect=violation if where == "write" else None, return_value=str(PICTURE)
            )
        )
        session = _Session(violation if where == "commit" else None)
        with (
            patch.object(rag_tasks, "get_worker_db_context", lambda: session),
            patch(f"{SERVICE}.RAGDocumentService", return_value=documents),
        ):
            assert (
                await rag_tasks._DocumentPictures(str(DOC), 1).keep(SHA, b"png", "image/png", 4)
                is None
            )

    async def test_a_storage_failure_fails_the_document(self) -> None:
        """Not a cache: a picture the text names and nothing stores would be a dead id."""
        documents = MagicMock(keep_picture=AsyncMock(side_effect=OSError("disk full")))
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch(f"{SERVICE}.RAGDocumentService", return_value=documents),
            pytest.raises(OSError),
        ):
            await rag_tasks._DocumentPictures(str(DOC), 1).keep(SHA, b"png", "image/png", 4)

    async def test_retaining_unlinks_what_was_dropped_after_the_commit(self) -> None:
        order: list[str] = []
        documents = MagicMock(
            retain_pictures=AsyncMock(
                side_effect=lambda *a, **kw: order.append("retain") or ["rag/pictures/x/b"]
            )
        )

        class _Committing(_Session):
            async def __aexit__(self, *args: object) -> None:
                order.append("commit")

        async def unlink(paths: list[str]) -> None:
            order.append(f"unlink {paths}")

        with (
            patch.object(rag_tasks, "get_worker_db_context", lambda: _Committing()),
            patch(f"{SERVICE}.RAGDocumentService", return_value=documents),
            patch("app.services.file_storage.delete_files_best_effort", unlink),
        ):
            await rag_tasks._DocumentPictures(str(DOC), 1).retain([SHA])

        assert order == ["retain", "commit", "unlink ['rag/pictures/x/b']"]

    async def test_a_resumed_parser_leaves_pictures_saved_by_the_retry(self) -> None:
        old_worker = rag_tasks._DocumentPictures(str(DOC), 1)
        new_worker = rag_tasks._DocumentPictures(str(DOC), 2)
        path = f"rag/pictures/{DOC}/new"
        storage = _storage()
        db = MagicMock(scalar=AsyncMock(side_effect=[DOC, None, None]))
        keep = AsyncMock(return_value=(PICTURE, path))
        retain = AsyncMock(return_value=[path])

        class _PictureSession(_Session):
            async def __aenter__(self) -> MagicMock:
                return db

        with (
            patch.object(rag_tasks, "get_worker_db_context", _PictureSession),
            patch(f"{SERVICE}.get_file_storage", return_value=storage),
            patch(f"{SERVICE}.document_picture_repo.keep", keep),
            patch(f"{SERVICE}.document_picture_repo.retain", retain),
            patch(
                "app.services.file_storage.delete_files_best_effort", new_callable=AsyncMock
            ) as unlink,
        ):
            assert await new_worker.keep(SHA, PNG, "image/png", 1) == str(PICTURE)
            await old_worker.retain({"digest-from-old-parser"})
            assert await old_worker.keep(SHA, PNG, "image/png", 1) is None

        storage.save_at.assert_awaited_once_with(path, PNG)
        retain.assert_not_awaited()
        unlink.assert_not_awaited()
        for call, attempt in zip(db.scalar.await_args_list, [2, 1, 1], strict=True):
            query = call.args[0].compile(dialect=postgresql.dialect())
            assert "rag_documents.ingestion_attempt =" in str(query)
            assert query.params["ingestion_attempt_1"] == attempt
            assert str(query).endswith("FOR NO KEY UPDATE")


def _ctx(
    *, organization_id: uuid.UUID | None = ORG, collections: list[str] | None = None, retry: int = 0
) -> RunContext[AgentDeps]:
    return RunContext(
        deps=AgentDeps(
            kb_collection_names=["handbook"] if collections is None else collections,
            kb_vector_scopes={"handbook": VectorScope(tenant=ORG, knowledge_base_id=KB)},
            organization_id=organization_id,
        ),
        model=TestModel(),
        usage=RunUsage(),
        retry=retry,
        max_retries=1,
    )


def _found(mime_type: str, *, page: int = 1, size: int = 3) -> AgentPicture:
    return AgentPicture(
        storage_path="rag/pictures/doc/sha",
        size=size,
        mime_type=mime_type,
        document=_doc(),
        page=page,
    )


def _view_picture() -> Any:
    return build_knowledge_toolset(default_top_k=5).tools["view_picture"].function


class _Db:
    async def __aenter__(self) -> MagicMock:
        return MagicMock()

    async def __aexit__(self, *args: object) -> None:
        return None


class TestTheViewPictureTool:
    async def test_the_model_sees_the_picture_and_the_chat_gets_its_link(self) -> None:
        found = AsyncMock(return_value=_found("image/png", page=4))
        stored = AsyncMock(
            return_value=StoredMedia(
                filename="x_picture.png", url="/api/v1/generated/x_picture.png", workspace_path=None
            )
        )
        with (
            patch(f"{TOOLSET}.get_db_context", _Db),
            patch(f"{TOOLSET}.RAGDocumentService", return_value=MagicMock(picture_for_agent=found)),
            patch(f"{TOOLSET}.admit", AsyncMock(return_value=MediaSlot(None, None))),
            patch(f"{TOOLSET}.store_generated", stored),
            patch(f"{TOOLSET}.get_file_storage", return_value=_storage()),
        ):
            answer = await _view_picture()(_ctx(), f" {PICTURE} ")

        assert isinstance(answer, ToolReturn)
        assert answer.content == [BinaryContent(data=b"png", media_type="image/png")]
        assert json.loads(answer.return_value) == {
            "kind": "document_picture",
            "picture_id": str(PICTURE),
            "document": "manual.pdf",
            "page": 4,
            "filename": "x_picture.png",
            "url": "/api/v1/generated/x_picture.png",
        }
        assert found.await_args.args == (str(PICTURE),)
        assert found.await_args.kwargs["collection_names"] == ["handbook"]
        assert stored.await_args.kwargs["filename"] == "picture.png"

    @pytest.mark.security
    async def test_a_picture_out_of_reach_asks_for_one_from_a_result(self) -> None:
        missing = AsyncMock(side_effect=NotFoundError(message="Picture not found"))
        with (
            patch(f"{TOOLSET}.get_db_context", _Db),
            patch(
                f"{TOOLSET}.RAGDocumentService", return_value=MagicMock(picture_for_agent=missing)
            ),
            pytest.raises(ModelRetry, match="image_description"),
        ):
            await _view_picture()(_ctx(), "nope")

    @pytest.mark.parametrize("ctx", [_ctx(organization_id=None), _ctx(collections=[])])
    async def test_without_an_organization_or_a_collection_nothing_is_opened(
        self, ctx: RunContext[AgentDeps]
    ) -> None:
        answer = await _view_picture()(ctx, str(PICTURE))

        assert answer == "No organization context is available, so no picture can be opened."

    async def test_a_format_the_chat_cannot_draw_is_said_not_shown(self) -> None:
        found = AsyncMock(return_value=_found("image/tiff"))
        with (
            patch(f"{TOOLSET}.get_db_context", _Db),
            patch(f"{TOOLSET}.RAGDocumentService", return_value=MagicMock(picture_for_agent=found)),
        ):
            answer = await _view_picture()(_ctx(), str(PICTURE))

        assert answer == "The picture is stored as image/tiff, which cannot be shown."

    async def test_a_full_media_quota_is_the_answer(self) -> None:
        found = AsyncMock(return_value=_found("image/png"))
        with (
            patch(f"{TOOLSET}.get_db_context", _Db),
            patch(f"{TOOLSET}.RAGDocumentService", return_value=MagicMock(picture_for_agent=found)),
            patch(f"{TOOLSET}.admit", AsyncMock(return_value="Not shown: quota")),
        ):
            assert await _view_picture()(_ctx(), str(PICTURE)) == "Not shown: quota"

    async def test_a_picture_too_large_to_open_is_not_read(self) -> None:
        found = AsyncMock(return_value=_found("image/png", size=MAX_PICTURE_BYTES + 1))
        storage = _storage()
        with (
            patch(f"{TOOLSET}.get_db_context", _Db),
            patch(f"{TOOLSET}.RAGDocumentService", return_value=MagicMock(picture_for_agent=found)),
            patch(f"{TOOLSET}.get_file_storage", return_value=storage),
        ):
            answer = await _view_picture()(_ctx(), str(PICTURE))

        assert answer.startswith("Not shown: the picture is 10 MiB")
        storage.load.assert_not_awaited()

    async def test_a_picture_is_reserved_against_the_quota_before_it_is_read(self) -> None:
        found = AsyncMock(return_value=_found("image/png", size=1234))
        storage = _storage()
        admitted = AsyncMock(return_value="Not shown: quota")
        with (
            patch(f"{TOOLSET}.get_db_context", _Db),
            patch(f"{TOOLSET}.RAGDocumentService", return_value=MagicMock(picture_for_agent=found)),
            patch(f"{TOOLSET}.admit", admitted),
            patch(f"{TOOLSET}.get_file_storage", return_value=storage),
        ):
            assert await _view_picture()(_ctx(), str(PICTURE)) == "Not shown: quota"

        assert admitted.await_args.kwargs["estimate_bytes"] == 1234
        storage.load.assert_not_awaited()


@pytest.mark.security
async def test_one_answer_opens_at_most_its_share_of_pictures_however_many_it_asks_for() -> None:
    """Calls across responses and within one count in the model's order, whichever runs first."""
    asked = PICTURES_PER_RUN + 3

    batches = [range(6), range(6, asked)]

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        turn = sum(isinstance(message, ModelResponse) for message in messages)
        if turn == len(batches):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(
            parts=[
                TextPart("Opening them."),
                *(
                    ToolCallPart("view_picture", {"picture_id": str(PICTURE)}, tool_call_id=f"c{n}")
                    for n in batches[turn]
                ),
            ]
        )

    stored = AsyncMock(
        return_value=StoredMedia(
            filename="p.png", url="/api/v1/generated/p.png", workspace_path=None
        )
    )
    storage = _storage()
    agent = Agent(
        FunctionModel(respond),
        deps_type=AgentDeps,
        toolsets=[build_knowledge_toolset(default_top_k=5)],
    )
    with (
        patch(f"{TOOLSET}.get_db_context", _Db),
        patch(
            f"{TOOLSET}.RAGDocumentService",
            return_value=MagicMock(picture_for_agent=AsyncMock(return_value=_found("image/png"))),
        ),
        patch(f"{TOOLSET}.admit", AsyncMock(return_value=MediaSlot(None, None))),
        patch(f"{TOOLSET}.store_generated", stored),
        patch(f"{TOOLSET}.get_file_storage", return_value=storage),
    ):
        result = await agent.run("show me", deps=_ctx().deps)

    returns = {
        part.tool_call_id: part.content
        for message in result.all_messages()
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    }
    refused = [call for call, content in returns.items() if str(content).startswith("Not shown")]
    assert refused == [f"c{n}" for n in range(PICTURES_PER_RUN, asked)]
    assert storage.load.await_count == PICTURES_PER_RUN


DESCRIPTION_KEY = DescriptionKey(model="openai:gpt-4o", settings_hash="b" * 64)


class TestTheDescriptionCacheIsFencedByAttempt:
    """A superseded worker must not prune answers a retry kept under another key."""

    @pytest.mark.parametrize("current", [True, False])
    async def test_only_the_current_attempt_writes_or_prunes(self, current: bool) -> None:
        db = MagicMock(scalar=AsyncMock(return_value=DOC if current else None))
        put = AsyncMock()
        retain = AsyncMock()

        with (
            patch(f"{SERVICE}.image_description_repo.put_many", put),
            patch(f"{SERVICE}.image_description_repo.retain", retain),
        ):
            await RAGDocumentService(db).remember_image_descriptions(
                str(DOC), DESCRIPTION_KEY, {"x": "T"}, ["x"], attempt=1
            )

        query = db.scalar.await_args.args[0].compile(dialect=postgresql.dialect())
        assert "rag_documents.ingestion_attempt =" in str(query)
        assert query.params["ingestion_attempt_1"] == 1
        assert put.await_count == retain.await_count == (1 if current else 0)

    async def test_an_old_worker_leaves_the_retrys_answers(self) -> None:
        """Attempt 2 saves under a new prompt; attempt 1 then finishes and is refused."""
        db = MagicMock(scalar=AsyncMock(side_effect=[DOC, None]))
        put = AsyncMock()
        retain = AsyncMock()

        class _CacheSession(_Session):
            async def __aenter__(self) -> MagicMock:
                return db

        old_key = DescriptionKey(model="openai:gpt-4o", settings_hash="c" * 64)
        with (
            patch.object(rag_tasks, "get_worker_db_context", _CacheSession),
            patch(f"{SERVICE}.image_description_repo.put_many", put),
            patch(f"{SERVICE}.image_description_repo.retain", retain),
        ):
            await rag_tasks._DocumentDescriptionCache(str(DOC), 2).save(
                DESCRIPTION_KEY, {"x": "new"}, ["x"]
            )
            await rag_tasks._DocumentDescriptionCache(str(DOC), 1).save(
                old_key, {"x": "old"}, ["x"]
            )

        assert put.await_count == 1
        assert put.await_args.kwargs["settings_hash"] == DESCRIPTION_KEY.settings_hash
        assert retain.await_count == 1
        assert retain.await_args.kwargs["settings_hash"] == DESCRIPTION_KEY.settings_hash
        attempts = [
            call.args[0].compile(dialect=postgresql.dialect()).params["ingestion_attempt_1"]
            for call in db.scalar.await_args_list
        ]
        assert attempts == [2, 1]
