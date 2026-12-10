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

import json
from dataclasses import dataclass, field
from uuid import UUID

import httpx

from app.core.exceptions import ExternalServiceError

PROBE_MAX_BYTES = 8 * 1024 * 1024
"""The most a connection's Test reads of the server's answer. It runs in the API
process, at an address the tester chose; an OpenAI-compatible `/models` list is the
largest honest answer, well under this."""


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
class ProbeAnswer:
    """A server's answer to one Test request: its status, and its body unless that ran
    past `PROBE_MAX_BYTES`."""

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


async def probe_get(
    client: httpx.AsyncClient, url: str, *, headers: dict[str, str], timeout: float
) -> ProbeAnswer:
    """GET `url` for a connection's Test, reading at most `PROBE_MAX_BYTES` of it.

    Raises:
        httpx.HTTPError: The server could not be reached or stopped answering.
    """
    async with client.stream("GET", url, headers=headers, timeout=timeout) as response:
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > PROBE_MAX_BYTES:
                return ProbeAnswer(response.status_code, None)
        return ProbeAnswer(response.status_code, bytes(body))
