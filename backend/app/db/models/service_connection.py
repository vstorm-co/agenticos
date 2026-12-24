"""Endpoints a collection may be pointed at, and the key that opens one when it has one.

Four kinds today. `embedding`: an OpenAI-compatible embeddings endpoint a knowledge
base embeds through - an Ollama on the deployment's network, or any gateway the
organization registers. `ocr`: the LiteParse OCR sidecar a parse may send its pages
to. `document_parser`: a server a collection's documents - and, where the organization
or the agent chooses it, chat attachments - are parsed by, with an optional key: a
Docling Serve, a vision model behind an OpenAI-compatible API, or any server that
answers the Markdown contract (`docs/file-processing.md#markdown-http`). `speech`: a
transcription server behind an OpenAI-compatible `/audio/transcriptions` route - a
Whisper on the deployment's network - that the organization's speech-to-text default
names in place of a vendor key. The first two began as environment variables (`EMBEDDING_OLLAMA_BASE_URL`,
`LITEPARSE_OCR_SERVER_URL`): one address per deployment was wrong for the same reason
`SANDBOXD_URL` was, since a deployment can run more than one, an organization may run
its own, and there was nowhere in the product to see or change either.

So: a row, named and pointed at an endpoint, owned by an organization or - with no
organization - by the deployment itself, which is how a collection that belongs to no
organization (`scope: app`) reaches one at all. A knowledge base names an `embedding`
connection by id where it would otherwise name a vault key; a collection's ingestion
configuration names an `ocr` or a `document_parser` one the same way. `sandbox_connections`, `model_profiles`
and `mcp_connections` are the same shape.

A connection may carry one credential, and only an organization's may: the vault is
per organization, so a deployment-owned row has nowhere to keep a key, and the
`ck_service_connections_deployment_keyless` constraint says so. `secret_id` names an
`organization_secrets` row; `requires_key` outlives it, so a connection whose key was
deleted reads as missing its key rather than as a keyless endpoint.
"""

import uuid
from decimal import Decimal
from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ServiceConnectionKind(StrEnum):
    """What a service connection is for, which decides where a row may be named."""

    EMBEDDING = "embedding"
    OCR = "ocr"
    DOCUMENT_PARSER = "document_parser"
    SPEECH = "speech"


class ServiceConnection(Base, TimestampMixin):
    """One endpoint a collection may be pointed at, and who may use it."""

    __tablename__ = "service_connections"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('embedding', 'ocr', 'document_parser', 'speech')",
            name="ck_service_connections_kind",
        ),
        CheckConstraint(
            "organization_id IS NOT NULL OR secret_id IS NULL",
            name="ck_service_connections_deployment_keyless",
        ),
        CheckConstraint(
            "price_per_million_tokens IS NULL OR kind = 'embedding'",
            name="price_embedding",
        ),
        CheckConstraint(
            "(provider = 'openai_vision') = (model IS NOT NULL)",
            name="vision_model",
        ),
        CheckConstraint(
            "response_format IS NULL OR "
            "(kind = 'speech' AND response_format IN ('json', 'verbose_json'))",
            name="speech_response_format",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    """Whose service this is. Null is the deployment's own, registered by its
    administrator and offered to every organization - and the only kind an
    app-scoped collection, which has no organization, may name."""
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    """The API style. For an `embedding` connection, the catalog entry reached
    through a connection - `ollama`, or `openai_compatible` for any OpenAI-style
    endpoint; for an `ocr` one, the parser that sends pages to it (`liteparse`); for
    a `document_parser` one, `docling`, `openai_vision` or `markdown_http`. The
    kind decides what `base_url` means, so a collection naming a row does not carry
    it. Immutable after creation."""
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    """The model an `openai_vision` connection asks to read each page, as the server
    names it (`rednote-hilab/dots.ocr`). Required for that provider and null for every
    other: a vision server is one model behind one address, so the row says which."""
    response_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """The `response_format` a `speech` connection asks its server for: `json`,
    `verbose_json` - which is how a Whisper server states the recording's
    `duration` - or null to send none and take the server's default. Null for every
    other kind. On the row rather than in the catalog because servers differ: one
    that refuses `verbose_json` is told nothing it might not accept."""
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    """Turned off rather than deleted, so a collection naming it keeps its meaning
    and its refusal says the service is paused rather than gone."""
    secret_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organization_secrets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """The vault key sent to the endpoint, an organization's own. Nulled when the
    secret is deleted, which is why `requires_key` is stored separately."""
    requires_key: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa.false()
    )
    """Set once a key has been given and never cleared by the key's deletion: a
    keyed endpoint that lost its key refuses by name instead of being called bare."""
    price_per_million_tokens: Mapped[Decimal | None] = mapped_column(Numeric(13, 6), nullable=True)
    """What the endpoint charges, in US dollars per million input tokens, for an
    `embedding` connection whose model has no published price - a self-hosted or
    gateway model. Null is the published price, or none. With it set, an
    organization's dollar budget can be enforced on the endpoint; `0` says it is
    free."""
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return f"<ServiceConnection(id={self.id}, kind={self.kind}, name={self.name!r})>"
