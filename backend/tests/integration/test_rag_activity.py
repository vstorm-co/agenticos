"""An original, a vision request and an embedding batch through the Activity API."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from pydantic_ai.usage import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.budget import SpendLedger, metered_by
from app.api import deps
from app.core.blocking import run_blocking_settled
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization import Organization
from app.db.models.rag_document import RAGDocument
from app.db.models.rag_model_call import RagModelCall
from app.db.models.user import User
from app.main import app
from app.repositories import rag_model_call as calls
from app.services.authz.types import Credential, Execution, Principal
from app.services.rag.activity import capture_calls, document_source, single_call
from app.services.rag.embeddings import OpenAIEmbeddingProvider
from app.services.rag.image_describer import PydanticAIImageDescriber
from app.services.retention import RetentionService, SweepResult
from tests.embedding_responses import embedding_response

pytestmark = pytest.mark.anyio


async def test_private_activity_rechecks_access_and_cascades(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Test", slug=f"rag-{uuid4().hex}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    kb = KnowledgeBase(
        name="Manual",
        embedding_model="text-embedding-3-small",
        embedding_dim=2,
        collection_name="manual",
        owner_user_id=user.id,
        organization_id=org.id,
        scope="personal",
    )
    db.add(kb)
    await db.flush()
    doc = RAGDocument(
        filename="manual.pdf",
        collection_name="manual",
        filesize=20,
        filetype="pdf",
        organization_id=org.id,
        knowledge_base_id=kb.id,
    )
    db.add(doc)
    await db.commit()
    ctx = Principal(
        user_id=user.id,
        organization_id=org.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, deps.get_auth_context, lambda: ctx)
    ledger = SpendLedger(organization_id=org.id)
    embedder = OpenAIEmbeddingProvider(model="text-embedding-3-small", api_key="fake-test-key")
    embedder._client = MagicMock()
    embedder._client.embeddings.with_raw_response.create.return_value = embedding_response(
        [[0.1, 0.2], [0.2, 0.3]], prompt_tokens=9
    )
    describer = PydanticAIImageDescriber(
        MagicMock(model_name="gpt-4.1", system="openai"),
        prompt="Describe.",
        model_settings={"temperature": 0.1, "extra_headers": {"Authorization": "fake-test-key"}},
    )
    with metered_by(ledger), document_source(org.id, doc.id):
        with patch("pydantic_ai.Agent") as agent:
            agent.return_value.run = AsyncMock(
                return_value=MagicMock(
                    output="Two bicycles.",
                    usage=RunUsage(input_tokens=42, output_tokens=3, requests=1),
                )
            )
            await describer.describe(b"png")
        async with capture_calls("embedding", knowledge_base_id=kb.id):
            await run_blocking_settled(
                embedder.embed_queries, ["First paragraph", "Second paragraph"]
            )
    assert len(ledger.entries) == 2
    path = "/api/v1/runs/rag"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        listing = await client.get(path)
        assert listing.status_code == 200, listing.text[:300]
        assert listing.json()["total"] == 2
        embedded, picture = listing.json()["items"]
        assert "request" not in embedded and "Two bicycles" not in listing.text
        assert embedded["input_count"] == 2 and embedded["input_tokens"] == 9
        assert picture["operation"] == "image_description" and picture["output_tokens"] == 3
        assert picture["document_name"] == "manual.pdf"
        assert picture["document_id"] == str(doc.id)
        start = datetime.now(UTC)
        page = await client.get(
            path,
            params={
                "operation": "embedding",
                "started_from": (start - timedelta(hours=1)).isoformat(),
                "started_to": start.isoformat(),
            },
        )
        assert page.json()["items"] == [embedded]
        export = await client.get(path + "/export", params=page.request.url.params)
        assert export.status_code == 200
        assert export.headers["content-type"].startswith("text/csv")
        assert embedded["id"] in export.text and picture["id"] not in export.text
        assert "request" not in export.text and "fake-test-key" not in export.text
        assert "manual.pdf" in export.text and "input_tokens" in export.text
        assert (await client.get(path, params={"limit": 1, "skip": 1})).json()["items"] == [picture]
        assert (await client.get(path, params={"operation": "other"})).status_code == 422
        image_url = path + "/" + picture["id"]
        data = await client.get(image_url)
        assert "fake-test-key" not in data.text
        assert data.json()["request"] == {
            "prompt": "Describe.",
            "settings": {"temperature": 0.1},
            "image": "data:image/png;base64,cG5n",
        }
        assert data.json()["response"] == "Two bicycles."
        detail = (await client.get(path + "/" + embedded["id"])).json()
        assert detail["request"]["input"] == ["First paragraph", "Second paragraph"]
        assert detail["response"] == [[0.1, 0.2], [0.2, 0.3]]
        own_page, own_count = await calls.list_calls(
            db,
            organization_id=org.id,
            bases=[kb.id],
            own_run_user_id=user.id,
            since=None,
            until=None,
            operation=None,
            skip=0,
            limit=10,
        )
        assert len(own_page) == own_count == 2
        ctx = Principal(
            user_id=user.id,
            organization_id=uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        assert (await client.get(path)).json()["total"] == 0
        assert (await client.get(image_url)).status_code == 404
        ctx = Principal(
            user_id=uuid4(),
            organization_id=org.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        assert (await client.get(path)).json()["total"] == 0
        assert (await client.get(image_url)).status_code == 404
        ctx = Principal.anonymous(org.id)
        assert (await client.get(path)).status_code == 403
        assert (await client.get(image_url)).status_code == 403
    await db.delete(doc)
    await db.flush()
    assert (
        await db.scalar(select(RagModelCall.id).where(RagModelCall.organization_id == org.id))
        is None
    )


async def test_run_retention_removes_standalone_calls(db: AsyncSession) -> None:
    user = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Test", slug=f"rag-{uuid4().hex}", created_by_user_id=user.id)
    db.add(org)
    await db.commit()
    async with single_call(
        "embedding_probe", "test", "mock", {"input": ["sample"]}, organization_id=org.id
    ):
        pass
    now = datetime.now(UTC)
    assert await calls.delete_expired(db, organization_id=uuid4(), cutoff=now, limit=1) == 0
    sweep = SweepResult(organization_id=org.id)
    await RetentionService(db)._purge("runs", sweep, cutoff=now)
    assert sweep.removed["rag_model_calls"] == 1
