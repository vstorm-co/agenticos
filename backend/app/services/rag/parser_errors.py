"""What a parser that hands a document to a server says when the server will not read it.

Two outcomes, and the queue treats them differently. A refusal is the server's
definitive answer about this document - a page it cannot read, a file it does not
take, a key it rejects - and another attempt would hear the same, so the document
ends. An outage is the server not answering well - a timeout, a 5xx, a 429 - and
the next attempt may succeed, so the queue retries it.

Every message here is written in this repository. Nothing a server answered - a
response body, its address or its key - goes into one, because what a document
parser says may quote the document.
"""

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

import httpx

from app.core.exceptions import ExternalServiceError

PROBE_MAX_BYTES = 8 * 1024 * 1024
"""The most a connection's Test reads of the server's answer. It runs in the API
process, at an address the tester chose; an OpenAI-compatible `/models` list is the
largest honest answer, well under this."""
ANSWER_MAX_BYTES = 8 * 1024 * 1024
"""The most read of a parser server's answer to one page or one control request: a
page's text is capped at a fraction of this, and a task id or a state is a few bytes.
A server that keeps sending must not fill an ingest worker's memory (Codex on #3991)."""


class ParserRefused(ExternalServiceError):
    """The server's definitive answer: this document will not parse. Not retried."""

    message = "The document parser refused the document"
    code = "PARSER_REFUSED"


class ParserUnavailable(ExternalServiceError):
    """The server did not answer well: the queue retries."""

    message = "The document parser is unavailable"
    code = "PARSER_UNAVAILABLE"


@dataclass(frozen=True)
class ParserEndpoint:
    """A document parser connection resolved for one use: where it is, its key, its model.

    `connection_id` is None only for the Test of an address that is not saved yet.
    `model` is the vision model an `openai_vision` connection names, and None for
    the other providers.
    """

    connection_id: UUID | None
    base_url: str
    api_key: str | None = field(default=None, repr=False)
    model: str | None = None


@dataclass(frozen=True)
class BoundedAnswer:
    """A server's answer read up to a byte limit: its status, and its body unless that
    ran past the limit."""

    status: int
    body: bytes | None

    def json(self) -> object | None:
        """The body as JSON; None when there is none or it is not JSON."""
        if self.body is None:
            return None
        try:
            return json.loads(self.body)
        except ValueError:
            return None


async def bounded_request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    max_bytes: int,
    timeout: float,
    json_body: object | None = None,
    files: Mapping[str, tuple[str, bytes, str]] | None = None,
    data: Mapping[str, str | list[str]] | None = None,
) -> BoundedAnswer:
    """One request, its answer read at most `max_bytes` and within `timeout` seconds in all.

    httpx applies its timeout to each wait, so a server that keeps sending could run
    past it; the whole exchange is bounded here.

    Raises:
        httpx.HTTPError: The server could not be reached or stopped answering.
        TimeoutError: The whole answer took longer than `timeout`.
    """
    async with (
        asyncio.timeout(timeout),
        client.stream(
            method, url, headers=headers, timeout=timeout, json=json_body, files=files, data=data
        ) as response,
    ):
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > max_bytes:
                return BoundedAnswer(response.status_code, None)
        return BoundedAnswer(response.status_code, bytes(body))


async def probe_get(
    client: httpx.AsyncClient, url: str, *, headers: dict[str, str], timeout: float
) -> BoundedAnswer:
    """GET `url` for a connection's Test, reading at most `PROBE_MAX_BYTES` of it.

    Raises:
        httpx.HTTPError: The server could not be reached or stopped answering.
        TimeoutError: The whole answer took longer than `timeout`.
    """
    return await bounded_request(
        client, "GET", url, headers=headers, max_bytes=PROBE_MAX_BYTES, timeout=timeout
    )
