"""Unit tests for semantic memory claim embeddings, worker batching and routes."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, ConfigurationError
from app.core.permissions import AuthContext, OrgRoleName
from app.core.secret_kinds import SecretKind
from app.db.models.memory_claim import MemoryClaim, MemoryEmbeddingConfig
from app.db.models.service_connection import ServiceConnectionKind
from app.main import app
from app.repositories.memory_claim import ClaimScope
from app.schemas.memory import MemoryEmbeddingConfigRead, MemoryEmbeddingConfigUpdate
from app.services.embedding_resolution import (
    EmbeddingKeySource,
    EmbeddingTarget,
    TargetIdentity,
)
from app.services.memory import MemoryService, embeddings, runtime
from app.worker.jobs import EMBED_MEMORY_CLAIMS, EmbedMemoryClaims
from app.worker.tasks import memory_tasks

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ROOT = f"{settings.API_V1_STR}/memory"


def _claim(
    *,
    statement: str = "Piotr handles invoices",
    subject: str | None = "invoice_owner",
) -> MemoryClaim:
    return MemoryClaim(
        id=uuid4(),
        organization_id=uuid4(),
        scope_key="org:test",
        statement=statement,
        subject=subject,
        kind="fact",
        origin="agent",
        status="current",
        observed_at=datetime.now(UTC),
    )


def _config(
    *,
    provider: str = "openai",
    model: str = "text-embedding-3-small",
    dim: int = 1536,
    secret_id=None,
    endpoint_id=None,
    base_url: str | None = None,
) -> MemoryEmbeddingConfig:
    return MemoryEmbeddingConfig(
        organization_id=uuid4(),
        embedding_provider=provider,
        embedding_model=model,
        embedding_dim=dim,
        embedding_secret_id=secret_id,
        embedding_endpoint_id=endpoint_id,
        embedding_base_url=base_url,
    )


def test_claim_embedding_text_combines_object_subject_and_statement() -> None:
    claim = _claim(statement="Due every Friday", subject="invoice_schedule")
    text = embeddings.claim_embedding_text(claim, object_name="Acme")
    assert text == "Acme - invoice schedule - Due every Friday"
    assert len(embeddings.claim_content_hash(text)) == 64

    # Auto-generated correction subject and already-present object name/subject are not duplicated.
    claim2 = _claim(statement="Acme handles invoice schedule", subject="claim_1234567890ab")
    assert embeddings.claim_embedding_text(claim2, object_name="Acme") == (
        "Acme handles invoice schedule"
    )
    claim3 = _claim(statement="Invoice schedule is weekly", subject="invoice_schedule")
    assert embeddings.claim_embedding_text(claim3) == "Invoice schedule is weekly"


def test_resolved_memory_embeddings_masks_key_in_repr_and_builds_service() -> None:
    resolved = embeddings.ResolvedMemoryEmbeddings(
        model="bge-m3",
        dim=1024,
        provider="ollama",
        api_key="sk-secret-value",
        key_source=EmbeddingKeySource.KEYLESS,
        base_url="http://ollama.local:11434/v1",
    )
    rendered = repr(resolved)
    assert "sk-secret-value" not in rendered
    assert "api_key='***'" in rendered
    service = resolved.build_service()
    assert service.expected_dim == 1024


async def test_resolve_memory_embeddings_returns_none_when_unconfigured() -> None:
    db = AsyncMock()
    with patch(
        "app.repositories.memory_claim.get_embedding_config",
        new=AsyncMock(return_value=None),
    ):
        assert await embeddings.resolve_memory_embeddings(db, organization_id=uuid4()) is None


async def test_resolve_memory_embeddings_refuses_degraded_target() -> None:
    db = AsyncMock()
    cfg = _config(secret_id=uuid4())
    identity = TargetIdentity(
        provider="openai",
        connection_id=None,
        base_url="https://api.openai.com/v1",
        secret_id=cfg.embedding_secret_id,
        key_generation=None,
        key_organization_id=cfg.organization_id,
        key_source=EmbeddingKeySource.SECRET_MISSING,
    )
    degraded = EmbeddingTarget(identity=identity, api_key="")
    with (
        patch(
            "app.repositories.memory_claim.get_embedding_config",
            new=AsyncMock(return_value=cfg),
        ),
        patch(
            "app.services.embedding_resolution.identify_target",
            new=AsyncMock(return_value=identity),
        ),
        patch(
            "app.services.embedding_resolution.open_target",
            new=AsyncMock(return_value=degraded),
        ),
        pytest.raises(ConfigurationError, match="cannot run"),
    ):
        await embeddings.resolve_memory_embeddings(db, organization_id=cfg.organization_id)


async def test_resolve_memory_embeddings_checks_budget_for_connection_provider() -> None:
    db = AsyncMock()
    cfg = _config(provider="openai_compatible", model="e5", dim=768, endpoint_id=uuid4())
    identity = TargetIdentity(
        provider="openai_compatible",
        connection_id=cfg.embedding_endpoint_id,
        base_url="http://embed.internal/v1",
        secret_id=uuid4(),
        key_generation=uuid4(),
        key_organization_id=cfg.organization_id,
        key_source=EmbeddingKeySource.CONNECTION,
    )
    target = EmbeddingTarget(identity=identity, api_key="secret-token")
    org = SimpleNamespace(monthly_budget_usd=Decimal("50"))
    with (
        patch(
            "app.repositories.memory_claim.get_embedding_config",
            new=AsyncMock(return_value=cfg),
        ),
        patch(
            "app.services.embedding_resolution.identify_target",
            new=AsyncMock(return_value=identity),
        ),
        patch(
            "app.services.embedding_resolution.open_target",
            new=AsyncMock(return_value=target),
        ),
        patch(
            "app.repositories.organization_repo.get_by_id",
            new=AsyncMock(return_value=org),
        ),
    ):
        resolved = await embeddings.resolve_memory_embeddings(
            db, organization_id=cfg.organization_id
        )

    assert resolved is not None
    assert resolved.require_usage is True
    assert resolved.dim == 768
    assert resolved.model == "e5"

    # Keyed OpenAI provider does not require reported-usage lookup.
    openai_cfg = _config(
        provider="openai", model="text-embedding-3-small", dim=1536, secret_id=uuid4()
    )
    openai_id = TargetIdentity(
        provider="openai",
        connection_id=None,
        base_url="https://api.openai.com/v1",
        secret_id=openai_cfg.embedding_secret_id,
        key_generation=uuid4(),
        key_organization_id=openai_cfg.organization_id,
        key_source=EmbeddingKeySource.ORGANIZATION,
    )
    openai_target = EmbeddingTarget(identity=openai_id, api_key="sk-live")
    with (
        patch(
            "app.repositories.memory_claim.get_embedding_config",
            new=AsyncMock(return_value=openai_cfg),
        ),
        patch(
            "app.services.embedding_resolution.identify_target",
            new=AsyncMock(return_value=openai_id),
        ),
        patch(
            "app.services.embedding_resolution.open_target",
            new=AsyncMock(return_value=openai_target),
        ),
    ):
        openai_resolved = await embeddings.resolve_memory_embeddings(
            db, organization_id=openai_cfg.organization_id
        )
    assert openai_resolved is not None
    assert openai_resolved.require_usage is False


async def test_embed_query_for_org_handles_blank_unconfigured_and_configured() -> None:
    org_id = uuid4()
    assert await embeddings.embed_query_for_org(organization_id=org_id, query="   ") is None

    @asynccontextmanager
    async def fake_db() -> AsyncIterator[AsyncMock]:
        yield AsyncMock()

    with (
        patch("app.services.memory._embeddings.get_db_context", fake_db),
        patch(
            "app.services.memory._embeddings.resolve_memory_embeddings",
            new=AsyncMock(return_value=None),
        ),
    ):
        assert (
            await embeddings.embed_query_for_org(organization_id=org_id, query="invoices") is None
        )

    fake_service = MagicMock()
    fake_service.embed_query.return_value = [0.5, 0.5]
    resolved = MagicMock()
    resolved.model = "e5"
    resolved.dim = 2
    resolved.build_service.return_value = fake_service
    with (
        patch("app.services.memory._embeddings.get_db_context", fake_db),
        patch(
            "app.services.memory._embeddings.resolve_memory_embeddings",
            new=AsyncMock(return_value=resolved),
        ),
    ):
        out = await embeddings.embed_query_for_org(organization_id=org_id, query="invoices")
    assert out == ([0.5, 0.5], "e5", 2)
    fake_service.embed_query.assert_called_once_with("invoices")


async def test_enqueue_and_embed_pending_claims_branches() -> None:
    db = AsyncMock()
    org_id = uuid4()
    with patch(
        "app.repositories.memory_claim.get_embedding_config",
        new=AsyncMock(return_value=None),
    ):
        assert await embeddings.enqueue_claim_embedding(db, organization_id=org_id) is False
        assert await embeddings.embed_pending_claims(db, organization_id=org_id) == 0

    cfg = _config(model="e5", dim=3)
    cfg.organization_id = org_id
    claim = _claim(statement="Alpha", subject=None)
    claim.organization_id = org_id

    enqueue_mock = AsyncMock()
    with (
        patch(
            "app.repositories.memory_claim.get_embedding_config",
            new=AsyncMock(return_value=cfg),
        ),
        patch("app.services.memory._embeddings.enqueue", enqueue_mock),
    ):
        assert await embeddings.enqueue_claim_embedding(db, organization_id=org_id) is True
        assert (
            await embeddings.enqueue_claim_embedding(
                db, organization_id=org_id, claim_ids=[claim.id, claim.id]
            )
            is True
        )
    assert enqueue_mock.await_count == 2
    assert enqueue_mock.await_args_list[0].args[1] is EMBED_MEMORY_CLAIMS
    assert enqueue_mock.await_args_list[1].args[2].claim_ids == [claim.id]

    fake_service = MagicMock()
    fake_service.embed_queries.return_value = [[1.0, 0.0, 0.0]]
    resolved = MagicMock()
    resolved.build_service.return_value = fake_service
    upsert = AsyncMock(return_value=1)
    with (
        patch(
            "app.repositories.memory_claim.get_embedding_config",
            new=AsyncMock(return_value=cfg),
        ),
        patch(
            "app.repositories.memory_claim.claims_needing_embeddings",
            new=AsyncMock(return_value=[]),
        ),
    ):
        assert await embeddings.embed_pending_claims(db, organization_id=org_id) == 0

    with (
        patch(
            "app.repositories.memory_claim.get_embedding_config",
            new=AsyncMock(return_value=cfg),
        ),
        patch(
            "app.repositories.memory_claim.claims_needing_embeddings",
            new=AsyncMock(return_value=[(claim, None)]),
        ),
        patch(
            "app.services.memory._embeddings.resolve_memory_embeddings",
            new=AsyncMock(return_value=resolved),
        ),
        patch("app.repositories.memory_claim.upsert_claim_embeddings", upsert),
    ):
        assert await embeddings.embed_pending_claims(db, organization_id=org_id) == 1
    upsert.assert_awaited_once()


async def test_worker_embed_memory_claims_requeues_full_backfill_batch() -> None:
    org_id = uuid4()

    @asynccontextmanager
    async def fake_db() -> AsyncIterator[AsyncMock]:
        yield AsyncMock()

    enqueue_mock = AsyncMock(return_value=True)
    with (
        patch("app.worker.tasks.memory_tasks.get_db_context", fake_db),
        patch(
            "app.services.memory._embeddings.embed_pending_claims",
            new=AsyncMock(return_value=embeddings.EMBED_BATCH_SIZE),
        ),
        patch("app.services.memory._embeddings.enqueue_claim_embedding", enqueue_mock),
    ):
        count = await memory_tasks.embed_memory_claims(EmbedMemoryClaims(organization_id=org_id))
    assert count == embeddings.EMBED_BATCH_SIZE
    enqueue_mock.assert_awaited_once()

    enqueue_mock.reset_mock()
    with (
        patch("app.worker.tasks.memory_tasks.get_db_context", fake_db),
        patch(
            "app.services.memory._embeddings.embed_pending_claims",
            new=AsyncMock(return_value=3),
        ),
        patch("app.services.memory._embeddings.enqueue_claim_embedding", enqueue_mock),
    ):
        count = await memory_tasks.embed_memory_claims(EmbedMemoryClaims(organization_id=org_id))
    assert count == 3
    enqueue_mock.assert_not_awaited()


async def test_runtime_recall_forwards_query_embedding_when_configured() -> None:
    org_id = uuid4()
    scope = ClaimScope("org:test")
    claim = _claim()

    @asynccontextmanager
    async def fake_db() -> AsyncIterator[AsyncMock]:
        yield AsyncMock()

    recall_mock = AsyncMock(return_value=[claim])
    with (
        patch("app.services.memory._runtime.get_db_context", fake_db),
        patch(
            "app.services.memory._embeddings.embed_query_for_org",
            new=AsyncMock(return_value=([1.0, 0.0], "e5", 2)),
        ),
        patch("app.services.memory._claims.recall", recall_mock),
    ):
        views = await runtime.recall(
            organization_id=org_id,
            scopes=[scope],
            query="invoice owner",
        )
    assert len(views) == 1
    assert recall_mock.await_args.kwargs["query_embedding"] == [1.0, 0.0]
    assert recall_mock.await_args.kwargs["embedding_model"] == "e5"
    assert recall_mock.await_args.kwargs["embedding_dim"] == 2


async def test_facade_embedding_config_validation_refusals() -> None:
    db = AsyncMock()
    service = MemoryService(db)
    owner = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.OWNER)
    member = AuthContext(
        user_id=uuid4(), organization_id=owner.organization_id, role=OrgRoleName.MEMBER
    )

    with pytest.raises(AuthorizationError):
        await service.embedding_config(member)

    with pytest.raises(BadRequestError, match="not an embedding provider"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(embedding_provider="unknown", embedding_model="m"),
        )

    with pytest.raises(BadRequestError, match="vector width"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai_compatible", embedding_model="custom"
            ),
        )

    with pytest.raises(BadRequestError, match="does not serve"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai", embedding_model="not-a-model", embedding_dim=1536
            ),
        )

    with pytest.raises(BadRequestError, match="separate vault key"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="ollama",
                embedding_model="bge-m3",
                embedding_secret_id=uuid4(),
                embedding_endpoint_id=uuid4(),
            ),
        )

    with pytest.raises(BadRequestError, match="takes its address"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="ollama",
                embedding_model="bge-m3",
                embedding_base_url="http://localhost:11434/v1",
                embedding_endpoint_id=uuid4(),
            ),
        )

    with pytest.raises(BadRequestError, match="requires an active"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(embedding_provider="ollama", embedding_model="bge-m3"),
        )

    with (
        patch(
            "app.repositories.service_connection_repo.get_visible",
            new=AsyncMock(return_value=None),
        ),
        pytest.raises(BadRequestError, match="active Ollama"),
    ):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="ollama",
                embedding_model="bge-m3",
                embedding_endpoint_id=uuid4(),
            ),
        )

    with pytest.raises(BadRequestError, match="service connection does not apply"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai",
                embedding_model="text-embedding-3-small",
                embedding_endpoint_id=uuid4(),
            ),
        )

    with pytest.raises(BadRequestError, match="requires a vault key"):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai",
                embedding_model="text-embedding-3-small",
            ),
        )

    with (
        patch(
            "app.repositories.organization_secret_repo.get",
            new=AsyncMock(return_value=None),
        ),
        pytest.raises(BadRequestError, match="valid api_key"),
    ):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai",
                embedding_model="text-embedding-3-small",
                embedding_secret_id=uuid4(),
            ),
        )

    wrong_bedrock = SimpleNamespace(
        kind=SecretKind.AWS_CREDENTIALS.value, purpose="s3", endpoints=[]
    )
    with (
        patch(
            "app.repositories.organization_secret_repo.get",
            new=AsyncMock(return_value=wrong_bedrock),
        ),
        pytest.raises(BadRequestError, match="Amazon Bedrock"),
    ):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="bedrock",
                embedding_model="amazon.titan-embed-text-v2:0",
                embedding_secret_id=uuid4(),
            ),
        )

    key_for_other_host = SimpleNamespace(
        kind=SecretKind.API_KEY.value, purpose="openai", endpoints=["https://other.example/v1"]
    )
    with (
        patch(
            "app.repositories.organization_secret_repo.get",
            new=AsyncMock(return_value=key_for_other_host),
        ),
        pytest.raises(BadRequestError, match="not authorized"),
    ):
        await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai",
                embedding_model="text-embedding-3-small",
                embedding_secret_id=uuid4(),
                embedding_base_url="https://custom.openai.example/v1",
            ),
        )

    # Active custom OpenAI-compatible connection succeeds and enqueues backfill.
    endpoint = SimpleNamespace(
        kind=ServiceConnectionKind.EMBEDDING.value,
        provider="openai_compatible",
        is_active=True,
    )
    saved = _config(
        provider="openai_compatible",
        model="multilingual-e5-base",
        dim=768,
        endpoint_id=uuid4(),
    )
    saved.organization_id = owner.organization_id
    with (
        patch(
            "app.repositories.service_connection_repo.get_visible",
            new=AsyncMock(return_value=endpoint),
        ),
        patch(
            "app.repositories.memory_claim.upsert_embedding_config",
            new=AsyncMock(return_value=saved),
        ),
        patch("app.services.memory.facade.record_audit", new=AsyncMock()),
        patch(
            "app.services.memory._embeddings.enqueue_claim_embedding",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.repositories.memory_claim.count_embedding_progress",
            new=AsyncMock(return_value=(0, 5)),
        ),
    ):
        read = await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai_compatible",
                embedding_model="multilingual-e5-base",
                embedding_dim=768,
                embedding_endpoint_id=saved.embedding_endpoint_id,
            ),
        )
    assert read.embedding_dim == 768
    assert read.pending_claims == 5

    # Hosted keyed provider with valid secret succeeds and derives catalog dim automatically.
    valid_secret = SimpleNamespace(kind=SecretKind.API_KEY.value, purpose="openai", endpoints=[])
    openai_saved = _config(
        provider="openai",
        model="text-embedding-3-small",
        dim=1536,
        secret_id=uuid4(),
    )
    openai_saved.organization_id = owner.organization_id
    with (
        patch(
            "app.repositories.organization_secret_repo.get",
            new=AsyncMock(return_value=valid_secret),
        ),
        patch(
            "app.repositories.memory_claim.upsert_embedding_config",
            new=AsyncMock(return_value=openai_saved),
        ),
        patch("app.services.memory.facade.record_audit", new=AsyncMock()),
        patch(
            "app.services.memory._embeddings.enqueue_claim_embedding",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.repositories.memory_claim.count_embedding_progress",
            new=AsyncMock(return_value=(3, 0)),
        ),
    ):
        openai_read = await service.update_embedding_config(
            owner,
            MemoryEmbeddingConfigUpdate(
                embedding_provider="openai",
                embedding_model="text-embedding-3-small",
                embedding_secret_id=openai_saved.embedding_secret_id,
            ),
        )
    assert openai_read.embedding_dim == 1536
    assert openai_read.embedded_claims == 3


@asynccontextmanager
async def _client(*, role: OrgRoleName = OrgRoleName.OWNER) -> AsyncIterator[AsyncClient]:
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=role)
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def test_memory_embedding_config_routes_wired() -> None:
    expected = MemoryEmbeddingConfigRead(
        embedding_provider="ollama",
        embedding_model="bge-m3",
        embedding_dim=1024,
        embedding_endpoint_id=uuid4(),
        embedded_claims=12,
        pending_claims=0,
    )
    with patch(
        "app.services.memory.MemoryService.embedding_config",
        new=AsyncMock(return_value=expected),
    ):
        async with _client() as client:
            resp = await client.get(f"{ROOT}/embedding-config")
    assert resp.status_code == 200
    assert resp.json()["embedding_model"] == "bge-m3"

    with patch(
        "app.services.memory.MemoryService.update_embedding_config",
        new=AsyncMock(return_value=expected),
    ):
        async with _client() as client:
            resp = await client.put(
                f"{ROOT}/embedding-config",
                json={
                    "embedding_provider": "ollama",
                    "embedding_model": "bge-m3",
                    "embedding_endpoint_id": str(expected.embedding_endpoint_id),
                },
            )
    assert resp.status_code == 200
    assert resp.json()["embedding_dim"] == 1024

    delete_mock = AsyncMock(return_value=None)
    with patch("app.services.memory.MemoryService.delete_embedding_config", delete_mock):
        async with _client() as client:
            resp = await client.delete(f"{ROOT}/embedding-config")
    assert resp.status_code == 204
    delete_mock.assert_awaited_once()
