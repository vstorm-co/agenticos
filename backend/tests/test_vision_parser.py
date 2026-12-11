"""The `openai_vision` document parser: pages drawn here, read by a vision model (#3986).

The server is an `httpx.MockTransport`, so every test sees the exact request a real
vLLM or Ollama would get, and every refusal is checked for what it must never say:
the server's body, its address or the key.
"""

import base64
import io
import json
import math
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import anyio
import httpx
import pymupdf
import pytest
from PIL import Image, ImageSequence

from app.services.rag import parser_errors, vision
from app.services.rag.parser_errors import ParserEndpoint, ParserRefused, ParserUnavailable
from app.services.rag.vision import (
    DEFAULT_PROMPT,
    VisionOptions,
    VisionParser,
    _answer_text,
    _first,
    probe,
)

pytestmark = pytest.mark.anyio

_BASE = "http://vlm.test/v1"
_KEY = "vlm-secret-key"
_ENDPOINT = ParserEndpoint(connection_id=None, base_url=_BASE, api_key=_KEY, model="dots.ocr")


def _answer(text: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def _pdf(path: Path, pages: int) -> Path:
    with pymupdf.open() as doc:
        for number in range(1, pages + 1):
            page = doc.new_page(width=200, height=300)
            page.insert_text((20, 40), f"page {number}")
        doc.save(path)
    return path


def _picture(path: Path, size: tuple[int, int] = (40, 30), frames: int = 1) -> Path:
    images = [Image.new("RGB", size, (index * 60, 0, 0)) for index in range(frames)]
    if frames == 1:
        images[0].save(path)
    else:
        images[0].save(path, save_all=True, append_images=images[1:])
    return path


def _client(handle: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def _parser(client: httpx.AsyncClient, **options: Any) -> VisionParser:
    return VisionParser(_ENDPOINT, VisionOptions(**options), client=client)


def _sent_image(request: httpx.Request) -> Image.Image:
    body = json.loads(request.content)
    url = body["messages"][0]["content"][0]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))


class TestReadingADocument:
    async def test_each_pdf_page_is_drawn_and_read_in_order(self, tmp_path: Path) -> None:
        seen: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_answer("```markdown\n# A page\n```"))

        async with _client(handle) as client:
            document = await _parser(client).parse(_pdf(tmp_path / "paper.pdf", 2))

        assert [page.page_num for page in document.pages] == [1, 2]
        assert [page.content for page in document.pages] == ["# A page", "# A page"]
        assert document.pages[0].page_size == (200.0, 300.0)
        request = seen[0]
        assert str(request.url) == f"{_BASE}/chat/completions"
        assert request.headers["authorization"] == f"Bearer {_KEY}"
        body = json.loads(request.content)
        assert body["model"] == "dots.ocr"
        assert body["temperature"] == 0
        assert body["messages"][0]["content"][1] == {"type": "text", "text": DEFAULT_PROMPT}
        assert _sent_image(request).format == "PNG"

    async def test_the_collections_prompt_and_page_limit_are_used(self, tmp_path: Path) -> None:
        prompts: list[str] = []

        def handle(request: httpx.Request) -> httpx.Response:
            prompts.append(json.loads(request.content)["messages"][0]["content"][1]["text"])
            return httpx.Response(200, json=_answer("text"))

        async with _client(handle) as client:
            document = await _parser(client, prompt="Only tables.", max_pages=2).parse(
                _pdf(tmp_path / "long.pdf", 5)
            )

        assert len(document.pages) == 2
        assert prompts == ["Only tables.", "Only tables."]

    async def test_a_picture_is_one_page_and_a_tiff_one_per_frame(self, tmp_path: Path) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=_answer("seen"))

        async with _client(handle) as client:
            single = await _parser(client).parse(_picture(tmp_path / "scan.png"))
            framed = await _parser(client).parse(_picture(tmp_path / "fax.tiff", frames=3))
            capped = await _parser(client, max_pages=2).parse(
                _picture(tmp_path / "fax2.tiff", frames=3)
            )

        assert [page.page_num for page in single.pages] == [1]
        assert [page.page_num for page in framed.pages] == [1, 2, 3]
        assert len(capped.pages) == 2

    def test_frames_past_the_page_limit_are_never_decoded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A long scanned TIFF with `max_pages=1` reads one frame, not all of them."""
        real = ImageSequence.Iterator
        reached: list[int] = []

        def counting(picture: Image.Image) -> Iterator[Image.Image]:
            for frame in real(picture):
                reached.append(frame.tell())
                yield frame

        monkeypatch.setattr(ImageSequence, "Iterator", counting)
        data = _picture(tmp_path / "long.tiff", frames=5).read_bytes()

        assert len(vision._png(data, 1, math.inf)) == 1
        assert reached == [0]

    def test_a_transparent_background_is_sent_white(self) -> None:
        """Codex on #3991: black text on transparent black was sent as a black page."""
        picture = Image.new("RGBA", (4, 1), (0, 0, 0, 0))
        picture.putpixel((0, 0), (0, 0, 0, 255))
        buffer = io.BytesIO()
        picture.save(buffer, format="PNG")

        (page,) = vision._png(buffer.getvalue(), 1, math.inf)

        sent = Image.open(io.BytesIO(page))
        assert sent.getpixel((0, 0)) == (0, 0, 0)
        assert sent.getpixel((3, 0)) == (255, 255, 255)

    async def test_a_huge_picture_is_sent_smaller(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(vision, "MAX_PAGE_PIXELS", 100)
        sizes: list[tuple[int, int]] = []

        def handle(request: httpx.Request) -> httpx.Response:
            sizes.append(_sent_image(request).size)
            return httpx.Response(200, json=_answer("small"))

        async with _client(handle) as client:
            await _parser(client).parse(_picture(tmp_path / "big.png", size=(40, 40)))

        assert sizes == [(10, 10)]

    async def test_a_picture_too_large_to_decode_is_refused_before_decoding(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(vision, "MAX_SOURCE_PIXELS", 1_000)
        async with _client(lambda request: pytest.fail("no call")) as client:
            with pytest.raises(ParserRefused, match="Page 1 is 40 by 40 pixels"):
                await _parser(client).parse(_picture(tmp_path / "bomb.png", size=(40, 40)))

    def test_frames_are_bounded_in_all_and_by_the_deadline(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Codex on #3991: each frame within its own limit still adds up, and a
        long picture is decoded within the document's deadline."""
        data = _picture(tmp_path / "long.tiff", frames=5, size=(10, 10)).read_bytes()
        monkeypatch.setattr(vision, "MAX_SOURCE_PIXELS_TOTAL", 250)

        with pytest.raises(ParserRefused, match="first 3 pages are more pixels in all"):
            vision._png(data, 5, math.inf)

        monkeypatch.setattr(vision, "MAX_SOURCE_PIXELS_TOTAL", 10_000)
        with pytest.raises(ParserUnavailable, match="in time"):
            vision._png(data, 5, 0.0)

    async def test_an_office_document_is_read_through_a_pdf(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def convert(source: Path, out: Path, *, timeout_seconds: float) -> Path:
            assert source.suffix == ".docx" and timeout_seconds > 0
            return _pdf(out / "converted.pdf", 1)

        monkeypatch.setattr(vision, "convert_to_pdf", convert)
        memo = tmp_path / "memo.docx"
        memo.write_bytes(b"PK office bytes")

        async with _client(lambda request: httpx.Response(200, json=_answer("memo"))) as client:
            document = await _parser(client).parse(memo)

        assert [page.content for page in document.pages] == ["memo"]

    @pytest.mark.parametrize(
        ("raised", "expected"),
        [
            (vision.OfficeConversionTimeout("slow"), ParserUnavailable),
            (vision.OfficeConversionError("broken"), ParserRefused),
        ],
    )
    async def test_an_office_document_that_will_not_convert(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raised: Exception, expected: type
    ) -> None:
        async def convert(source: Path, out: Path, *, timeout_seconds: float) -> Path:
            raise raised

        monkeypatch.setattr(vision, "convert_to_pdf", convert)
        memo = tmp_path / "memo.docx"
        memo.write_bytes(b"PK office bytes")
        async with _client(lambda request: httpx.Response(200)) as client:
            with pytest.raises(expected):
                await _parser(client).parse(memo)

    async def test_a_format_it_cannot_draw_is_refused_before_any_call(self, tmp_path: Path) -> None:
        async with _client(lambda request: pytest.fail("no call")) as client:
            with pytest.raises(ValueError, match="not supported"):
                await _parser(client).parse(tmp_path / "sheet.xlsx")

    def test_a_connection_without_a_model_cannot_build_one(self) -> None:
        with pytest.raises(ValueError, match="model"):
            VisionParser(
                ParserEndpoint(connection_id=None, base_url=_BASE, model=None), VisionOptions()
            )

    async def test_without_a_client_it_opens_its_own(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=_answer("own")))
        real = httpx.AsyncClient
        monkeypatch.setattr(
            vision.httpx, "AsyncClient", lambda **kwargs: real(transport=transport, **kwargs)
        )

        document = await VisionParser(_ENDPOINT, VisionOptions()).parse(
            _pdf(tmp_path / "one.pdf", 1)
        )

        assert document.pages[0].content == "own"


class TestWhenTheModelWillNotRead:
    @pytest.mark.parametrize(
        ("status", "api_key", "expected", "says"),
        [
            (401, _KEY, ParserRefused, "refused the connection's key"),
            (403, None, ParserRefused, "needs a key"),
            (404, _KEY, ParserRefused, "does not serve the connection's model"),
            (429, _KEY, ParserUnavailable, "busy or failing"),
            (503, _KEY, ParserUnavailable, "busy or failing"),
            (422, _KEY, ParserRefused, "refused page 1 (HTTP 422)"),
        ],
    )
    async def test_each_status_is_a_refusal_or_an_outage(
        self, tmp_path: Path, status: int, api_key: str | None, expected: type, says: str
    ) -> None:
        endpoint = ParserEndpoint(
            connection_id=None, base_url=_BASE, api_key=api_key, model="dots.ocr"
        )

        def handle(request: httpx.Request) -> httpx.Response:
            assert ("authorization" in request.headers) is (api_key is not None)
            return httpx.Response(status, text=f"secret body from {_BASE}")

        async with _client(handle) as client:
            with pytest.raises(expected) as failure:
                await VisionParser(endpoint, VisionOptions(), client=client).parse(
                    _pdf(tmp_path / "doc.pdf", 1)
                )

        message = failure.value.message
        assert says in message
        assert "secret body" not in message and _BASE not in message and _KEY not in message
        assert failure.value.details == {"provider": "openai_vision"}

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(200, text="not json"),
            httpx.Response(200, json={"choices": []}),
        ],
    )
    async def test_an_unreadable_answer_is_an_outage(
        self, tmp_path: Path, response: httpx.Response
    ) -> None:
        async with _client(lambda request: response) as client:
            with pytest.raises(ParserUnavailable, match="page 1 was unreadable"):
                await _parser(client).parse(_pdf(tmp_path / "doc.pdf", 1))

    async def test_a_page_cut_off_at_the_output_limit_is_refused(self, tmp_path: Path) -> None:
        cut = {"choices": [{"message": {"content": "# Half"}, "finish_reason": "length"}]}
        async with _client(lambda request: httpx.Response(200, json=cut)) as client:
            with pytest.raises(ParserRefused, match="stopped page 1 at its output limit"):
                await _parser(client).parse(_pdf(tmp_path / "doc.pdf", 1))

    @pytest.mark.parametrize(
        ("body", "cut"),
        [
            ({"choices": [{"finish_reason": "length"}]}, True),
            ({"choices": [{"finish_reason": "stop"}]}, False),
            ({"choices": []}, False),
            ({"choices": ["text"]}, False),
            (None, False),
        ],
    )
    def test_only_a_length_finish_is_cut_short(self, body: object, cut: bool) -> None:
        assert vision._cut_short(body) is cut

    async def test_a_page_answer_is_bounded_in_size_and_time(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Codex on #3991: httpx times each wait, and a body is held whole otherwise."""
        monkeypatch.setattr(vision, "ANSWER_MAX_BYTES", 8)
        async with _client(lambda request: httpx.Response(200, json=_answer("long"))) as client:
            with pytest.raises(ParserRefused, match="page 1 was too large"):
                await _parser(client).parse(_pdf(tmp_path / "doc.pdf", 1))

        class Trickle(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                while True:
                    await anyio.sleep(0.01)
                    yield b" "

        # Only time stops a trickle: the size bound would race it.
        monkeypatch.setattr(vision, "ANSWER_MAX_BYTES", 1 << 20)
        monkeypatch.setattr(vision, "PAGE_TIMEOUT_SECONDS", 0.1)
        async with _client(lambda request: httpx.Response(200, stream=Trickle())) as client:
            with pytest.raises(ParserUnavailable, match="did not answer page 1 in time"):
                await _parser(client).parse(_pdf(tmp_path / "doc.pdf", 1))

    async def test_a_server_that_cannot_be_reached_is_an_outage(self, tmp_path: Path) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        async with _client(handle) as client:
            with pytest.raises(ParserUnavailable, match="could not be reached"):
                await _parser(client).parse(_pdf(tmp_path / "doc.pdf", 1))

    async def test_a_document_past_its_deadline_is_an_outage(self, tmp_path: Path) -> None:
        async with _client(lambda request: pytest.fail("no call")) as client:
            with pytest.raises(ParserUnavailable, match="in time"):
                await _parser(client, timeout_seconds=0).parse(_pdf(tmp_path / "doc.pdf", 1))

    async def test_a_pdf_that_will_not_open_is_refused(self, tmp_path: Path) -> None:
        broken = tmp_path / "broken.pdf"
        broken.write_bytes(b"not a pdf at all")
        async with _client(lambda request: pytest.fail("no call")) as client:
            with pytest.raises(ParserRefused, match="could not be opened"):
                await _parser(client).parse(broken)

    async def test_a_page_that_will_not_draw_is_refused_by_number(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def draw(path: Path, index: int, dpi: float) -> tuple[bytes, tuple[float, float]]:
            raise RuntimeError("cairo exploded")

        monkeypatch.setattr(vision, "_pdf_page_png", draw)
        async with _client(lambda request: pytest.fail("no call")) as client:
            with pytest.raises(ParserRefused, match="Page 1 could not be drawn"):
                await _parser(client).parse(_pdf(tmp_path / "doc.pdf", 1))

    async def test_a_refused_page_wins_over_a_busy_one(self) -> None:
        """The queue retries an outage; a page the model will never read ends it."""
        with pytest.raises(ParserRefused, match="never"):
            async with vision._pages():
                raise BaseExceptionGroup(
                    "pages", [ParserUnavailable("busy"), ParserRefused("never")]
                )

    async def test_a_busy_page_is_raised_as_itself(self) -> None:
        with pytest.raises(ParserUnavailable, match="busy"):
            async with vision._pages():
                raise BaseExceptionGroup("pages", [ParserUnavailable("busy")])

    async def test_a_bug_is_not_dressed_as_a_parser_answer(self, tmp_path: Path) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            raise RuntimeError("a bug, not a server")

        async with _client(handle) as client:
            with pytest.raises(BaseExceptionGroup) as failure:
                await _parser(client).parse(_picture(tmp_path / "scan.png"))

        assert failure.group_contains(RuntimeError)

    def test_the_first_failure_is_found_inside_nested_groups(self) -> None:
        refused = ParserRefused("deep")
        nested = BaseExceptionGroup("outer", [BaseExceptionGroup("inner", [refused])])

        assert _first(nested) is refused


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (_answer("  plain  "), "plain"),
        (_answer("```\n| a | b |\n```"), "| a | b |"),
        ({"choices": [{"message": {"content": [{"text": "a"}, {"x": 1}, {"text": "b"}]}}]}, "ab"),
        ({"choices": [{"message": {"content": 7}}]}, None),
        ({"choices": [{"message": "text"}]}, None),
        ({"choices": ["text"]}, None),
        ({"choices": "text"}, None),
        (["not", "a", "dict"], None),
    ],
)
def test_the_answer_is_read_from_any_completion_shape(body: object, expected: str | None) -> None:
    assert _answer_text(body) == expected


def test_a_long_answer_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vision, "MAX_ANSWER_CHARS", 3)

    assert _answer_text(_answer("abcdef")) == "abc"


class TestProbe:
    @pytest.mark.parametrize(
        ("response", "api_key", "outcome"),
        [
            (httpx.Response(200, json={"data": [{"id": "dots.ocr"}, "junk"]}), _KEY, "ok"),
            (httpx.Response(200, json={"data": [{"id": "qwen"}]}), _KEY, "model_missing"),
            (httpx.Response(401), _KEY, "key_refused"),
            (httpx.Response(403), None, "key_required"),
            (httpx.Response(404), _KEY, "wrong_server"),
            (httpx.Response(200, text="<html>"), _KEY, "wrong_server"),
            (httpx.Response(200, json={"data": "models"}), _KEY, "wrong_server"),
            (httpx.Response(200, json=["data"]), _KEY, "wrong_server"),
        ],
    )
    async def test_the_outcome_names_what_is_wrong(
        self, response: httpx.Response, api_key: str | None, outcome: str
    ) -> None:
        endpoint = ParserEndpoint(
            connection_id=None, base_url=_BASE, api_key=api_key, model="dots.ocr"
        )

        def handle(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == f"{_BASE}/models"
            return response

        async with _client(handle) as client:
            assert (await probe(endpoint, client=client)).outcome == outcome

    async def test_an_answer_past_the_test_s_limit_is_not_read(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Codex on #3991: a Test runs in the API, at an address the tester chose."""
        monkeypatch.setattr(parser_errors, "PROBE_MAX_BYTES", 64)
        listed = {"data": [{"id": "dots.ocr", "note": "x" * 100}]}

        async with _client(lambda request: httpx.Response(200, json=listed)) as client:
            assert (await probe(_ENDPOINT, client=client)).outcome == "wrong_server"

    async def test_an_address_that_does_not_answer_is_unreachable(self) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down", request=request)

        async with _client(handle) as client:
            assert (await probe(_ENDPOINT, client=client)).outcome == "unreachable"

    async def test_without_a_client_it_opens_its_own(self, monkeypatch: pytest.MonkeyPatch) -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json={"data": [{"id": "dots.ocr"}]})
        )
        real = httpx.AsyncClient
        monkeypatch.setattr(
            vision.httpx, "AsyncClient", lambda **kwargs: real(transport=transport, **kwargs)
        )

        assert (await probe(_ENDPOINT)).outcome == "ok"
