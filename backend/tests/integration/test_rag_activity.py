"""An original, a vision request and an embedding batch through the Activity API."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic_ai.usage import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.budget import SpendLedger, metered_by
from app.api import deps
from app.core.blocking import run_blocking_settled
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunOrder, RunStatus, RunSurface
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization import Organization
from app.db.models.rag_document import RAGDocument
from app.db.models.rag_model_call import RagModelCall
from app.db.models.user import User
from app.main import app
from app.repositories import rag_model_call as calls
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
    ctx = AuthContext(user_id=user.id, organization_id=org.id, role="owner")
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
    feed = "/api/v1/runs/feed"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        listing = await client.get(feed)
        assert listing.status_code == 200, listing.text[:300]
        assert listing.json()["total"] == 2
        embedded, picture = [item["call"] for item in listing.json()["items"]]
        assert "request" not in embedded and "Two bicycles" not in listing.text
        assert embedded["input_count"] == 2 and embedded["input_tokens"] == 9
        assert picture["operation"] == "image_description" and picture["output_tokens"] == 3
        assert picture["document_name"] == "manual.pdf"
        assert picture["document_id"] == str(doc.id)
        start = datetime.now(UTC)
        page = await client.get(
            feed,
            params={
                "operation": "embedding",
                "started_from": (start - timedelta(hours=1)).isoformat(),
                "started_to": start.isoformat(),
            },
        )
        assert page.json()["items"] == [{"kind": "call", "call": embedded}]
        export = await client.get(path + "/export", params=page.request.url.params)
        assert export.status_code == 200
        assert export.headers["content-type"].startswith("text/csv")
        assert embedded["id"] in export.text and picture["id"] not in export.text
        assert "request" not in export.text and "fake-test-key" not in export.text
        assert "manual.pdf" in export.text and "input_tokens" in export.text
        second = await client.get(feed, params={"limit": 1, "skip": 1})
        assert second.json()["items"] == [{"kind": "call", "call": picture}]
        assert (await client.get(feed, params={"operation": "other"})).status_code == 422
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
        ctx = AuthContext(user_id=user.id, organization_id=uuid4(), role="owner")
        assert (await client.get(feed)).json()["total"] == 0
        assert (await client.get(image_url)).status_code == 404
        ctx = AuthContext(user_id=uuid4(), organization_id=org.id, role="owner")
        assert (await client.get(feed)).json()["total"] == 0
        assert (await client.get(image_url)).status_code == 404
        ctx = AuthContext.anonymous(org.id)
        assert (await client.get(feed)).status_code == 403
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


async def test_runs_and_calls_share_one_order_across_pages(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Test", slug=f"feed-{uuid4().hex}", created_by_user_id=user.id)
    other = Organization(name="Other", slug=f"feed-{uuid4().hex}", created_by_user_id=user.id)
    db.add_all([org, other])
    await db.flush()
    ours, theirs = (
        Agent(organization_id=owner.id, name="Helper", slug="helper") for owner in (org, other)
    )
    db.add_all([ours, theirs])
    await db.flush()
    start = datetime(2026, 12, 1, 9, tzinfo=UTC)

    def run(
        agent: Agent, minute: int, seconds: int | None, cost: str, parent: UUID | None = None
    ) -> AgentRun:
        began = start + timedelta(minutes=minute)
        return AgentRun(
            organization_id=agent.organization_id,
            agent_id=agent.id,
            user_id=user.id,
            parent_run_id=parent,
            status=(RunStatus.RUNNING if seconds is None else RunStatus.COMPLETED).value,
            started_at=began,
            ended_at=None if seconds is None else began + timedelta(seconds=seconds),
            input_tokens=100,
            output_tokens=50,
            cost_usd=Decimal(cost),
        )

    def call(minute: int, ms: int, cost: str | None, tokens: int | None) -> RagModelCall:
        return RagModelCall(
            organization_id=org.id,
            started_at=start + timedelta(minutes=minute),
            duration_ms=ms,
            operation="search_embedding",
            provider="test",
            model="mock",
            input_count=1,
            input_tokens=tokens,
            cost_usd=None if cost is None else Decimal(cost),
            truncated=False,
            payload=b"",
        )

    done, going = run(ours, 0, 5, "0.20"), run(ours, 2, None, "0")
    cheap, unpriced = call(1, 9000, "0.01", 400), call(3, 40, None, None)
    db.add_all([done, going, cheap, unpriced, run(theirs, 4, 1, "9")])
    await db.flush()
    db.add(run(ours, 5, 1, "0.1", parent=done.id))
    await db.commit()
    ctx = AuthContext(user_id=user.id, organization_id=org.id, role="owner")
    monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, deps.get_auth_context, lambda: ctx)

    path = "/api/v1/runs/feed"
    everything = {str(row.id) for row in (done, going, cheap, unpriced)}
    # Rows with nothing to sort by come last in both directions, never as zero.
    falling = {
        RunOrder.STARTED_AT: [unpriced, going, cheap, done],
        RunOrder.DURATION: [cheap, done, unpriced],
        RunOrder.COST: [done, cheap],
        RunOrder.TOKENS: [cheap, done],
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for order, rows in falling.items():
            for descending, expected in ((True, rows), (False, rows[::-1])):
                seen: list[str] = []
                for skip in (0, 2):
                    params = {"order_by": order.value, "descending": str(descending)}
                    page = await client.get(path, params={**params, "skip": skip, "limit": 2})
                    assert page.status_code == 200, page.text[:300]
                    assert page.json()["total"] == 4
                    seen += [item[item["kind"]]["id"] for item in page.json()["items"]]
                assert seen[: len(expected)] == [str(row.id) for row in expected]
                assert set(seen) == everything and len(seen) == 4
        only = await client.get(path, params={"operation": "vision"})
        assert only.json() == {"items": [], "total": 0, "background_left_out": None}
        window = {
            "started_from": (start + timedelta(minutes=1)).isoformat(),
            "started_to": (start + timedelta(minutes=2)).isoformat(),
        }
        narrowed = await client.get(path, params=window)
        assert [item["kind"] for item in narrowed.json()["items"]] == ["run", "call"]
        assert narrowed.json()["background_left_out"] is None

        looked = run(ours, 6, 1, "0.05")
        looked.surface = RunSurface.FOLLOW_UPS.value
        db.add(looked)
        await db.commit()
        quiet = (await client.get(path, params={"include_background": "false"})).json()
        assert {item[item["kind"]]["id"] for item in quiet["items"]} == everything
        assert quiet["total"] == 4
        assert quiet["background_left_out"]["run_count"] == 1
        assert Decimal(quiet["background_left_out"]["cost_usd"]) == Decimal("0.05")
        assert (await client.get(path)).json()["total"] == 5
