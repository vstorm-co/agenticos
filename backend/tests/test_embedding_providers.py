"""The catalog of providers a collection can embed through.

Every entry is a claim this build will act on: an address it will POST a
credential to, and a set of models it will let a collection be created at. So
the file is checked the way `image_models.json` is - a provider that cannot be
keyed, or a model whose width nothing else agrees with, is an entry that fails
on its first document rather than at import.
"""

from unittest.mock import AsyncMock

import pytest

from app.core import secret_purposes
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import SecretKind
from app.services import model_catalog
from app.services.ingestion_config import chosen_embedding
from app.services.model_catalog import CatalogModel
from app.services.rag import embedding_providers
from app.services.rag.embedding_providers import EmbeddingModelEntry


class TestTheCatalog:
    def test_no_provider_claims_a_deployment_key(self):
        """There is no deployment-wide embedding credential: every collection
        pays with a vault key of its own, so the catalog states addresses and
        models and nothing about whose key applies where."""
        for entry in embedding_providers.providers():
            assert not hasattr(entry, "deployment_key")

    def test_every_keyed_provider_is_a_purpose_a_key_can_be_stored_for(self):
        """A collection's key is a vault entry whose purpose is the provider id.
        A provider nothing can be keyed for is a provider no collection could
        ever pay for. A keyless one is paid by nobody, so it needs no purpose."""
        purposes = {entry.id: entry.kind for entry in secret_purposes.all_purposes()}
        for entry in embedding_providers.providers():
            if not entry.keyless:
                assert purposes[entry.provider] == entry.secret_kind

    def test_a_keyed_provider_states_a_vendor_address_and_a_keyless_one_states_none(self):
        """The file cannot know where somebody's Ollama runs, so a keyless entry
        carries no address - the collection names a service connection that does; a
        keyed entry is a vendor across the internet, reached over TLS. The custom
        entry is neither: its connection holds the address."""
        for entry in embedding_providers.providers():
            if entry.via_connection or entry.secret_kind == SecretKind.AWS_CREDENTIALS:
                assert entry.base_url is None
            else:
                assert entry.base_url is not None
                assert entry.base_url.startswith("https://")

    def test_every_listed_model_can_be_selected_at_its_advertised_width(self):
        for entry in embedding_providers.providers():
            for model in entry.models:
                assert chosen_embedding(model.model) == (model.model, model.dim)


class TestAKeylessProvider:
    def test_is_offered_and_carries_no_address_of_its_own(self):
        """A collection on it names a service connection for the address (#1632)."""
        offered = embedding_providers.get("ollama")

        assert offered is not None
        assert offered.keyless
        assert offered.base_url is None
        assert offered.serves("nomic-embed-text", 768)

    def test_a_keyed_provider_is_reached_at_the_catalogs_address(self):
        entry = embedding_providers.require("openrouter", model="text-embedding-3-small", dim=1536)

        assert entry.base_url == "https://openrouter.ai/api/v1"
        assert not entry.keyless


class TestTheFirstEntry:
    def test_the_first_entry_is_openrouter_and_reordering_it_is_a_decision(self):
        """`first()` is what `POST /rag/collections/{name}` records for a
        collection created with no say in the matter. The file's order is
        load-bearing for those rows, so a reorder fails here by name rather
        than quietly changing what a legacy collection embeds through."""
        assert embedding_providers.first().provider == "openrouter"
        assert embedding_providers.first() == embedding_providers.providers()[0]

    def test_the_legacy_route_starts_a_row_on_a_keyed_provider_not_the_keyless_one(self):
        """The keyless entry is last in the file on purpose: a legacy row is
        org-scoped and waits for a key, and the first entry is the one it waits
        for a key *for*."""
        assert not embedding_providers.first().keyless


class TestTheCustomProvider:
    def test_the_custom_provider_is_appended_last_and_first_is_unchanged(self):
        assert embedding_providers.providers()[-1].provider == "openai_compatible"
        assert embedding_providers.first().provider == "openrouter"

    def test_the_custom_provider_serves_any_model_at_a_width_from_1_to_4000(self):
        entry = embedding_providers.get("openai_compatible")

        assert entry is not None
        assert entry.any_model and entry.via_connection and not entry.keyless
        assert entry.serves("my-embed", 1)
        assert entry.serves("x", 4000)
        assert not entry.serves("x", 0)
        assert not entry.serves("x", 4001)
        assert not entry.serves("", 768)

    def test_a_catalog_provider_still_refuses_an_unknown_model(self):
        with pytest.raises(BadRequestError):
            embedding_providers.require("openai", model="my-embed", dim=1024)

    def test_requiring_the_custom_provider_accepts_a_typed_model(self):
        assert (
            embedding_providers.require("openai_compatible", model="corp", dim=1024).provider
            == "openai_compatible"
        )

    def test_only_a_provider_with_no_address_of_its_own_is_reached_through_a_connection(self):
        assert [e.provider for e in embedding_providers.providers() if e.via_connection] == [
            "ollama",
            "openai_compatible",
        ]


class TestRequiringOne:
    def test_a_provider_that_serves_the_model_at_its_width_is_returned(self):
        entry = embedding_providers.require("openai", model="text-embedding-3-small", dim=1536)

        assert entry.provider == "openai"
        assert entry.base_url == "https://api.openai.com/v1"

    def test_an_id_this_build_does_not_offer_is_refused_on_the_field(self):
        with pytest.raises(BadRequestError) as refusal:
            embedding_providers.require("azure", model="text-embedding-3-small", dim=1536)

        assert refusal.value.details["fields"][0]["field"] == "embedding_provider"

    def test_a_provider_that_serves_the_model_at_another_width_is_refused(self):
        """The width is the collection's column, not a preference: a provider
        answering 1536 for a model the column holds at 3072 writes vectors that
        either fail or are compared as though they meant the same thing."""
        with pytest.raises(BadRequestError) as refusal:
            embedding_providers.require("openai", model="text-embedding-3-small", dim=3072)

        assert "3072" in refusal.value.message

    def test_a_provider_that_serves_it_answers_with_its_address(self):
        entry = embedding_providers.require("openai", model="text-embedding-3-large", dim=3072)

        assert entry.base_url == "https://api.openai.com/v1"

    def test_serving_is_model_and_width_together(self):
        entry = embedding_providers.get("openai")

        assert entry is not None
        assert entry.serves("text-embedding-3-small", 1536)
        assert not entry.serves("text-embedding-3-small", 3072)
        assert not entry.serves("voyage-3", 1024)

    def test_an_id_nobody_offers_reads_as_absent(self):
        assert embedding_providers.get("a-provider-that-left") is None


def _listing(*ids: str) -> AsyncMock:
    return AsyncMock(return_value=tuple(CatalogModel(id=model, name=model) for model in ids))


class TestWhatAnEndpointServes:
    """A regional endpoint serves a subset of the catalog, and only it knows which."""

    @pytest.mark.anyio
    async def test_the_listing_picks_the_models_and_the_catalog_keeps_the_widths(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(
            model_catalog,
            "embedding_models_at",
            _listing("mistralai/mistral-embed-2312", "vendor/not-in-the-catalog"),
        )
        entry = embedding_providers.get("openrouter")
        assert entry is not None

        served = await embedding_providers.models_at(entry, "https://eu.openrouter.ai/api/v1")

        assert served == (EmbeddingModelEntry(model="mistralai/mistral-embed-2312", dim=1024),)

    @pytest.mark.anyio
    async def test_a_bare_catalog_id_matches_its_namespaced_listing(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """The OpenAI models are stored bare on rows older than the namespaced ones."""
        monkeypatch.setattr(
            model_catalog, "embedding_models_at", _listing("openai/text-embedding-3-small")
        )
        entry = embedding_providers.get("openrouter")
        assert entry is not None

        served = await embedding_providers.models_at(entry, "https://openrouter.ai/api/v1")

        assert served is not None
        assert [model.model for model in served] == ["text-embedding-3-small"]

    @pytest.mark.anyio
    async def test_an_endpoint_that_cannot_be_asked_is_no_answer(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(model_catalog, "embedding_models_at", AsyncMock(return_value=None))
        entry = embedding_providers.get("openrouter")
        assert entry is not None

        assert await embedding_providers.models_at(entry, "https://eu.openrouter.ai/api/v1") is None


class TestRequiringAServedModel:
    @pytest.mark.anyio
    async def test_a_model_the_endpoint_leaves_out_is_refused_on_the_named_field(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """What uploads to the EU endpoint failed with, refused before the first one."""
        monkeypatch.setattr(
            model_catalog, "embedding_models_at", _listing("mistralai/mistral-embed-2312")
        )
        entry = embedding_providers.get("openrouter")
        assert entry is not None

        with pytest.raises(BadRequestError) as refusal:
            await embedding_providers.require_served_at(
                entry,
                "https://eu.openrouter.ai/api/v1",
                model="text-embedding-3-small",
                field="embedding_model",
            )

        assert refusal.value.details["fields"][0]["field"] == "embedding_model"
        assert "mistralai/mistral-embed-2312" in refusal.value.message

    @pytest.mark.anyio
    async def test_an_endpoint_serving_none_of_the_catalog_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(model_catalog, "embedding_models_at", _listing())
        entry = embedding_providers.get("openrouter")
        assert entry is not None

        with pytest.raises(BadRequestError, match="none of this build's models"):
            await embedding_providers.require_served_at(
                entry, "https://x.example/v1", model="text-embedding-3-small", field="f"
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize("listing", [_listing("mistralai/mistral-embed-2312"), None])
    async def test_a_served_model_or_an_unanswered_question_passes(
        self, monkeypatch: pytest.MonkeyPatch, listing: AsyncMock | None
    ):
        """An endpoint that could not be asked has not said no."""
        monkeypatch.setattr(
            model_catalog, "embedding_models_at", listing or AsyncMock(return_value=None)
        )
        entry = embedding_providers.get("openrouter")
        assert entry is not None

        await embedding_providers.require_served_at(
            entry,
            "https://eu.openrouter.ai/api/v1",
            model="mistralai/mistral-embed-2312",
            field="embedding_model",
        )


class TestOneModelUnderSeveralIds:
    """Bedrock serves one model under a bare ID and its regional inference profiles."""

    @pytest.mark.parametrize(
        "model",
        [
            "cohere.embed-v4:0",
            "eu.cohere.embed-v4:0",
            "us.cohere.embed-v4:0",
            "global.cohere.embed-v4:0",
        ],
    )
    def test_every_inference_profile_is_the_foundation_model(self, model: str):
        assert embedding_providers.model_family("bedrock", model) == "cohere.embed-v4:0"

    def test_two_bedrock_models_are_two_families(self):
        assert embedding_providers.model_family(
            "bedrock", "cohere.embed-english-v3"
        ) != embedding_providers.model_family("bedrock", "cohere.embed-multilingual-v3")

    @pytest.mark.parametrize("provider", ["openai_compatible", "openrouter", "mistral"])
    def test_another_providers_id_is_its_own_family(self, provider: str):
        """A gateway may name a model `eu.anything`; only Bedrock's IDs are profiles."""
        assert embedding_providers.model_family(provider, "eu.cohere.embed-v4:0") == (
            "eu.cohere.embed-v4:0"
        )

    def test_the_ids_of_one_model_are_listed_together(self):
        assert set(embedding_providers.family_ids("bedrock", "us.cohere.embed-v4:0")) == {
            "cohere.embed-v4:0",
            "eu.cohere.embed-v4:0",
            "us.cohere.embed-v4:0",
            "global.cohere.embed-v4:0",
        }

    def test_a_model_with_no_other_id_lists_itself(self):
        assert embedding_providers.family_ids("bedrock", "cohere.embed-english-v3") == (
            "cohere.embed-english-v3",
        )

    def test_a_typed_custom_model_lists_itself(self):
        assert embedding_providers.family_ids("openai_compatible", "my-model") == ("my-model",)
