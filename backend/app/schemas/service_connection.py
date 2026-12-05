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

_PRICE_DESCRIPTION = (
    "What an `embedding` endpoint charges, in US dollars per million input tokens, "
    "for a model with no published price - a self-hosted or gateway model. `0` says "
    "it is free. Null uses the published price, if there is one; an organization "
    "with a monthly dollar budget cannot embed through an unpriced model. Only an "
    "`embedding` connection may carry one."
)


class ServiceConnectionCreate(BaseSchema):
    """Register a service an organization runs, or the deployment does."""

    name: str = Field(min_length=1, max_length=128, description="What operators call it")
    kind: ServiceConnectionKindLiteral = Field(
        description=(
            "`embedding` for an OpenAI-compatible embeddings endpoint a collection may "
            "embed through; `ocr` for a LiteParse OCR server a collection's parses may "
            "send pages to; `document_parser` for a Docling Serve a collection's "
            "documents may be parsed by."
        )
    )
    provider: str = Field(
        max_length=32,
        description=(
            "The API style. For `embedding`, an entry of `GET /rag/embedding-models` "
            "reached through a connection: `ollama`, or `openai_compatible` for any "
            "OpenAI-compatible endpoint. For `ocr`, `liteparse`. For `document_parser`, `docling`. It cannot be "
            "changed afterwards."
        ),
    )
    base_url: ConnectionAddress = Field(
        max_length=512,
        description=(
            "Where it answers - an OpenAI-compatible root such as "
            "`http://ollama:11434/v1`, the OCR server's root, or a Docling Serve's root."
        ),
    )
    secret_id: UUID | None = Field(
        default=None,
        description=(
            "The organization's vault key the endpoint wants: for an `openai_compatible` "
            "connection a secret whose purpose is `openai_compatible`, for a `docling` one "
            "a secret whose purpose is `docling`. Only an organization's own connection "
            "may carry one."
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
    is_active: bool | None = None
    secret_id: UUID | None = Field(
        default=None,
        description=(
            "Replace the vault key. A keyed connection cannot be set back to no key; "
            "delete it and register another."
        ),
    )
    price_per_million_tokens: TokenRate | None = Field(
        default=None, description=f"{_PRICE_DESCRIPTION} Send null to remove it."
    )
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
    is_active: bool
    secret_id: UUID | None = None
    requires_key: bool
    price_per_million_tokens: Decimal | None = None


class ServiceConnectionList(BaseSchema):
    items: list[ServiceConnectionRead]
    total: int


class ServiceConnectionTest(BaseSchema):
    """Test a Docling Serve's address and key before they are saved.

    Nothing here is stored. The key is named by id, never carried: either a vault key
    of the organization (`secret_id`), or the one the connection `service_id` holds.
    """

    kind: ServiceConnectionKindLiteral = Field(
        description="Only `document_parser` can be tested this way."
    )
    provider: str = Field(max_length=32, description="`docling`.")
    base_url: ConnectionAddress = Field(max_length=512, description="Where it answers.")
    secret_id: UUID | None = Field(
        default=None,
        description="A vault key of the organization, purpose `docling`, to test with.",
    )
    service_id: UUID | None = Field(
        default=None,
        description=(
            "An existing `docling` connection whose stored key is tested with. Used when "
            "`secret_id` is not given. Testing a new `base_url` with a stored key needs the "
            "right to view that key."
        ),
    )


class ServiceConnectionTestResult(BaseSchema):
    """What a Docling Serve answered, and nothing it said."""

    outcome: Literal["ok", "key_refused", "key_required", "unreachable", "not_docling"] = Field(
        description=(
            "`ok`: it is a Docling Serve and accepts the key. `key_refused`: it rejected the "
            "key sent. `key_required`: it wants a key and none was sent. `unreachable`: no "
            "usable answer. `not_docling`: it answered, but not as a Docling Serve."
        )
    )
    version: str | None = Field(default=None, description="The Docling Serve version, when known.")
