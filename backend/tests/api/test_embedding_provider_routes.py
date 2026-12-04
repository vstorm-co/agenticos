"""Moving a collection's embeddings to another provider, over the wire.

The model is fixed by the vectors already stored, so `PATCH /kb/{id}` has never
taken one and still does not. The provider is not fixed - the same model at the
same width produces vectors in the same space wherever it is served from - and
until this it could not be changed either: every request went to `openrouter.ai`,
hardcoded in `EmbeddingService`, so an organization holding an OpenAI key had no
way to use it and a rotated key meant re-ingesting the collection.

Routes rather than the service alone, because two halves of it are route-shaped:
the refusal has to arrive in the shape a form marks its inputs from, and the
catalog the form is built out of has to be what the deployment will actually act
on.
"""

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import Visibility
from app.main import app
from app.services.knowledge_base import KnowledgeBaseService
from app.services.rag import embedding_providers

pytestmark = pytest.mark.anyio

_ORGANIZATION = uuid.uuid4()
_KB_ID = uuid.UUID("2b1c4f8e-6a77-4d2e-9f31-5c8ab0d17e64")
_V1 = settings.API_V1_STR


@pytest.fixture(autouse=True)
def caller() -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: AuthContext(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION,
        role=OrgRoleName.OWNER.value,
        is_app_admin=False,
    )
    yield
    app.dependency_overrides.clear()


def _collection(**overrides: Any) -> KnowledgeBase:
    """A row as the response schema will read it, never inserted.

    `is_default` and `created_at` are server defaults, so a row built in memory
    holds `None` for both and `KnowledgeBaseRead` refuses it - a 500 about the
    fixture rather than about the code under test.
    """
    return KnowledgeBase(
        is_default=False,
        created_at=datetime(2026, 8, 22, tzinfo=UTC),
        id=_KB_ID,
        name="Handbook",
        collection_name="handbook",
        scope=KBScope.ORG.value,
        organization_id=_ORGANIZATION,
        owner_user_id=None,
        visibility=Visibility.ORG.value,
        ingestion_config={},
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        embedding_provider="openrouter",
        **overrides,
    )


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> KnowledgeBase:
    """The real service over a stubbed row, so the validation under test runs."""
    row = _collection()
    monkeypatch.setattr(KnowledgeBaseService, "get_for_write", AsyncMock(return_value=row))
    monkeypatch.setattr("app.repositories.knowledge_base_repo.update", AsyncMock(return_value=row))
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: KnowledgeBaseService(
        MagicMock()
    )
    return row


class TestWhatTheCatalogOffers:
    async def test_the_models_are_grouped_by_the_provider_that_serves_them(
        self, client: AsyncClient
    ):
        """A flat list of every model this build knows a *width* for is what the
        create form used to be built from - so it offered sentence-transformer
        weights nothing here can call, whose first document failed to index."""
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        providers = {entry["provider"]: entry for entry in body["providers"]}
        assert {"openrouter", "openai", "bedrock", "mistral"} <= set(providers)
        assert {"google/gemini-embedding-2", "google/gemini-embedding-001"} <= {
            item["model"] for item in providers["openrouter"]["models"]
        }
        assert providers["bedrock"]["secret_kind"] == "aws_credentials"
        assert all(entry["models"] or entry["any_model"] for entry in body["providers"])

    async def test_the_ids_of_one_model_share_a_family(self, client: AsyncClient):
        """What the Embeddings dialog offers an existing collection: another ID of
        its own model, and nothing else."""
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        bedrock = next(entry for entry in body["providers"] if entry["provider"] == "bedrock")
        family = {item["model"]: item["family"] for item in bedrock["models"]}
        assert {
            family[model]
            for model in (
                "cohere.embed-v4:0",
                "eu.cohere.embed-v4:0",
                "us.cohere.embed-v4:0",
                "global.cohere.embed-v4:0",
            )
        } == {"cohere.embed-v4:0"}
        assert family["cohere.embed-english-v3"] == "cohere.embed-english-v3"

    async def test_no_provider_is_offered_as_the_deployments_key(self, client: AsyncClient):
        """There is no deployment-wide embedding key, so the catalog carries
        nothing for the form to offer as one: every collection names a vault
        key of its own, and the response says which providers and models it
        may name it for."""
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        assert "default_provider" not in body
        assert all("deployment_key" not in entry for entry in body["providers"])

    async def test_each_provider_says_whether_it_takes_a_key(self, client: AsyncClient):
        """The form hides the key select for a keyless endpoint rather than
        asking for a key nothing will send, so the answer carries the flag."""
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        assert {entry["keyless"] for entry in body["providers"]} == {True, False}

    async def test_the_keyless_provider_is_offered_and_says_so(self, client: AsyncClient):
        """Its address is a service connection the collection names, so the form
        offers a service select where it would offer a key select."""
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        ollama = next(entry for entry in body["providers"] if entry["provider"] == "ollama")
        assert ollama["keyless"] is True
        assert {model["model"] for model in ollama["models"]} >= {"nomic-embed-text", "bge-m3"}

    async def test_the_listing_marks_the_custom_provider_as_any_model(self, client: AsyncClient):
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        by_name = {entry["provider"]: entry for entry in body["providers"]}
        assert by_name["openai_compatible"]["any_model"] is True
        assert by_name["openai_compatible"]["models"] == []
        assert by_name["openai"]["any_model"] is False

    async def test_there_is_no_deployment_default_model_in_the_answer(self, client: AsyncClient):
        body = (await client.get(f"{_V1}/rag/embedding-models")).json()

        assert "default" not in body


@pytest.mark.usefixtures("kb_contents_unread")
class TestMovingACollection:
    async def test_a_move_to_a_keyed_provider_needs_its_key_in_the_same_request(
        self, client: AsyncClient, service: KnowledgeBase
    ):
        """The base holds no key of its own to carry over, so a move onto a
        provider that bills a key names the one that pays, or is refused on it."""
        response = await client.patch(
            f"{_V1}/kb/{_KB_ID}",
            json={"embedding_provider": "openai"},
        )

        assert response.status_code == 400
        fields = response.json()["error"]["details"]["fields"]
        assert fields[0]["field"] == "embedding_secret_id"

    async def test_a_provider_this_build_does_not_offer_names_the_field(
        self, client: AsyncClient, service: KnowledgeBase
    ):
        """In the shape `fieldProblems` reads, so the select that named it is the
        thing marked - not a toast about a collection somebody has to re-find."""
        response = await client.patch(
            f"{_V1}/kb/{_KB_ID}", json={"embedding_provider": "a-vendor-we-cannot-call"}
        )

        assert response.status_code == 400
        fields = response.json()["error"]["details"]["fields"]
        assert fields[0]["field"] == "embedding_provider"

    async def test_a_model_the_provider_does_not_serve_at_this_width_is_refused(
        self, client: AsyncClient, service: KnowledgeBase
    ):
        """A catalog collection's model and width are fixed by the vectors already
        in it; a patch naming another is refused on the provider, not ignored."""
        response = await client.patch(
            f"{_V1}/kb/{_KB_ID}", json={"embedding_model": "text-embedding-3-large"}
        )

        assert response.status_code == 400
        assert response.json()["error"]["details"]["fields"][0]["field"] == "embedding_provider"
        assert service.embedding_model == "text-embedding-3-small"


class TestWhatAnEndpointServes:
    """`GET /rag/embedding-models/{provider}` - the models a custom endpoint lists.

    OpenRouter's EU endpoint serves three embedding models and none of OpenAI's,
    so a form offering the whole catalog created collections whose every upload
    failed with "No endpoints found supporting your data region".
    """

    _URL = f"{_V1}/rag/embedding-models/openrouter"

    async def test_the_endpoints_own_listing_narrows_the_catalog(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        entry = embedding_providers.get("openrouter")
        assert entry is not None
        served = tuple(m for m in entry.models if m.model == "mistralai/mistral-embed-2312")
        asked = AsyncMock(return_value=served)
        monkeypatch.setattr(embedding_providers, "models_at", asked)

        response = await client.get(
            self._URL, params={"base_url": "https://eu.openrouter.ai/api/v1"}
        )

        assert response.status_code == 200
        assert response.json() == {
            "provider": "openrouter",
            "models": [
                {
                    "model": "mistralai/mistral-embed-2312",
                    "dim": 1024,
                    "family": "mistralai/mistral-embed-2312",
                }
            ],
            "source": "live",
        }
        assert asked.await_args.args[1] == "https://eu.openrouter.ai/api/v1"

    async def test_an_endpoint_that_cannot_be_asked_answers_with_the_catalog(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """Unconfirmed rather than empty, and labelled so the form can say so."""
        monkeypatch.setattr(embedding_providers, "models_at", AsyncMock(return_value=None))

        body = (
            await client.get(self._URL, params={"base_url": "https://eu.openrouter.ai/api/v1"})
        ).json()

        entry = embedding_providers.get("openrouter")
        assert entry is not None
        assert body["source"] == "curated"
        assert [m["model"] for m in body["models"]] == [m.model for m in entry.models]

    async def test_only_openrouter_takes_a_custom_endpoint(self, client: AsyncClient):
        response = await client.get(
            f"{_V1}/rag/embedding-models/openai", params={"base_url": "https://x.example/v1"}
        )

        assert response.status_code == 400
        assert response.json()["error"]["details"]["fields"][0]["field"] == "embedding_base_url"

    async def test_an_address_that_is_not_an_endpoint_is_refused_on_the_field(
        self, client: AsyncClient
    ):
        response = await client.get(self._URL, params={"base_url": "file:///etc/passwd"})

        assert response.status_code == 400
        assert response.json()["error"]["details"]["fields"][0]["field"] == "embedding_base_url"

    async def test_asking_needs_the_authority_setting_an_endpoint_needs(self, client: AsyncClient):
        """It is an outbound request to an address the caller chose."""
        app.dependency_overrides[deps.get_auth_context] = lambda: AuthContext(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION,
            role=OrgRoleName.MEMBER.value,
            is_app_admin=False,
        )

        response = await client.get(
            self._URL, params={"base_url": "https://eu.openrouter.ai/api/v1"}
        )

        assert response.status_code == 403
