"""Service connections, as a client sees them.

A connection may carry a vault key, and the schemas name it by id only: the key's
value is never a field here, in either direction. `base_url` goes through
:data:`ServiceAddress` - the same rule a sandbox host or a self-hosted Mattermost
takes - because the worker POSTs document pages and query text to whatever is
stored here.
"""

from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field

from app.schemas.base import BaseSchema, TimestampSchema
from app.schemas.token_pricing import TokenRate
from app.schemas.urls import ServiceAddress


def _no_query(value: str) -> str:
    """Refuse a query string or fragment, where a key pasted as `?api-key=` would
    be stored in the clear and echoed back. The key belongs in the vault."""
    parsed = urlparse(value)
    if parsed.query or parsed.fragment:
        raise ValueError(
            "An endpoint address must not carry a query string or fragment - "
            "a key belongs in the vault, chosen on the connection"
        )
    return value


ConnectionAddress = Annotated[ServiceAddress, AfterValidator(_no_query)]

ServiceConnectionKindLiteral = Literal["embedding", "ocr", "document_parser"]

_PRICE_DESCRIPTION = "USD per million input tokens for a keyed embedding connection. Zero is free. Null uses catalog pricing."


class ServiceConnectionCreate(BaseSchema):
    """Register a service an organization runs, or the deployment does."""

    name: str = Field(min_length=1, max_length=128, description="What operators call it")
    kind: ServiceConnectionKindLiteral = Field(
        description=(
            "`embedding` for an embedding endpoint, `ocr` for LiteParse OCR, "
            "or `document_parser` for a server that parses documents."
        )
    )
    provider: str = Field(
        max_length=32,
        description=(
            "Fixed API style. Embedding uses `ollama` or `openai_compatible` from "
            "`GET /rag/embedding-models`. OCR uses `liteparse`. A document parser uses "
            "`docling` (Docling Serve), `openai_vision` (a vision model behind an "
            "OpenAI-compatible API) or `markdown_http` (a server answering the Markdown contract)."
        ),
    )
    base_url: ConnectionAddress = Field(
        max_length=512,
        description=(
            "Where it answers - an OpenAI-compatible root such as "
            "`http://ollama:11434/v1`, the OCR server's root, a Docling Serve's root, the "
            "vision server's OpenAI root (`http://vllm:8000/v1`) or the Markdown server's root."
        ),
    )
    model: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description=(
            "The model an `openai_vision` connection asks to read each page, as its server "
            "names it (`rednote-hilab/dots.ocr`). Required for that provider, refused for the others."
        ),
    )
    secret_id: UUID | None = Field(
        default=None,
        description=(
            "The organization's vault key the endpoint wants: for an `openai_compatible` "
            "or `openai_vision` connection a secret whose purpose is `openai_compatible`, for a "
            "`docling` one `docling`, for a `markdown_http` one `document_parser`. Only an "
            "organization's own connection may carry one."
        ),
    )
    deployment_wide: bool = Field(
        default=False,
        description=(
            "Owned by the deployment rather than this organization, so every "
            "organization - and an app-scoped collection, which has none - may name "
            "it. Only the deployment's administrator may set this."
        ),
    )
    price_per_million_tokens: TokenRate | None = Field(default=None, description=_PRICE_DESCRIPTION)


class ServiceConnectionUpdate(BaseSchema):
    """Edit a connection. The API style and the kind are fixed at creation, so a
    body naming either is refused rather than ignored."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    base_url: ConnectionAddress | None = Field(default=None, max_length=512)
    model: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Another model for an `openai_vision` connection. Refused for the others.",
    )
    is_active: bool | None = None
    secret_id: UUID | None = Field(
        default=None,
        description=(
            "Replace the vault key. A keyed connection cannot be set back to no key; "
            "delete it and register another."
        ),
    )
    price_per_million_tokens: TokenRate | None = Field(default=None, description=_PRICE_DESCRIPTION)
    probe_token: str | None = Field(
        default=None,
        max_length=2048,
        description=(
            "Proof that a test of exactly this address and key passed against every "
            "knowledge base using the connection, from `POST /service-connections/{id}/probe`, "
            "within ten minutes. An embedding connection's `base_url` or `secret_id` change "
            "needs this or `unverified`."
        ),
    )
    unverified: bool = Field(
        default=False,
        description=(
            "Save an address or key change without a passing test. Audited, with the "
            "previous and new address."
        ),
    )


class ServiceConnectionRead(BaseSchema, TimestampSchema):
    id: UUID
    organization_id: UUID | None = None
    kind: str
    provider: str
    name: str
    base_url: str
    model: str | None = None
    is_active: bool
    secret_id: UUID | None = None
    requires_key: bool
    price_per_million_tokens: Decimal | None = None


class ServiceConnectionList(BaseSchema):
    items: list[ServiceConnectionRead]
    total: int


class ServiceConnectionTest(BaseSchema):
    """Test a document parser's address, key and model before they are saved.

    Nothing here is stored. The key is named by id, never carried: either a vault key
    of the organization (`secret_id`), or the one the connection `service_id` holds.
    """

    kind: ServiceConnectionKindLiteral = Field(
        description="Only `document_parser` can be tested this way."
    )
    provider: str = Field(
        max_length=32, description="`docling`, `openai_vision` or `markdown_http`."
    )
    base_url: ConnectionAddress = Field(max_length=512, description="Where it answers.")
    model: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="The model an `openai_vision` connection must serve. Required for that provider.",
    )
    secret_id: UUID | None = Field(
        default=None,
        description="A vault key of the organization, of the provider's purpose, to test with.",
    )
    service_id: UUID | None = Field(
        default=None,
        description=(
            "An existing connection of the same provider whose stored key is tested with. Used when "
            "`secret_id` is not given. Testing a new `base_url` with a stored key needs the "
            "right to view that key."
        ),
    )


class ServiceConnectionTestResult(BaseSchema):
    """What the document parser answered, and nothing it said."""

    outcome: Literal[
        "ok", "key_refused", "key_required", "unreachable", "wrong_server", "model_missing"
    ] = Field(
        description=(
            "`ok`: it is the provider's kind of server, accepts the key and (for a vision "
            "model) serves the model. `key_refused`: it rejected the key sent. `key_required`: "
            "it wants a key and none was sent. `unreachable`: no usable answer. `wrong_server`: "
            "it answered, but not as this provider's server. `model_missing`: a vision server "
            "that does not serve the named model."
        )
    )
    version: str | None = Field(default=None, description="The server's version, when it says.")
