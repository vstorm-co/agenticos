"""Any server that answers the Markdown contract: the `markdown_http` document parser.

MinerU, Marker, an olmOCR pipeline or a parser of the organization's own each have an
API of their own, and none of them is the one Docling Serve speaks. Rather than a
client per product, this is one small contract a server - or a thin adapter in front
of one - answers, documented in `docs/file-processing.md#markdown-http`:

- `GET {base}/health` answers 200, optionally with `{"name": ..., "version": ...}`.
- `POST {base}/parse` takes the file as the multipart field `file` and the options as
  the JSON field `options` (`max_pages`, `ocr`, `language`), with the key, when the
  connection has one, as `Authorization: Bearer <key>`.
- It answers `{"pages": [{"number": 1, "markdown": "..."}, ...]}` in reading order.

A 401 or 403 is a key refused, a 408, 429 or 5xx is an outage the queue retries, any
other 4xx is the server's refusal of this document, which ends it.

Everything the server answers is untrusted text that may quote the document, so no
response body, address or key goes into a message, a log line or an audit entry.
"""

import asyncio
import json
import logging
import mimetypes
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from app.services.rag.config import MARKDOWN_HTTP_PDF_FORMATS
from app.services.rag.documents import BaseDocumentParser
from app.services.rag.models import Document, DocumentPage
from app.services.rag.parser_errors import (
    ParserEndpoint,
    ParserRefused,
    ParserUnavailable,
    probe_get,
)

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
"""The largest answer read: a thousand pages of Markdown fit with room to spare."""
MAX_PAGE_CHARS = 500_000

_SAFE_VERSION = re.compile(r"^[0-9A-Za-z.+_ -]{1,64}$")
_PROVIDER = {"provider": "markdown_http"}


@dataclass(frozen=True)
class MarkdownOptions:
    """What the server is asked for, from the collection's (or chat's) configuration."""

    max_pages: int = 1000
    ocr: bool = False
    language: str | None = None
    timeout_seconds: float = 600.0

    def form(self) -> str:
        return json.dumps({"max_pages": self.max_pages, "ocr": self.ocr, "language": self.language})


@dataclass(frozen=True)
class MarkdownProbe:
    """What a Test learned: whether the address answers the contract and accepts the key."""

    outcome: Literal["ok", "key_refused", "key_required", "unreachable", "wrong_server"]
    version: str | None = None


def _refused(event: str, message: str, status: int | None = None) -> ParserRefused:
    logger.warning("markdown_parser_%s", event, extra={"status": status})
    return ParserRefused(message, details=dict(_PROVIDER))


def _unavailable(event: str, message: str, status: int | None = None) -> ParserUnavailable:
    logger.warning("markdown_parser_%s", event, extra={"status": status})
    return ParserUnavailable(message, details=dict(_PROVIDER))


def _headers(endpoint: ParserEndpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}


def _pages(body: object, max_pages: int) -> list[DocumentPage]:
    """The pages of a contract answer, numbered from 1 where the server left numbers out.

    Raises:
        ParserUnavailable: If the answer is not the contract's shape.
    """
    pages = body.get("pages") if isinstance(body, dict) else None
    if not isinstance(pages, list):
        raise _unavailable("bad_body", "The document parser answered with something unreadable.")
    read: list[DocumentPage] = []
    for position, page in enumerate(pages[:max_pages], start=1):
        if not isinstance(page, dict) or not isinstance(page.get("markdown"), str):
            raise _unavailable("bad_page", f"The document parser's page {position} was unreadable.")
        number = page.get("number")
        read.append(
            DocumentPage(
                page_num=number if isinstance(number, int) and number > 0 else position,
                content=page["markdown"][:MAX_PAGE_CHARS],
            )
        )
    return read


class MarkdownHttpParser(BaseDocumentParser):
    """Sends the file to a server that answers the Markdown contract."""

    allowed = sorted(MARKDOWN_HTTP_PDF_FORMATS)

    def __init__(
        self,
        endpoint: ParserEndpoint,
        options: MarkdownOptions,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.options = options
        self._client = client

    async def parse(self, filepath: Path) -> Document:
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by the document parser")
        meta = self.get_document_metadata(filepath)
        if self._client is not None:
            pages = await self._send(self._client, filepath)
        else:
            async with httpx.AsyncClient(follow_redirects=False) as client:
                pages = await self._send(client, filepath)
        return Document(pages=pages, metadata=meta)

    async def _send(self, client: httpx.AsyncClient, filepath: Path) -> list[DocumentPage]:
        content_type = mimetypes.guess_type(filepath.name)[0] or "application/octet-stream"
        started = time.monotonic()
        try:
            # httpx's timeout bounds each wait, not the answer: a server that keeps
            # sending can run past it (Codex on #3991).
            async with (
                asyncio.timeout(self.options.timeout_seconds),
                client.stream(
                    "POST",
                    f"{self.endpoint.base_url}/parse",
                    headers=_headers(self.endpoint),
                    files={"file": (filepath.name, filepath.read_bytes(), content_type)},
                    data={"options": self.options.form()},
                    timeout=self.options.timeout_seconds,
                ) as response,
            ):
                status = response.status_code
                if status in (401, 403):
                    message = (
                        "The document parser refused the connection's key. Check it, or replace it "
                        "on the connection."
                        if self.endpoint.api_key
                        else "The document parser needs a key and the connection has none. Add one "
                        "to the connection."
                    )
                    raise _refused("key_refused", message, status)
                if status in (408, 429) or status >= 500:
                    raise _unavailable(
                        "server_error",
                        "The document parser is busy or failing; it will be retried.",
                        status,
                    )
                if status >= 400:
                    raise _refused(
                        "document_refused",
                        f"The document parser refused the document (HTTP {status}).",
                        status,
                    )
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise _refused(
                            "too_large", "The document parser's answer was too large to read."
                        )
        except httpx.TimeoutException, TimeoutError:
            raise _unavailable(
                "timeout",
                f"The document parser did not answer within {int(time.monotonic() - started)} seconds.",
            ) from None
        except httpx.HTTPError as exc:
            raise _unavailable(
                type(exc).__name__.lower(), "The document parser could not be reached."
            ) from None
        try:
            body = json.loads(raw)
        except ValueError:
            raise _unavailable(
                "bad_body", "The document parser answered with something unreadable."
            ) from None
        return _pages(body, self.options.max_pages)


async def probe(
    endpoint: ParserEndpoint, *, client: httpx.AsyncClient | None = None
) -> MarkdownProbe:
    """Check that `endpoint` answers `GET /health` and accepts the key, sending no document."""
    if client is not None:
        return await _probe(endpoint, client)
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False) as owned:
        return await _probe(endpoint, owned)


async def _probe(endpoint: ParserEndpoint, client: httpx.AsyncClient) -> MarkdownProbe:
    try:
        answer = await probe_get(
            client,
            f"{endpoint.base_url}/health",
            headers=_headers(endpoint),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError, TimeoutError:
        return MarkdownProbe(outcome="unreachable")
    if answer.status in (401, 403):
        return MarkdownProbe(outcome="key_refused" if endpoint.api_key else "key_required")
    if answer.status != 200:
        return MarkdownProbe(outcome="wrong_server")
    body = answer.json()
    version = body.get("version") if isinstance(body, dict) else None
    if isinstance(version, str) and _SAFE_VERSION.match(version):
        return MarkdownProbe(outcome="ok", version=version)
    return MarkdownProbe(outcome="ok")
