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

from dataclasses import dataclass, field
from uuid import UUID

from app.core.exceptions import ExternalServiceError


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
