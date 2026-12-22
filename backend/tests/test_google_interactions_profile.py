"""A Google profile may send its requests through the stateless Interactions API."""

import base64
from typing import Any
from uuid import uuid4

import pytest
from google.genai import interactions as gi
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.google_interactions import GoogleInteractionsModel

from app.agents.model_resolver import PROVIDERS, ModelApi, ResolvedCredential, build_model
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import ApiKeySecret
from app.services.model_profile import _check_shape

pytestmark = pytest.mark.anyio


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


class _Sent(Exception):
    """Stops a request once the model has built it, before anything leaves the process."""


def _conversation(provider: str) -> list[ModelMessage]:
    """A finished tool-using turn written by `provider`, then the person's next question."""
    signed = {"thought_signature": "c2lnbmVkLWNhbGw="} if provider == "google" else None
    return [
        ModelRequest(parts=[UserPromptPart("What is 2+2?")]),
        ModelResponse(
            parts=[
                ThinkingPart("Adding.", signature="c2lnbmVkLXRob3VnaHQ=", provider_name=provider),
                ToolCallPart(
                    "add",
                    {"a": 2, "b": 2},
                    tool_call_id="c1",
                    provider_name=provider,
                    provider_details=signed,
                ),
            ],
            provider_name=provider,
            model_name="gemini-3-flash",
        ),
        ModelRequest(parts=[ToolReturnPart("add", "4", tool_call_id="c1")]),
        ModelResponse(
            parts=[TextPart("It is 4.")], provider_name=provider, model_name="gemini-3-flash"
        ),
        ModelRequest(parts=[UserPromptPart("And 3+3?")]),
    ]


async def _sent(monkeypatch: pytest.MonkeyPatch, history: list[ModelMessage]) -> dict[str, Any]:
    model = build_model(_google("interactions"), "gemini-3-flash")
    assert isinstance(model, GoogleInteractionsModel)
    seen: dict[str, Any] = {}

    async def create(**kwargs: Any) -> None:
        seen.update(kwargs)
        raise _Sent

    monkeypatch.setattr(model.client.aio.interactions, "create", create)
    with pytest.raises(_Sent):
        await model.request(history, None, ModelRequestParameters())
    return seen["extra_body"]


class TestAConversationMovingBetweenTheTwo:
    """A profile switched between the two APIs mid-conversation sends the whole history again."""

    async def test_standard_generation_history_is_replayed_with_its_signed_thinking(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        body = await _sent(monkeypatch, _conversation("google"))

        assert body["store"] is False
        assert body["input"] == [
            {"type": "user_input", "content": [{"type": "text", "text": "What is 2+2?"}]},
            {
                "type": "thought",
                "signature": "c2lnbmVkLXRob3VnaHQ=",
                "summary": [{"type": "text", "text": "Adding."}],
            },
            {"type": "thought", "signature": "c2lnbmVkLWNhbGw="},
            {"type": "function_call", "id": "c1", "name": "add", "arguments": {"a": 2, "b": 2}},
            {
                "type": "function_result",
                "name": "add",
                "call_id": "c1",
                "is_error": False,
                "result": [{"type": "text", "text": "4"}],
            },
            {"type": "model_output", "content": [{"type": "text", "text": "It is 4."}]},
            {"type": "user_input", "content": [{"type": "text", "text": "And 3+3?"}]},
        ]

    async def test_another_providers_thinking_is_sent_as_text_and_never_as_a_signature(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        body = await _sent(monkeypatch, _conversation("anthropic"))

        steps = body["input"]
        assert not [step for step in steps if step["type"] == "thought"]
        assert {
            "type": "model_output",
            "content": [{"type": "text", "text": "<think>\nAdding.\n</think>"}],
        } in steps
        (call,) = [step for step in steps if step["type"] == "function_call"]
        assert base64.b64decode(call["signature"]) == b"skip_thought_signature_validator"
        assert steps[-1] == {
            "type": "user_input",
            "content": [{"type": "text", "text": "And 3+3?"}],
        }

    async def test_interactions_history_is_replayed_on_standard_generation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        interactions = build_model(_google("interactions"), "gemini-3-flash")
        default = build_model(_google("chat"), "gemini-3-flash")
        assert isinstance(interactions, GoogleInteractionsModel)
        assert isinstance(default, GoogleModel)

        async def answered(**_: Any) -> gi.Interaction:
            return gi.Interaction.model_validate(
                {
                    "id": "interaction-1",
                    "status": "requires_action",
                    "model": "gemini-3-flash",
                    "created": "2026-12-18T10:00:00Z",
                    "steps": [
                        {
                            "type": "thought",
                            "signature": "c2lnbmVkLXRob3VnaHQ=",
                            "summary": [{"type": "text", "text": "Adding."}],
                        },
                        {
                            "type": "function_call",
                            "id": "c1",
                            "name": "add",
                            "arguments": {"a": 2, "b": 2},
                        },
                    ],
                }
            )

        monkeypatch.setattr(interactions.client.aio.interactions, "create", answered)
        asked: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("What is 2+2?")])]
        replied = await interactions.request(asked, None, ModelRequestParameters())

        seen: dict[str, Any] = {}

        async def generate_content(**kwargs: Any) -> None:
            seen.update(kwargs)
            raise _Sent

        monkeypatch.setattr(default.client.aio.models, "generate_content", generate_content)
        history = [
            *asked,
            replied,
            ModelRequest(parts=[ToolReturnPart("add", "4", tool_call_id="c1")]),
        ]
        with pytest.raises(_Sent):
            await default.request(history, None, ModelRequestParameters())

        _, model_turn, tool_turn = seen["contents"]
        thought, call = model_turn["parts"]
        assert (thought["text"], thought["thought"]) == ("Adding.", True)
        assert call["function_call"]["id"] == "c1"
        assert call["thought_signature"] == base64.b64decode("c2lnbmVkLXRob3VnaHQ=")
        assert tool_turn["parts"][0]["function_response"]["response"] == {"return_value": "4"}
