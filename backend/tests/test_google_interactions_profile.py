"""A Google profile may send its requests through the stateless Interactions API."""

from uuid import uuid4

import pytest
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.google_interactions import GoogleInteractionsModel

from app.agents.model_resolver import PROVIDERS, ModelApi, ResolvedCredential, build_model
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import ApiKeySecret
from app.services.model_profile import _check_shape


def _google(api: ModelApi | None) -> ResolvedCredential:
    return ResolvedCredential(
        provider="google",
        secret=ApiKeySecret(api_key="test-google-key"),
        api=api,
    )


class TestChoosingIt:
    def test_google_offers_it_beside_its_default(self) -> None:
        google = PROVIDERS["google"]

        assert "interactions" in google.apis
        assert google.default_api(None) == "chat"
        assert google.default_api("https://gateway.example.com") == "chat"

    def test_only_google_offers_it(self) -> None:
        assert [spec.id for spec in PROVIDERS.values() if "interactions" in spec.apis] == ["google"]

    @pytest.mark.parametrize("provider", ["openai", "google_cloud", "anthropic", "openrouter"])
    def test_another_provider_asking_for_it_is_refused(self, provider: str) -> None:
        with pytest.raises(BadRequestError):
            _check_shape(PROVIDERS[provider], secret_id=uuid4(), base_url=None, api="interactions")

    def test_a_google_profile_may_store_it(self) -> None:
        _check_shape(PROVIDERS["google"], secret_id=uuid4(), base_url=None, api="interactions")


class TestTheModelItBuilds:
    def test_interactions_builds_the_interactions_model_on_the_profiles_key(self) -> None:
        model = build_model(_google("interactions"), "gemini-3-flash")

        assert isinstance(model, GoogleInteractionsModel)
        assert model.model_name == "gemini-3-flash"
        assert model.client._api_client.api_key == "test-google-key"

    @pytest.mark.parametrize("api", ["chat", None])
    def test_a_profile_that_did_not_choose_it_keeps_google_model(
        self, api: ModelApi | None
    ) -> None:
        assert type(build_model(_google(api), "gemini-3-flash")) is GoogleModel

    def test_it_reports_the_same_provider_and_endpoint_as_google_model(self) -> None:
        """Pricing, budgets and traces key on these, so the two are charged and traced alike."""
        interactions = build_model(_google("interactions"), "gemini-3-flash")
        default = build_model(_google("chat"), "gemini-3-flash")

        assert (interactions.system, interactions.base_url) == (default.system, default.base_url)


class TestHowItDiffersFromGoogleModel:
    """What docs/models.md compares, held to the framework so a bump that changes it fails."""

    def test_native_tools(self) -> None:
        def names(model: type[GoogleModel] | type[GoogleInteractionsModel]) -> set[str]:
            return {tool.__name__ for tool in model.supported_native_tools()}

        assert names(GoogleInteractionsModel) - names(GoogleModel) == {"MCPServerTool"}
        assert names(GoogleModel) - names(GoogleInteractionsModel) == {"ComputerTool"}

    def test_settings_it_does_not_take(self) -> None:
        assert GoogleInteractionsModel.unsupported_settings - GoogleModel.unsupported_settings == {
            "top_k",
            "presence_penalty",
            "frequency_penalty",
            "max_retries",
        }
        assert "extra_body" not in GoogleInteractionsModel.unsupported_settings

    def test_nothing_is_stored_with_google(self) -> None:
        assert "store=False" in (GoogleInteractionsModel.__doc__ or "")
