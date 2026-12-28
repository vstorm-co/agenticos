"""The RAG search route builds the tenant scope and carries business filters.

The security-bearing part is that the scope is built from the caller's context
after collection access resolves, never from the request body - so a supplied
filter can only narrow. These pin: the structured filters reach the service under
the caller's own tenant, a smuggled tenant key is rejected, the deprecated filter
string folds into parent_doc_id or is refused, and the facet read is tenant
scoped and omits absent values.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import Visibility
from app.main import app
from app.services.rag.document_lookup import DocumentChoiceError, Reading
from app.services.rag.editions import CurrentFile, OlderEdition
from app.services.rag.filters import DocumentSelection, TenantScope
from app.services.rag.models import SearchResult
from tests.retrieval_fakes import reads_everything

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORGANIZATION = uuid.uuid4()
_CALLER = uuid.uuid4()
_SEARCH = f"{settings.API_V1_STR}/rag/search"


@pytest.fixture(autouse=True)
def caller() -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: AuthContext(
        user_id=_CALLER,
        organization_id=_ORGANIZATION,
        role=OrgRoleName.OWNER.value,
        is_app_admin=False,
    )


def _kb(name: str) -> KnowledgeBase:
    return KnowledgeBase(
        id=uuid.uuid4(),
        name=name,
        collection_name=name,
        scope=KBScope.ORG.value,
        organization_id=_ORGANIZATION,
        owner_user_id=None,
        visibility=Visibility.ORG.value,
        ingestion_config={},
        embedding_model="text-embedding-3-large",
        embedding_dim=3072,
    )


@pytest.fixture
def access() -> MagicMock:
    stub = MagicMock()
    stub.readable_all = AsyncMock(side_effect=lambda _ctx, names: [_kb(n) for n in names])
    stub.readable = AsyncMock(side_effect=lambda _ctx, name: _kb(name))
    app.dependency_overrides[deps.get_collection_access_service] = lambda: stub
    return stub


@pytest.fixture
def retrieval() -> MagicMock:
    stub = MagicMock()
    stub.retrieve = AsyncMock(return_value=[])
    stub.reading = AsyncMock(side_effect=reads_everything)
    stub.retrieve_multi = AsyncMock(return_value=[])
    app.dependency_overrides[deps.get_retrieval_service] = lambda: stub
    return stub


@pytest.fixture(autouse=True)
def usage() -> MagicMock:
    stub = MagicMock()
    stub.record_searches = AsyncMock()
    app.dependency_overrides[deps.get_usage_service] = lambda: stub
    return stub


class TestUseRecorded:
    async def test_a_search_that_answers_records_each_base_it_read(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock, usage: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH, json={"query": "x", "collection_names": ["handbook", "faq"]}
        )

        assert resp.status_code == 200
        organization_id, bases = usage.record_searches.await_args.args
        assert organization_id == _ORGANIZATION
        assert [base.collection_name for base in bases] == ["handbook", "faq"]
        assert usage.record_searches.await_args.kwargs == {"user_id": _CALLER}

    async def test_a_search_that_fails_records_nothing(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock, usage: MagicMock
    ) -> None:
        retrieval.retrieve.side_effect = RuntimeError("store down")

        with pytest.raises(RuntimeError):
            await client.post(_SEARCH, json={"query": "x", "collection_name": "handbook"})

        usage.record_searches.assert_not_awaited()


class TestScopeAndFilters:
    async def test_the_scope_is_the_callers_own_tenant(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(_SEARCH, json={"query": "x", "collection_name": "handbook"})
        assert resp.status_code == 200
        scope = retrieval.retrieve.await_args.kwargs["scope"]
        assert isinstance(scope, TenantScope)
        assert scope.organization_id == _ORGANIZATION

    async def test_business_filters_reach_the_service_and_cannot_set_tenant(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH,
            json={
                "query": "x",
                "collection_name": "handbook",
                "filters": {"source": ["upload"], "document_type": ["pdf"]},
            },
        )
        assert resp.status_code == 200
        kwargs = retrieval.retrieve.await_args.kwargs
        assert kwargs["filters"].source == ["upload"]
        assert kwargs["filters"].document_type == ["pdf"]
        # The tenant is still the caller's own, not anything from the body.
        assert kwargs["scope"].organization_id == _ORGANIZATION

    async def test_a_smuggled_tenant_key_is_rejected(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH,
            json={
                "query": "x",
                "collection_name": "handbook",
                "filters": {"organization_id": str(uuid.uuid4())},
            },
        )
        assert resp.status_code == 422
        retrieval.retrieve.assert_not_awaited()

    async def test_an_empty_business_list_is_rejected(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH,
            json={"query": "x", "collection_name": "handbook", "filters": {"source": []}},
        )
        assert resp.status_code == 422

    async def test_several_collections_use_the_multi_path_with_a_scope_each(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        """One scope per name, and no shared default to fall back to: every
        collection the route names is one it resolved and authorized a base for,
        so the map covers all of them."""
        resp = await client.post(
            _SEARCH,
            json={"query": "x", "collection_names": ["a", "b"]},
        )
        assert resp.status_code == 200
        kwargs = retrieval.retrieve_multi.await_args.kwargs
        assert set(kwargs["scopes"]) == set(kwargs["collection_names"])
        assert all(scope.organization_id == _ORGANIZATION for scope in kwargs["scopes"].values())


class TestLegacyFilterShim:
    async def test_a_full_match_string_folds_into_parent_doc_id(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH,
            json={"query": "x", "collection_name": "handbook", "filter": 'parent_doc_id == "d1"'},
        )
        assert resp.status_code == 200
        assert retrieval.retrieve.await_args.kwargs["filters"].parent_doc_id == "d1"

    async def test_any_other_string_is_refused(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH,
            json={"query": "x", "collection_name": "handbook", "filter": 'filetype == "pdf"'},
        )
        assert resp.status_code == 400
        retrieval.retrieve.assert_not_awaited()

    async def test_supplying_both_sources_is_a_conflict(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        resp = await client.post(
            _SEARCH,
            json={
                "query": "x",
                "collection_name": "handbook",
                "filter": 'parent_doc_id == "a"',
                "filters": {"parent_doc_id": "b"},
            },
        )
        assert resp.status_code == 400


class TestFilterValuesFacet:
    async def test_the_facet_is_tenant_scoped_and_returns_present_values(
        self, client: AsyncClient, access: MagicMock
    ) -> None:
        store = MagicMock()
        store.distinct_metadata_values = AsyncMock(
            return_value={"organizational_unit": ["legal", "sales"]}
        )
        app.dependency_overrides[deps.get_vectorstore] = lambda: store

        resp = await client.get(f"{settings.API_V1_STR}/rag/collections/handbook/filter-values")
        assert resp.status_code == 200
        assert resp.json()["organizational_unit"] == ["legal", "sales"]
        scope = store.distinct_metadata_values.await_args.args[2]
        assert isinstance(scope, TenantScope)
        assert scope.organization_id == _ORGANIZATION


class TestCitedPage:
    """Each result carries the page a citation may name, by the backend's one rule (#2489)."""

    async def test_a_paged_format_keeps_its_page_and_a_markdown_file_has_none(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        retrieval.retrieve.return_value = [
            SearchResult(
                content="Vacations are requested through the portal.",
                score=0.9,
                metadata={"filename": "handbook.pdf", "filetype": "pdf", "page_num": 12},
                parent_doc_id="vec-1",
            ),
            SearchResult(
                content="# Install",
                score=0.8,
                metadata={"filename": "capabilities.pl.md", "filetype": "md", "page_num": 1},
                parent_doc_id="vec-2",
            ),
        ]
        resp = await client.post(_SEARCH, json={"query": "x", "collection_name": "handbook"})
        assert resp.status_code == 200
        pdf, markdown = resp.json()["results"]
        assert pdf["page"] == 12
        assert markdown["page"] is None
        # The stored number is still there for whatever reads it as structure.
        assert markdown["metadata"]["page_num"] == 1


class TestOneDocument:
    async def test_a_document_and_edition_reach_the_lookup_and_older_ones_are_answered(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        only = DocumentSelection(only=frozenset({"current"}))
        older = OlderEdition(
            "old", "House rules", "2024", (CurrentFile("current", "now.pdf", "2026"),)
        )
        retrieval.reading = AsyncMock(
            return_value=Reading(
                selections={"handbook": only}, older=(older,), document="House rules"
            )
        )
        body = {"query": "x", "collection_name": "handbook", "document": "house", "edition": "B"}
        resp = await client.post(_SEARCH, json=body)
        assert resp.status_code == 200
        asked = retrieval.reading.await_args.kwargs
        assert (asked["document"], asked["edition"]) == ("house", "B")
        assert retrieval.retrieve.await_args.kwargs["selection"] == only
        assert resp.json()["older_editions"] == {
            "documents": [{"document": "House rules", "editions": ["2024"], "more": 0}],
            "more": 0,
        }

    async def test_a_name_that_fits_no_document_is_a_400_with_the_names(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        retrieval.reading = AsyncMock(
            side_effect=DocumentChoiceError("No document has that name.", names=["House rules"])
        )
        resp = await client.post(_SEARCH, json={"query": "x", "document": "huose"})
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"
        assert resp.json()["error"]["details"]["names"] == ["House rules"]
        retrieval.retrieve.assert_not_awaited()

    @pytest.mark.security
    async def test_the_selection_itself_cannot_be_sent(
        self, client: AsyncClient, access: MagicMock, retrieval: MagicMock
    ) -> None:
        body = {"query": "x", "filters": {"selection": {"only": ["somebody else's"]}}}
        assert (await client.post(_SEARCH, json=body)).status_code == 422
