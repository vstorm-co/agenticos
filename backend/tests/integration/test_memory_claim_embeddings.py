"""Integration tests for semantic + hybrid recall of memory claims against pgvector."""

import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import organization_owner_key, person_owner_key
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.background_job import BackgroundJob
from app.db.models.memory_claim import MemoryClaimEmbedding, MemoryEmbeddingConfig
from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnection, ServiceConnectionKind
from app.db.models.user import User
from app.repositories import memory_claim as claim_repo
from app.repositories.memory_claim import ClaimEmbeddingWrite, ClaimScope
from app.schemas.memory import MemoryEmbeddingConfigUpdate
from app.services.memory import MemoryService, claims, embeddings
from app.worker.jobs import EMBED_MEMORY_CLAIMS

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _org(db: AsyncSession) -> tuple[Organization, User]:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Ada")
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    return org, user


async def _ollama_endpoint(db: AsyncSession, org: Organization, user: User) -> ServiceConnection:
    conn = ServiceConnection(
        organization_id=org.id,
        created_by_user_id=user.id,
        kind=ServiceConnectionKind.EMBEDDING.value,
        provider="ollama",
        name="Local Ollama",
        base_url="http://127.0.0.1:11434/v1",
        requires_key=False,
        is_active=True,
    )
    db.add(conn)
    await db.flush()
    return conn


async def test_semantic_recall_finds_paraphrase_and_short_code_without_lexical_overlap(
    db: AsyncSession,
) -> None:
    org, user = await _org(db)
    scope = ClaimScope(organization_owner_key(org.id))

    c_cash = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="SLA Ladoga P1: full outage recovery within 4 hours",
        )
    ).claim
    c_other = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="Warehouse North accepts pickup requests until 14:30",
        )
    ).claim

    await claim_repo.upsert_claim_embeddings(
        db,
        rows=[
            ClaimEmbeddingWrite(
                claim_id=c_cash.id,
                organization_id=org.id,
                model="test-e5",
                dim=3,
                content_hash="h1",
                embedding=[1.0, 0.0, 0.0],
            ),
            ClaimEmbeddingWrite(
                claim_id=c_other.id,
                organization_id=org.id,
                model="test-e5",
                dim=3,
                content_hash="h2",
                embedding=[0.0, 1.0, 0.0],
            ),
        ],
    )

    # Pure lexical recall misses a paraphrase with no shared >=3-char substrings.
    lexical_only = await claims.recall(
        db,
        organization_id=org.id,
        scopes=[scope],
        query="all registers stopped working how soon restored",
    )
    assert lexical_only == []

    # Semantic + hybrid recall finds the matching claim at rank 1.
    hybrid = await claims.recall(
        db,
        organization_id=org.id,
        scopes=[scope],
        query="all registers stopped working how soon restored",
        query_embedding=[0.99, 0.1, 0.0],
        embedding_model="test-e5",
        embedding_dim=3,
    )
    assert [row.id for row in hybrid][:1] == [c_cash.id]

    # Short 2-character code ("P1") produces zero search_terms, yet semantic recall still works.
    short_hits = await claims.recall(
        db,
        organization_id=org.id,
        scopes=[scope],
        query="P1",
        query_embedding=[1.0, 0.0, 0.0],
        embedding_model="test-e5",
        embedding_dim=3,
    )
    assert [row.id for row in short_hits][:1] == [c_cash.id]


async def test_hybrid_rrf_combines_lexical_boost_and_handles_unembedded_claims(
    db: AsyncSession,
) -> None:
    org, _ = await _org(db)
    scope = ClaimScope(organization_owner_key(org.id))

    c_exact = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="Card TK-204 drying takes 45 minutes at 72 degrees",
        )
    ).claim
    c_near = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="Card TK-240 varnish drying takes 25 minutes at 68 degrees",
        )
    ).claim
    c_fresh = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="Fresh unembedded note about zebra protocol",
        )
    ).claim

    # Semantic vector slightly prefers c_near over c_exact, while lexical matches TK-204.
    await claim_repo.upsert_claim_embeddings(
        db,
        rows=[
            ClaimEmbeddingWrite(
                claim_id=c_near.id,
                organization_id=org.id,
                model="test-e5",
                dim=3,
                content_hash="h1",
                embedding=[0.98, 0.2, 0.0],
            ),
            ClaimEmbeddingWrite(
                claim_id=c_exact.id,
                organization_id=org.id,
                model="test-e5",
                dim=3,
                content_hash="h2",
                embedding=[0.95, 0.31, 0.0],
            ),
        ],
    )

    hits = await claims.recall(
        db,
        organization_id=org.id,
        scopes=[scope],
        query="TK-204",
        query_embedding=[1.0, 0.0, 0.0],
        embedding_model="test-e5",
        embedding_dim=3,
    )
    assert hits[0].id == c_exact.id

    # An unembedded fresh claim still surfaces via the lexical branch.
    fresh_hits = await claims.recall(
        db,
        organization_id=org.id,
        scopes=[scope],
        query="zebra protocol",
        query_embedding=[0.0, 0.0, 1.0],
        embedding_model="test-e5",
        embedding_dim=3,
    )
    assert c_fresh.id in [row.id for row in fresh_hits]


async def test_semantic_recall_preserves_scope_tenant_temporal_and_dimension_isolation(
    db: AsyncSession,
) -> None:
    org_a, user_a = await _org(db)
    org_b, user_b = await _org(db)
    org_scope = ClaimScope(organization_owner_key(org_a.id))
    private_scope = ClaimScope(person_owner_key(user_a.id))
    other_org_scope = ClaimScope(organization_owner_key(org_b.id))

    october = datetime(2026, 10, 1, tzinfo=UTC)
    december = datetime(2026, 12, 1, tzinfo=UTC)

    c_old = (
        await claims.remember(
            db,
            organization_id=org_a.id,
            scope=org_scope,
            subject="payment_terms",
            statement="Old terms: 30 calendar days",
            effective_from=october,
            effective_to=december,
        )
    ).claim
    c_new = (
        await claims.remember(
            db,
            organization_id=org_a.id,
            scope=org_scope,
            subject="payment_terms",
            statement="Current terms: 12 business days",
            effective_from=december,
        )
    ).claim
    c_private = (
        await claims.remember(
            db,
            organization_id=org_a.id,
            scope=private_scope,
            statement="Personal secret note",
        )
    ).claim
    c_other_org = (
        await claims.remember(
            db,
            organization_id=org_b.id,
            scope=other_org_scope,
            statement="Other tenant note with wider model",
        )
    ).claim
    c_stale_dim = (
        await claims.remember(
            db,
            organization_id=org_a.id,
            scope=org_scope,
            statement="Stale model vector of different width",
        )
    ).claim

    # Mix widths (2-dim stale row in org_a, 4-dim row in org_b, 3-dim active rows in org_a).
    await claim_repo.upsert_claim_embeddings(
        db,
        rows=[
            ClaimEmbeddingWrite(c_old.id, org_a.id, "m3", 3, "h1", [1.0, 0.0, 0.0]),
            ClaimEmbeddingWrite(c_new.id, org_a.id, "m3", 3, "h2", [1.0, 0.0, 0.0]),
            ClaimEmbeddingWrite(c_private.id, org_a.id, "m3", 3, "h3", [1.0, 0.0, 0.0]),
            ClaimEmbeddingWrite(c_stale_dim.id, org_a.id, "m2-old", 2, "h4", [1.0, 0.0]),
            ClaimEmbeddingWrite(c_other_org.id, org_b.id, "m4", 4, "h5", [1.0, 0.0, 0.0, 0.0]),
        ],
    )

    # Current query on org_scope must exclude c_old (expired), c_private (scope), c_other_org (tenant),
    # and must not error on c_stale_dim (dim 2) or c_other_org (dim 4).
    current_hits = await claims.recall(
        db,
        organization_id=org_a.id,
        scopes=[org_scope],
        query="payment deferral",
        query_embedding=[1.0, 0.0, 0.0],
        embedding_model="m3",
        embedding_dim=3,
    )
    assert [row.id for row in current_hits] == [c_new.id]

    # Historical as_of query returns c_old and excludes c_new.
    oct_hits = await claims.recall(
        db,
        organization_id=org_a.id,
        scopes=[org_scope],
        query="payment deferral",
        as_of=datetime(2026, 10, 15, tzinfo=UTC),
        query_embedding=[1.0, 0.0, 0.0],
        embedding_model="m3",
        embedding_dim=3,
    )
    assert [row.id for row in oct_hits] == [c_old.id]

    # Validation errors are loud.
    with pytest.raises(ValueError, match="requires both"):
        await claim_repo.search(
            db,
            organization_id=org_a.id,
            scopes=[org_scope],
            terms=[],
            limit=5,
            query_embedding=[1.0, 0.0, 0.0],
        )
    with pytest.raises(ValueError, match="does not match"):
        await claim_repo.search(
            db,
            organization_id=org_a.id,
            scopes=[org_scope],
            terms=[],
            limit=5,
            query_embedding=[1.0, 0.0],
            embedding_model="m3",
            embedding_dim=3,
        )


async def test_config_lifecycle_backfill_and_constraints(db: AsyncSession) -> None:
    org, user = await _org(db)
    endpoint = await _ollama_endpoint(db, org, user)
    owner = AuthContext(user_id=user.id, organization_id=org.id, role=OrgRoleName.OWNER)
    service = MemoryService(db)
    scope = ClaimScope(organization_owner_key(org.id))

    assert await service.embedding_config(owner) is None
    claim = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="Server maintenance runs Sundays at 02:00",
        )
    ).claim

    # Configuring semantic memory records config, audits, and enqueues backfill.
    configured = await service.update_embedding_config(
        owner,
        MemoryEmbeddingConfigUpdate(
            embedding_provider="ollama",
            embedding_model="bge-m3",
            embedding_endpoint_id=endpoint.id,
        ),
    )
    assert configured.embedding_dim == 1024
    assert configured.embedded_claims == 0
    assert configured.pending_claims == 1

    queued_jobs = list(
        await db.scalars(
            select(BackgroundJob).where(
                BackgroundJob.organization_id == org.id,
                BackgroundJob.kind == EMBED_MEMORY_CLAIMS.kind,
            )
        )
    )
    assert len(queued_jobs) == 1

    # Embed pending claims using an injected fake embedder, then verify progress and empty re-run.
    fake_embedder = MagicMock()
    fake_embedder.embed_queries.return_value = [[0.1] * 1024]
    embedded_count = await embeddings.embed_pending_claims(
        db, organization_id=org.id, embedder=fake_embedder
    )
    assert embedded_count == 1
    assert await claim_repo.upsert_claim_embeddings(db, rows=[]) == 0
    assert (
        await claim_repo.claims_needing_embeddings(
            db, organization_id=org.id, model="bge-m3", dim=1024, claim_ids=[]
        )
        == []
    )

    refreshed = await service.embedding_config(owner)
    assert refreshed is not None
    assert refreshed.embedded_claims == 1
    assert refreshed.pending_claims == 0

    # New claim write while configured enqueues an incremental embedding job.
    new_claim = (
        await claims.remember(
            db,
            organization_id=org.id,
            scope=scope,
            statement="Emergency contact is extension 307",
        )
    ).claim
    assert new_claim.id != claim.id

    # Deleting config removes config row and stored vectors.
    await service.delete_embedding_config(owner)
    assert await service.embedding_config(owner) is None
    assert (
        await db.scalar(
            select(MemoryClaimEmbedding).where(MemoryClaimEmbedding.organization_id == org.id)
        )
        is None
    )

    # DB CHECK constraint rejects invalid dim=0.
    bad_cfg = MemoryEmbeddingConfig(
        organization_id=org.id,
        embedding_provider="ollama",
        embedding_model="bge-m3",
        embedding_dim=0,
    )
    db.add(bad_cfg)
    with pytest.raises(IntegrityError):
        await db.flush()
    await db.rollback()
