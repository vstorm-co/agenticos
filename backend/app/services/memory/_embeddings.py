"""Semantic embeddings for memory claims: text preparation, resolution and indexing.

An organization opts in by recording a `MemoryEmbeddingConfig` (provider, model,
width, and its vault key or service connection). Without one, claim recall stays
lexical and no external endpoint is called.

Network calls never run inside a scope write lock or open DB transaction:
claim writes enqueue `EMBED_MEMORY_CLAIMS` atomically in their transaction, and
runtime recall resolves the target in one short session, embeds the query outside
any session, and then queries Postgres with the vector.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.blocking import run_blocking_settled
from app.core.exceptions import ConfigurationError
from app.core.secret_kinds import AwsCredentialsSecret
from app.db.models.memory_claim import MemoryClaim, MemoryEmbeddingConfig
from app.db.session import get_db_context
from app.repositories import memory_claim as claim_repo
from app.repositories import organization_repo
from app.repositories.memory_claim import ClaimEmbeddingWrite
from app.schemas.token_pricing import TokenPricing
from app.services import embedding_resolution
from app.services.background_jobs import enqueue
from app.services.embedding_resolution import EmbeddingKeySource, EmbeddingSettings
from app.services.rag import embedding_providers
from app.services.rag.config import EmbeddingsConfig, RAGSettings
from app.services.rag.embeddings import EmbeddingService
from app.worker.jobs import EMBED_MEMORY_CLAIMS, EmbedMemoryClaims

EMBED_BATCH_SIZE = 64
"""How many pending claims one worker pass embeds before re-enqueueing."""


def claim_embedding_text(claim: MemoryClaim, *, object_name: str | None = None) -> str:
    """Canonical text embedded for one claim, including object and subject context."""
    parts: list[str] = []
    lowered = claim.statement.casefold()
    if object_name and object_name.casefold() not in lowered:
        parts.append(object_name)
    if claim.subject and not claim.subject.startswith("claim_"):
        label = claim.subject.replace("_", " ")
        if label.casefold() not in lowered:
            parts.append(label)
    parts.append(claim.statement)
    return " - ".join(parts)


def claim_content_hash(text: str) -> str:
    """SHA-256 hex digest of the canonical embedded text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, repr=False)
class ResolvedMemoryEmbeddings:
    """One organization's opened embedding target for memory claims.

    `repr=False` prevents a plaintext vault key from reaching logs.
    """

    model: str
    dim: int
    provider: str
    api_key: str
    key_source: EmbeddingKeySource
    base_url: str
    require_usage: bool = False
    pricing: TokenPricing | None = None
    aws_credentials: AwsCredentialsSecret | None = None

    def __repr__(self) -> str:
        return (
            f"ResolvedMemoryEmbeddings(model={self.model!r}, dim={self.dim}, "
            f"provider={self.provider!r}, key_source={self.key_source.value!r}, api_key='***')"
        )

    def build_service(self) -> EmbeddingService:
        """Instantiate an `EmbeddingService` bound to this resolved target."""
        rag_settings = RAGSettings(
            embeddings_config=EmbeddingsConfig(model=self.model, dim=self.dim)
        )
        return EmbeddingService(
            settings=rag_settings,
            api_key=self.api_key,
            expected_dim=self.dim,
            key_origin=f"memory embeddings ({self.provider}): {self.key_source.explanation}",
            base_url=self.base_url or None,
            keyless=self.key_source is EmbeddingKeySource.KEYLESS,
            require_usage=self.require_usage,
            pricing=self.pricing,
            provider=self.provider,
            aws_credentials=self.aws_credentials,
        )


def _settings_of(config: MemoryEmbeddingConfig) -> EmbeddingSettings:
    provider = embedding_providers.get(config.embedding_provider)
    own = provider is None or not provider.via_connection
    return EmbeddingSettings(
        provider=config.embedding_provider,
        endpoint_id=config.embedding_endpoint_id if not own else None,
        secret_id=config.embedding_secret_id if own else None,
        base_url=config.embedding_base_url if own else None,
        model=config.embedding_model,
        collection="memory_claims",
    )


async def resolve_memory_embeddings(
    db: AsyncSession, *, organization_id: UUID
) -> ResolvedMemoryEmbeddings | None:
    """Resolve an organization's memory embedding target, or `None` if unconfigured.

    Raises:
        ConfigurationError: The organization configured semantic memory embeddings,
            but its vault key, service connection or provider is unusable.
    """
    config = await claim_repo.get_embedding_config(db, organization_id=organization_id)
    if config is None:
        return None
    identity = await embedding_resolution.identify_target(
        db, _settings_of(config), organization_id=organization_id
    )
    target = await embedding_resolution.open_target(db, identity, collection="memory_claims")
    if target.identity.key_source.is_degraded:
        raise ConfigurationError(
            message=(
                f"Memory embeddings ({config.embedding_provider}) cannot run: "
                f"{target.identity.key_source.explanation}"
            ),
            details={
                "organization_id": str(organization_id),
                "provider": config.embedding_provider,
                "key_source": target.identity.key_source.value,
            },
        )
    require_usage = False
    if target.identity.key_organization_id is not None and (
        target.identity.key_source is EmbeddingKeySource.CONNECTION
        or config.embedding_provider in {"bedrock", "mistral"}
    ):
        organization = await organization_repo.get_by_id(db, target.identity.key_organization_id)
        require_usage = organization is not None and organization.monthly_budget_usd is not None
    return ResolvedMemoryEmbeddings(
        model=config.embedding_model,
        dim=config.embedding_dim,
        provider=config.embedding_provider,
        api_key=target.api_key,
        key_source=target.identity.key_source,
        base_url=target.identity.base_url,
        require_usage=require_usage,
        pricing=target.identity.pricing,
        aws_credentials=target.aws_credentials,
    )


async def embed_query_for_org(
    *, organization_id: UUID, query: str
) -> tuple[list[float], str, int] | None:
    """Embed a recall query using the organization's configured memory embedder.

    Resolves credentials in a short session and closes it before invoking the
    embedding endpoint so no database connection is held across network I/O.
    """
    if not query.strip():
        return None
    async with get_db_context() as db:
        resolved = await resolve_memory_embeddings(db, organization_id=organization_id)
    if resolved is None:
        return None
    service = resolved.build_service()
    vector = await run_blocking_settled(service.embed_query, query)
    return vector, resolved.model, resolved.dim


async def enqueue_claim_embedding(
    db: AsyncSession,
    *,
    organization_id: UUID,
    claim_ids: Sequence[UUID] | None = None,
) -> bool:
    """Queue `EMBED_MEMORY_CLAIMS` in the active transaction when the org opted in."""
    config = await claim_repo.get_embedding_config(db, organization_id=organization_id)
    if config is None:
        return False
    ids = None if claim_ids is None else list(dict.fromkeys(claim_ids))
    key = f"embed-memory-claims:{organization_id}"
    dedupe = (
        f"{key}:backfill:{config.embedding_model}:{config.embedding_dim}"
        if ids is None
        else f"{key}:claims:{','.join(sorted(str(item) for item in ids))}"
    )
    await enqueue(
        db,
        EMBED_MEMORY_CLAIMS,
        EmbedMemoryClaims(organization_id=organization_id, claim_ids=ids),
        organization_id=organization_id,
        dedupe_key=dedupe,
        concurrency_key=key,
    )
    return True


async def embed_pending_claims(
    db: AsyncSession,
    *,
    organization_id: UUID,
    claim_ids: Sequence[UUID] | None = None,
    batch_size: int = EMBED_BATCH_SIZE,
    embedder: EmbeddingService | None = None,
) -> int:
    """Embed one batch of claims missing a current-model vector.

    When `embedder` is omitted, resolves the organization's configured provider
    and runs the HTTP call via `run_blocking_settled`.
    """
    config = await claim_repo.get_embedding_config(db, organization_id=organization_id)
    if config is None:
        return 0
    pending = await claim_repo.claims_needing_embeddings(
        db,
        organization_id=organization_id,
        model=config.embedding_model,
        dim=config.embedding_dim,
        claim_ids=claim_ids,
        limit=batch_size,
    )
    if not pending:
        return 0
    service = embedder
    if service is None:
        resolved = await resolve_memory_embeddings(db, organization_id=organization_id)
        assert resolved is not None  # Config row was just read in the same transaction.
        service = resolved.build_service()
    texts = [claim_embedding_text(claim, object_name=name) for claim, name in pending]
    vectors = await run_blocking_settled(service.embed_queries, texts)
    rows = [
        ClaimEmbeddingWrite(
            claim_id=claim.id,
            organization_id=organization_id,
            model=config.embedding_model,
            dim=config.embedding_dim,
            content_hash=claim_content_hash(text),
            embedding=vector,
        )
        for (claim, _), text, vector in zip(pending, texts, vectors, strict=True)
    ]
    return await claim_repo.upsert_claim_embeddings(db, rows=rows)
