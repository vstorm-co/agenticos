"""The `markdown_http` document parser: our contract, file in and Markdown pages out (#3986).

The server is an `httpx.MockTransport`: each test checks the request a MinerU or
Marker adapter would receive, and that no refusal carries what the server said, its
address or the key.
"""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest

from app.services.rag import markdown_http
from app.services.rag.markdown_http import MarkdownHttpParser, MarkdownOptions, probe
from app.services.rag.parser_errors import ParserEndpoint, ParserRefused, ParserUnavailable

pytestmark = pytest.mark.anyio

_BASE = "http://mineru.test"
_KEY = "md-secret-key"
_ENDPOINT = ParserEndpoint(connection_id=None, base_url=_BASE, api_key=_KEY)


def _client(handle: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def _file(tmp_path: Path, name: str = "paper.pdf") -> Path:
    path = tmp_path / name
    path.write_bytes(b"%PDF-1.7 the document")
    return path


def _parser(client: httpx.AsyncClient, **options: Any) -> MarkdownHttpParser:
    return MarkdownHttpParser(_ENDPOINT, MarkdownOptions(**options), client=client)


class TestReadingADocument:
    async def test_the_file_and_options_are_sent_and_the_pages_read(self, tmp_path: Path) -> None:
        seen: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(
                200,
                json={
                    "pages": [
                        {"number": 1, "markdown": "# Title"},
                        {"markdown": "second"},
                        {"number": 0, "markdown": "third"},
                    ]
                },
            )

        async with _client(handle) as client:
            document = await _parser(client, max_pages=10, ocr=True, language="pol").parse(
                _file(tmp_path)
            )

        assert [(page.page_num, page.content) for page in document.pages] == [
            (1, "# Title"),
            (2, "second"),
            (3, "third"),
        ]
        request = seen[0]
        assert str(request.url) == f"{_BASE}/parse"
        assert request.headers["authorization"] == f"Bearer {_KEY}"
        body = request.content
        assert b'name="file"; filename="paper.pdf"' in body
        assert b"Content-Type: application/pdf" in body
        assert b"%PDF-1.7 the document" in body
        assert json.dumps({"max_pages": 10, "ocr": True, "language": "pol"}).encode() in body

    async def test_pages_past_the_limit_are_dropped_and_long_ones_cut(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(markdown_http, "MAX_PAGE_CHARS", 4)
        pages = [{"number": n, "markdown": "abcdefgh"} for n in range(1, 6)]

        async with _client(lambda request: httpx.Response(200, json={"pages": pages})) as client:
            document = await _parser(client, max_pages=2).parse(_file(tmp_path))

        assert [page.content for page in document.pages] == ["abcd", "abcd"]

    async def test_a_type_the_system_cannot_name_is_sent_as_bytes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(markdown_http.mimetypes, "guess_type", lambda name: (None, None))
        seen: list[bytes] = []

        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request.content)
            return httpx.Response(200, json={"pages": []})

        async with _client(handle) as client:
            document = await _parser(client).parse(_file(tmp_path, "book.epub"))

        assert document.pages == []
        assert b"Content-Type: application/octet-stream" in seen[0]

    async def test_a_format_it_does_not_send_is_refused_before_any_call(
        self, tmp_path: Path
    ) -> None:
        async with _client(lambda request: pytest.fail("no call")) as client:
            with pytest.raises(ValueError, match="not supported"):
                await _parser(client).parse(_file(tmp_path, "notes.txt"))

    async def test_without_a_key_no_authorization_is_sent(self, tmp_path: Path) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            assert "authorization" not in request.headers
            return httpx.Response(200, json={"pages": [{"markdown": "x"}]})

        endpoint = ParserEndpoint(connection_id=None, base_url=_BASE)
        async with _client(handle) as client:
            parser = MarkdownHttpParser(endpoint, MarkdownOptions(), client=client)
            assert (await parser.parse(_file(tmp_path))).pages[0].content == "x"

    async def test_without_a_client_it_opens_its_own(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json={"pages": [{"markdown": "own"}]})
        )
        real = httpx.AsyncClient
        monkeypatch.setattr(
            markdown_http.httpx,
            "AsyncClient",
            lambda **kwargs: real(transport=transport, **kwargs),
        )

        document = await MarkdownHttpParser(_ENDPOINT, MarkdownOptions()).parse(_file(tmp_path))

        assert document.pages[0].content == "own"


class TestWhenTheServerWillNotRead:
    @pytest.mark.parametrize(
        ("status", "api_key", "expected", "says"),
        [
            (401, _KEY, ParserRefused, "refused the connection's key"),
            (403, None, ParserRefused, "needs a key"),
            (408, _KEY, ParserUnavailable, "busy or failing"),
            (429, _KEY, ParserUnavailable, "busy or failing"),
            (502, _KEY, ParserUnavailable, "busy or failing"),
            (415, _KEY, ParserRefused, "refused the document (HTTP 415)"),
        ],
    )
    async def test_each_status_is_a_refusal_or_an_outage(
        self, tmp_path: Path, status: int, api_key: str | None, expected: type, says: str
    ) -> None:
        endpoint = ParserEndpoint(connection_id=None, base_url=_BASE, api_key=api_key)

        async with _client(
            lambda request: httpx.Response(status, text=f"secret body from {_BASE}")
        ) as client:
            with pytest.raises(expected) as failure:
                await MarkdownHttpParser(endpoint, MarkdownOptions(), client=client).parse(
                    _file(tmp_path)
                )

        message = failure.value.message
        assert says in message
        assert "secret body" not in message and _BASE not in message and _KEY not in message
        assert failure.value.details == {"provider": "markdown_http"}

    async def test_an_answer_too_large_to_read_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(markdown_http, "MAX_RESPONSE_BYTES", 8)
        async with _client(lambda request: httpx.Response(200, content=b"x" * 64)) as client:
            with pytest.raises(ParserRefused, match="too large"):
                await _parser(client).parse(_file(tmp_path))

    async def test_an_answer_that_keeps_trickling_is_cut_at_the_document_deadline(
        self, tmp_path: Path
    ) -> None:
        """httpx times each wait, not the whole answer (Codex on #3991)."""

        class Trickle(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                while True:
                    await anyio.sleep(0.01)
                    yield b" "

        def handle(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, stream=Trickle())

        async with _client(handle) as client:
            with pytest.raises(ParserUnavailable, match="did not answer within"):
                await _parser(client, timeout_seconds=0.1).parse(_file(tmp_path))

    @pytest.mark.parametrize(
        ("raised", "says"),
        [
            (httpx.ReadTimeout, "did not answer within"),
            (httpx.ConnectError, "could not be reached"),
        ],
    )
    async def test_a_server_that_does_not_answer_is_an_outage(
        self, tmp_path: Path, raised: type[httpx.TransportError], says: str
    ) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            raise raised("down", request=request)

        async with _client(handle) as client:
            with pytest.raises(ParserUnavailable, match=says):
                await _parser(client).parse(_file(tmp_path))

    @pytest.mark.parametrize(
        ("response", "says"),
        [
            (httpx.Response(200, text="<html>"), "something unreadable"),
            (httpx.Response(200, json={"pages": "all"}), "something unreadable"),
            (httpx.Response(200, json=["pages"]), "something unreadable"),
            (httpx.Response(200, json={"pages": [{"markdown": "a"}, {"text": "b"}]}), "page 2"),
            (httpx.Response(200, json={"pages": ["a"]}), "page 1"),
        ],
    )
    async def test_an_answer_off_the_contract_is_an_outage(
        self, tmp_path: Path, response: httpx.Response, says: str
    ) -> None:
        async with _client(lambda request: response) as client:
            with pytest.raises(ParserUnavailable, match=says):
                await _parser(client).parse(_file(tmp_path))


class TestProbe:
    @pytest.mark.parametrize(
        ("response", "api_key", "outcome", "version"),
        [
            (httpx.Response(200, json={"name": "mineru", "version": "2.1.0"}), _KEY, "ok", "2.1.0"),
            (httpx.Response(200, json={"version": "<script>"}), _KEY, "ok", None),
            (httpx.Response(200, json=["ok"]), _KEY, "ok", None),
            (httpx.Response(200, text="healthy"), _KEY, "ok", None),
            (httpx.Response(401), _KEY, "key_refused", None),
            (httpx.Response(403), None, "key_required", None),
            (httpx.Response(404), _KEY, "wrong_server", None),
        ],
    )
    async def test_the_outcome_names_what_is_wrong(
        self, response: httpx.Response, api_key: str | None, outcome: str, version: str | None
    ) -> None:
        endpoint = ParserEndpoint(connection_id=None, base_url=_BASE, api_key=api_key)

        def handle(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == f"{_BASE}/health"
            return response

        async with _client(handle) as client:
            result = await probe(endpoint, client=client)

        assert (result.outcome, result.version) == (outcome, version)

    async def test_an_address_that_does_not_answer_is_unreachable(self) -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down", request=request)

        async with _client(handle) as client:
            assert (await probe(_ENDPOINT, client=client)).outcome == "unreachable"

    async def test_without_a_client_it_opens_its_own(self, monkeypatch: pytest.MonkeyPatch) -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(200))
        real = httpx.AsyncClient
        monkeypatch.setattr(
            markdown_http.httpx,
            "AsyncClient",
            lambda **kwargs: real(transport=transport, **kwargs),
        )

        assert (await probe(_ENDPOINT)).outcome == "ok"
