"""Kept picture descriptions: what the processor, the describer and the worker do with them."""

import hashlib
import logging
import uuid
from collections.abc import Collection, Mapping
from types import TracebackType
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.models.test import TestModel
from sqlalchemy.exc import IntegrityError, OperationalError

from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor
from app.services.rag.image_describer import (
    BaseImageDescriber,
    DescriptionKey,
    ImageDescriptionFailed,
    ImageModelUnusable,
    PydanticAIImageDescriber,
)
from app.services.rag.models import (
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    PictureFailures,
)
from app.services.rag_document import RAGDocumentService
from app.worker.tasks import rag_tasks
from tests.rag_processing import process

pytestmark = pytest.mark.anyio

SECRET = "sk-secret-provider-text"
_BUSY = ImageDescriptionFailed(details={"kind": "temporary"})

KEY = DescriptionKey(model="openai:gpt-4o", settings_hash="a" * 64)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Describer(BaseImageDescriber):
    """Answers per distinct call: an exception is raised, a string is returned."""

    def __init__(self, *script: str | BaseException, key: DescriptionKey | None = KEY) -> None:
        self.script = list(script)
        self.calls = 0
        self._key = key

    @property
    def cache_key(self) -> DescriptionKey | None:
        return self._key

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        answer = self.script[self.calls]
        self.calls += 1
        if isinstance(answer, BaseException):
            raise answer
        return answer


class _Cache:
    def __init__(self, kept: Mapping[str, str] | None = None) -> None:
        self.kept = dict(kept or {})
        self.loads: list[tuple[DescriptionKey, set[str]]] = []
        self.saves: list[tuple[DescriptionKey, dict[str, str], set[str]]] = []

    async def load(self, key: DescriptionKey, digests: Collection[str]) -> dict[str, str]:
        self.loads.append((key, set(digests)))
        return {sha: text for sha, text in self.kept.items() if sha in digests}

    async def save(
        self, key: DescriptionKey, found: Mapping[str, str], current: Collection[str]
    ) -> None:
        self.saves.append((key, dict(found), set(current)))


def _document(*pictures: bytes) -> Document:
    tokens = "".join(
        f"\n\n<!-- agenticos:picture {n:08d}-0000-0000-0000-000000000000 -->"
        for n in range(len(pictures))
    )
    return Document(
        pages=[
            DocumentPage(
                page_num=1,
                content="Text of the page." + tokens,
                images=[
                    DocumentImage(
                        image_id=f"{n:08d}-0000-0000-0000-000000000000",
                        page_num=1,
                        image_bytes=data,
                    )
                    for n, data in enumerate(pictures)
                ],
            )
        ],
        metadata=DocumentMetadata(filename="a.pdf", filetype="pdf", filesize=1),
    )


async def _place(
    document: Document, describer: BaseImageDescriber, cache: _Cache | None
) -> Document:
    return await process(
        DocumentProcessor(RAGSettings(), describer, description_cache=cache), document
    )


def _tag(text: str) -> str:
    return f"<image_description>{text}</image_description>"


class TestWhatTheProcessorAsksTheCache:
    async def test_a_kept_description_is_used_without_asking_the_model(self) -> None:
        cache = _Cache({_sha(b"a"): "Kept."})
        describer = _Describer()

        document = await _place(_document(b"a"), describer, cache)

        assert describer.calls == 0
        assert document.pages[0].content == f"Text of the page.\n\n{_tag('Kept.')}"
        assert document.picture_outcome is not None
        assert (document.picture_outcome.failed, document.picture_outcome.total) == (0, 1)

    async def test_a_miss_asks_the_model_and_keeps_the_answer_at_once(self) -> None:
        cache = _Cache()
        describer = _Describer("Fresh.")

        document = await _place(_document(b"a"), describer, cache)

        assert describer.calls == 1
        assert document.pages[0].content == f"Text of the page.\n\n{_tag('Fresh.')}"
        assert cache.saves[0] == (KEY, {_sha(b"a"): "Fresh."}, {_sha(b"a")})

    async def test_each_answer_is_kept_before_the_next_picture_is_asked_about(self) -> None:
        cache = _Cache()
        seen: list[int] = []

        class _Watching(_Describer):
            async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
                seen.append(len(cache.saves))
                return await super().describe(image_bytes, mime_type)

        await _place(_document(b"a", b"b"), _Watching("One.", "Two."), cache)

        assert seen == [0, 1]

    async def test_only_the_pictures_not_kept_reach_the_model(self) -> None:
        cache = _Cache({_sha(b"a"): "Kept."})
        describer = _Describer("Fresh.")

        document = await _place(_document(b"a", b"b"), describer, cache)

        assert describer.calls == 1
        assert _tag("Kept.") in document.pages[0].content
        assert _tag("Fresh.") in document.pages[0].content
        assert cache.loads == [(KEY, {_sha(b"a"), _sha(b"b")})]
        assert cache.saves[0][1] == {_sha(b"b"): "Fresh."}

    async def test_a_picture_asked_with_its_alt_text_is_another_question(self) -> None:
        # The hint goes into the prompt, so an answer kept for the bare picture, or
        # for other alternative text, is not this one's.
        document = _document(b"a", b"a")
        first, second = document.pages[0].images
        first.alt_text, second.alt_text = "Pump wiring", "Valve wiring"
        cache = _Cache({_sha(b"a"): "Bare."})
        describer = _Describer("Pump.", "Valve.")

        placed = await _place(document, describer, cache)

        assert describer.calls == 2
        assert _tag("Pump.") in placed.pages[0].content
        assert _tag("Valve.") in placed.pages[0].content
        assert "Bare." not in placed.pages[0].content
        pump, valve = (
            hashlib.sha256(f"{_sha(b'a')}\n{alt}".encode()).hexdigest()
            for alt in ("Pump wiring", "Valve wiring")
        )
        assert cache.loads == [(KEY, {pump, valve})]
        assert [found for _, found, _ in cache.saves[:2]] == [{pump: "Pump."}, {valve: "Valve."}]
        assert {image.sha256 for image in placed.pages[0].images} == {_sha(b"a")}

    async def test_a_picture_is_tried_three_times_before_it_is_left_out(self) -> None:
        cache = _Cache()
        describer = _Describer(
            _BUSY,
            _BUSY,
            _BUSY,
            "Second.",
        )

        document = await _place(_document(b"a", b"b"), describer, cache)

        assert describer.calls == 4
        assert document.pages[0].content == f"Text of the page.\n\n{_tag('Second.')}"
        assert [found for _, found, _ in cache.saves if found] == [{_sha(b"b"): "Second."}]
        assert document.picture_outcome is not None
        assert (document.picture_outcome.failed, document.picture_outcome.total) == (1, 2)

    async def test_a_rejected_picture_is_not_asked_about_again(self) -> None:
        cache = _Cache()
        describer = _Describer(ImageDescriptionFailed(details={"kind": "rejected"}), "Second.")

        document = await _place(_document(b"a", b"b"), describer, cache)

        assert describer.calls == 2
        assert document.pages[0].content == f"Text of the page.\n\n{_tag('Second.')}"

    async def test_an_empty_answer_is_neither_retried_nor_kept(self) -> None:
        cache = _Cache()
        describer = _Describer("")

        await _place(_document(b"a"), describer, cache)

        assert describer.calls == 1
        assert [found for _, found, _ in cache.saves if found] == []

    async def test_an_empty_answer_alongside_a_failure_is_already_answered(self) -> None:
        cache = _Cache()
        pictures = (b"a", b"b", b"c")
        first = await _place(
            _document(*pictures), _Describer("Kept", "", ImageDescriptionFailed()), cache
        )
        assert first.picture_outcome and first.picture_outcome.failed == 1
        for _, found, _ in cache.saves:
            cache.kept.update(found)
        assert cache.kept == {_sha(b"a"): "Kept", _sha(b"b"): ""}
        model = _Describer("Recovered")
        processor = DocumentProcessor(RAGSettings(), model, description_cache=cache)
        processor.retry_failures = PictureFailures(failed=1, total=3)
        retried = await process(processor, _document(*pictures))
        assert model.calls == 1
        assert retried.picture_outcome and retried.picture_outcome.failed == 0
        assert _tag("Recovered") in retried.pages[0].content

    async def test_a_retry_that_succeeds_is_kept(self) -> None:
        cache = _Cache()

        document = await _place(_document(b"a"), _Describer(_BUSY, "Late."), cache)

        assert _tag("Late.") in document.pages[0].content
        assert cache.saves[0][1] == {_sha(b"a"): "Late."}

    async def test_what_the_page_no_longer_holds_is_dropped_from_the_cache(self) -> None:
        """`current` is every picture left after the small ones went, kept or not."""
        cache = _Cache()

        await _place(_document(b"a", b"a", b"b"), _Describer("One.", "Two."), cache)

        assert cache.saves[-1] == (KEY, {}, {_sha(b"a"), _sha(b"b")})

    async def test_an_answer_reached_before_a_refusal_is_still_kept(self) -> None:
        cache = _Cache()
        describer = _Describer("One.", ImageModelUnusable())

        with pytest.raises(ImageModelUnusable):
            await _place(_document(b"a", b"b"), describer, cache)

        assert cache.saves[0] == (KEY, {_sha(b"a"): "One."}, {_sha(b"a"), _sha(b"b")})

    async def test_without_a_cache_nothing_is_asked_or_kept(self) -> None:
        describer = _Describer("One.")

        document = await _place(_document(b"a"), describer, None)

        assert describer.calls == 1
        assert _tag("One.") in document.pages[0].content

    async def test_a_describer_that_files_nothing_never_touches_the_cache(self) -> None:
        cache = _Cache({_sha(b"a"): "Kept."})
        describer = _Describer("Fresh.", key=None)

        document = await _place(_document(b"a"), describer, cache)

        assert describer.calls == 1
        assert _tag("Fresh.") in document.pages[0].content
        assert cache.loads == [] and cache.saves == []

    async def test_a_document_with_no_pictures_does_not_touch_the_cache(self) -> None:
        cache = _Cache()

        await _place(_document(), _Describer(), cache)

        assert cache.loads == [] and cache.saves == []


class TestTheKeyADescriberFilesItsAnswersUnder:
    @staticmethod
    def _key(
        *, prompt: str = "Describe.", model_settings: Any = None, model: Any = None
    ) -> DescriptionKey:
        describer = PydanticAIImageDescriber(
            model=model or TestModel(), prompt=prompt, model_settings=model_settings
        )
        key = describer.cache_key
        assert key is not None
        return key

    def test_it_names_the_provider_and_the_model(self) -> None:
        key = self._key()

        assert key.model == "test:test"
        assert len(key.settings_hash) == 64
        int(key.settings_hash, 16)

    def test_the_same_instructions_give_the_same_key(self) -> None:
        assert self._key(model_settings={"temperature": 0.2}) == self._key(
            model_settings={"temperature": 0.2}
        )

    @pytest.mark.parametrize(
        "other",
        [
            {"prompt": "Describe it differently."},
            {"model_settings": {"temperature": 0.9}},
            {"model": TestModel(model_name="other")},
        ],
        ids=["prompt", "settings", "model"],
    )
    def test_a_changed_prompt_setting_or_model_gives_another_key(
        self, other: dict[str, Any]
    ) -> None:
        assert self._key(**other) != self._key()

    def test_one_model_name_at_another_endpoint_gives_another_key(self) -> None:
        """Two endpoints can serve different models under one name."""
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        def at(base_url: str) -> DescriptionKey:
            provider = OpenAIProvider(base_url=base_url, api_key="unused")
            return self._key(model=OpenAIChatModel("vision", provider=provider))

        first, moved = at("https://one.example/v1"), at("https://two.example/v1")

        assert first.model == moved.model
        assert first.settings_hash != moved.settings_hash
        assert at("https://one.example/v1") == first

    def test_the_key_does_not_carry_the_prompt(self) -> None:
        key = self._key(prompt=SECRET)

        assert SECRET not in f"{key.model}{key.settings_hash}"

    def test_a_describer_that_files_nothing_says_so(self) -> None:
        class _Plain(BaseImageDescriber):
            async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
                return ""

        assert _Plain().cache_key is None


class TestTheServiceKeepsDescriptionsForOneDocument:
    async def test_reading_asks_for_the_document_model_and_settings(self, monkeypatch) -> None:
        get_many = AsyncMock(return_value={"x" * 64: "Kept."})
        monkeypatch.setattr("app.services.rag_document.image_description_repo.get_many", get_many)
        db = MagicMock()
        document_id = uuid.uuid4()

        kept = await RAGDocumentService(db).cached_image_descriptions(
            str(document_id), KEY, ["x" * 64]
        )

        assert kept == {"x" * 64: "Kept."}
        get_many.assert_awaited_once_with(
            db,
            rag_document_id=document_id,
            model=KEY.model,
            settings_hash=KEY.settings_hash,
            digests=["x" * 64],
        )

    async def test_keeping_writes_and_then_retains_in_one_transaction(self, monkeypatch) -> None:
        calls: list[str] = []
        put_many = AsyncMock(side_effect=lambda *a, **k: calls.append("put"))
        retain = AsyncMock(side_effect=lambda *a, **k: calls.append("retain"))
        monkeypatch.setattr("app.services.rag_document.image_description_repo.put_many", put_many)
        monkeypatch.setattr("app.services.rag_document.image_description_repo.retain", retain)
        db = MagicMock()
        document_id = uuid.uuid4()

        await RAGDocumentService(db).remember_image_descriptions(
            str(document_id), KEY, {"x" * 64: "Kept."}, ["x" * 64, "y" * 64]
        )

        assert calls == ["put", "retain"]
        put_many.assert_awaited_once_with(
            db,
            rag_document_id=document_id,
            model=KEY.model,
            settings_hash=KEY.settings_hash,
            found={"x" * 64: "Kept."},
        )
        retain.assert_awaited_once_with(
            db,
            rag_document_id=document_id,
            model=KEY.model,
            settings_hash=KEY.settings_hash,
            digests=["x" * 64, "y" * 64],
        )


class _Session:
    """A worker session whose commit on exit can fail, as the real one does."""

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


def _foreign_key_violation() -> IntegrityError:
    return IntegrityError("INSERT ...", {}, Exception(f"violates foreign key {SECRET}"))


class TestTheWorkersCacheForOneDocument:
    DOCUMENT = str(uuid.uuid4())

    async def test_loading_reads_through_the_service(self) -> None:
        documents = MagicMock(cached_image_descriptions=AsyncMock(return_value={"x": "Kept."}))
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        ):
            kept = await rag_tasks._DocumentDescriptionCache(self.DOCUMENT).load(KEY, ["x"])

        assert kept == {"x": "Kept."}
        documents.cached_image_descriptions.assert_awaited_once_with(self.DOCUMENT, KEY, ["x"])

    async def test_saving_writes_through_the_service(self) -> None:
        documents = MagicMock(remember_image_descriptions=AsyncMock())
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        ):
            await rag_tasks._DocumentDescriptionCache(self.DOCUMENT).save(KEY, {"x": "T"}, ["x"])

        documents.remember_image_descriptions.assert_awaited_once_with(
            self.DOCUMENT, KEY, {"x": "T"}, ["x"], attempt=None
        )

    @pytest.mark.parametrize("where", ["write", "commit"])
    async def test_a_document_deleted_mid_parse_is_logged_and_the_parse_goes_on(
        self, where: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The session commits on exit, so the violation can surface there: the
        catch has to sit outside the `async with`, not in it."""
        violation = _foreign_key_violation()
        documents = MagicMock(
            remember_image_descriptions=AsyncMock(
                side_effect=violation if where == "write" else None
            )
        )
        session = _Session(violation if where == "commit" else None)
        with (
            patch.object(rag_tasks, "get_worker_db_context", lambda: session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            caplog.at_level(logging.INFO, logger="app.worker.tasks.rag_tasks"),
        ):
            await rag_tasks._DocumentDescriptionCache(self.DOCUMENT).save(KEY, {"x": "T"}, ["x"])

        assert any(self.DOCUMENT in r.getMessage() for r in caplog.records)
        assert SECRET not in caplog.text
        assert all(r.exc_info is None for r in caplog.records)

    async def test_any_other_failure_is_not_swallowed(self) -> None:
        documents = MagicMock(remember_image_descriptions=AsyncMock(side_effect=RuntimeError("x")))
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            pytest.raises(RuntimeError),
        ):
            await rag_tasks._DocumentDescriptionCache(self.DOCUMENT).save(KEY, {"x": "T"}, ["x"])

    async def test_a_database_failure_on_save_never_changes_the_outcome(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The cache only saves cost: a failed write must not turn a refusal into a retry."""
        documents = MagicMock(
            remember_image_descriptions=AsyncMock(
                side_effect=OperationalError("INSERT ...", {}, Exception(SECRET))
            )
        )
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            caplog.at_level(logging.INFO, logger="app.worker.tasks.rag_tasks"),
        ):
            await rag_tasks._DocumentDescriptionCache(self.DOCUMENT).save(KEY, {"x": "T"}, ["x"])

        assert "OperationalError" in caplog.text
        assert SECRET not in caplog.text

    async def test_a_database_failure_on_load_describes_every_picture(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        documents = MagicMock(
            cached_image_descriptions=AsyncMock(
                side_effect=OperationalError("SELECT ...", {}, Exception(SECRET))
            )
        )
        with (
            patch.object(rag_tasks, "get_worker_db_context", _Session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            caplog.at_level(logging.INFO, logger="app.worker.tasks.rag_tasks"),
        ):
            kept = await rag_tasks._DocumentDescriptionCache(self.DOCUMENT).load(KEY, ["x"])

        assert kept == {}
        assert SECRET not in caplog.text
