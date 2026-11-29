"""Tests for listing what an AWS key pair can run on Amazon Bedrock.

The behaviour that matters is that the picker offers exactly the models a run
can use: the key's geography, nothing the account is not entitled to, nothing
hidden that works. Bedrock is stubbed at the botocore layer, so these tests
send nothing over the network.
"""

import time
from collections.abc import Iterator

import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.stub import Stubber
from pydantic import SecretStr

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import AwsCredentialsSecret
from app.services import bedrock_models
from app.services.bedrock_models import (
    CatalogModel,
    candidates,
    in_geography,
    list_bedrock_models,
    refused,
)

pytestmark = pytest.mark.anyio

_SECRET = AwsCredentialsSecret(
    aws_access_key_id="AKIATESTKEY",
    aws_secret_access_key=SecretStr("test-secret-access-key"),
    region_name="eu-central-1",
)


@pytest.fixture(autouse=True)
def _empty_cache() -> Iterator[None]:
    bedrock_models._cache.clear()
    yield
    bedrock_models._cache.clear()


def _profile(profile_id: str, *, status: str = "ACTIVE") -> dict[str, object]:
    return {
        "inferenceProfileId": profile_id,
        "inferenceProfileName": f"Name of {profile_id}",
        "inferenceProfileArn": f"arn:aws:bedrock:eu-central-1:123456789012:inference-profile/{profile_id}",
        "models": [
            {"modelArn": "arn:aws:bedrock:eu-central-1::foundation-model/amazon.nova-pro-v1:0"}
        ],
        "status": status,
        "type": "SYSTEM_DEFINED",
    }


def _foundation(model_id: str, *, status: str = "ACTIVE") -> dict[str, object]:
    return {
        "modelArn": f"arn:aws:bedrock:eu-central-1::foundation-model/{model_id}",
        "modelId": model_id,
        "modelName": f"Model {model_id}",
        "providerName": "Amazon",
        "outputModalities": ["TEXT"],
        "modelLifecycle": {"status": status},
    }


class TestGeography:
    @pytest.mark.parametrize(
        ("profile_id", "region", "expected"),
        [
            ("eu.amazon.nova-pro-v1:0", "eu-central-1", True),
            ("global.anthropic.claude-opus-4-6-v1", "eu-central-1", True),
            ("us.amazon.nova-pro-v1:0", "eu-central-1", False),
            ("apac.amazon.nova-pro-v1:0", "ap-southeast-1", True),
            ("eu.amazon.nova-pro-v1:0", "ap-southeast-1", False),
            ("eu.amazon.nova-pro-v1:0", "me-central-1", False),
            ("global.amazon.nova-2-lite-v1:0", "me-central-1", True),
        ],
    )
    def test_a_profile_is_offered_only_in_its_own_geography(
        self, profile_id: str, region: str, expected: bool
    ):
        assert in_geography(profile_id, region) is expected


class TestCandidates:
    def test_profiles_come_first_then_on_demand_models_no_profile_covers(self):
        listed = candidates(
            [_profile("eu.amazon.nova-pro-v1:0"), _profile("global.amazon.nova-2-lite-v1:0")],
            [_foundation("amazon.nova-pro-v1:0"), _foundation("mistral.pixtral-large-2502-v1:0")],
            "eu-central-1",
        )
        assert [m.id for m in listed] == [
            "eu.amazon.nova-pro-v1:0",
            "global.amazon.nova-2-lite-v1:0",
            "mistral.pixtral-large-2502-v1:0",
        ]
        assert listed[0] == CatalogModel(
            id="eu.amazon.nova-pro-v1:0",
            name="Name of eu.amazon.nova-pro-v1:0",
            output_modalities=("text",),
        )
        assert listed[2].name == "Amazon Model mistral.pixtral-large-2502-v1:0"
        assert listed[2].output_modalities == ("text",)

    def test_inactive_entries_and_other_geographies_are_left_out(self):
        listed = candidates(
            [
                _profile("eu.amazon.nova-micro-v1:0", status="LEGACY"),
                _profile("us.amazon.nova-pro-v1:0"),
            ],
            [_foundation("amazon.titan-text-express-v1", status="LEGACY")],
            "eu-central-1",
        )
        assert listed == []

    def test_sparse_entries_still_list(self):
        listed = candidates(
            [{"inferenceProfileId": "eu.amazon.nova-lite-v1:0"}],
            [{"modelId": "amazon.nova-micro-v1:0"}],
            "eu-central-1",
        )
        assert [(m.id, m.name, m.output_modalities) for m in listed] == [
            ("eu.amazon.nova-lite-v1:0", "eu.amazon.nova-lite-v1:0", ("text",)),
            ("amazon.nova-micro-v1:0", "amazon.nova-micro-v1:0", ()),
        ]


class TestRefused:
    @pytest.mark.parametrize(
        ("code", "message"),
        [
            (
                "AccessDeniedException",
                "anthropic.claude-sonnet-5-5 is not available for this account.",
            ),
            (
                "AccessDeniedException",
                "not authorized to perform the required AWS Marketplace actions",
            ),
            ("ResourceNotFoundException", "Model not found"),
            ("ValidationException", "The provided model identifier is invalid."),
            ("ValidationException", "Invocation with on-demand throughput isn't supported."),
        ],
    )
    def test_an_access_refusal_hides_the_model(self, code: str, message: str):
        assert refused(code, message) is True

    @pytest.mark.parametrize(
        ("code", "message"),
        [
            ("ThrottlingException", "Too many requests"),
            ("ModelNotReadyException", "Model is warming up"),
            ("ValidationException", "maxTokens must be at least 16"),
            ("ServiceUnavailableException", "Try again"),
        ],
    )
    def test_any_other_failure_keeps_the_model(self, code: str, message: str):
        assert refused(code, message) is False


def _stubbed(service: str) -> tuple[object, Stubber]:
    client = boto3.client(
        service,
        region_name="eu-central-1",
        aws_access_key_id="AKIATESTKEY",
        aws_secret_access_key="test-secret-access-key",
    )
    return client, Stubber(client)


_CONVERSE_OK = {
    "output": {"message": {"role": "assistant", "content": [{"text": "H"}]}},
    "stopReason": "max_tokens",
    "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
    "metrics": {"latencyMs": 10},
}


class TestFetch:
    def test_only_models_that_answer_the_probe_are_offered(self, monkeypatch: pytest.MonkeyPatch):
        control, control_stub = _stubbed("bedrock")
        runtime, runtime_stub = _stubbed("bedrock-runtime")
        control_stub.add_response(
            "list_inference_profiles",
            {
                "inferenceProfileSummaries": [
                    _profile("eu.amazon.nova-pro-v1:0"),
                    _profile("eu.anthropic.claude-sonnet-5-5"),
                    _profile("us.amazon.nova-pro-v1:0"),
                ]
            },
            {"typeEquals": "SYSTEM_DEFINED"},
        )
        control_stub.add_response(
            "list_foundation_models",
            {"modelSummaries": [_foundation("amazon.nova-pro-v1:0")]},
            {"byOutputModality": "TEXT", "byInferenceType": "ON_DEMAND"},
        )
        probe = {
            "messages": [{"role": "user", "content": [{"text": "Hi"}]}],
            "inferenceConfig": {"maxTokens": 1},
        }
        runtime_stub.add_response(
            "converse", _CONVERSE_OK, {**probe, "modelId": "eu.amazon.nova-pro-v1:0"}
        )
        runtime_stub.add_client_error(
            "converse",
            service_error_code="AccessDeniedException",
            service_message="anthropic.claude-sonnet-5-5 is not available for this account.",
            http_status_code=403,
            expected_params={**probe, "modelId": "eu.anthropic.claude-sonnet-5-5"},
        )
        clients = {"bedrock": control, "bedrock-runtime": runtime}
        monkeypatch.setattr(
            bedrock_models, "_client", lambda secret, service, *, read_timeout: clients[service]
        )
        monkeypatch.setattr(bedrock_models, "_PROBE_WORKERS", 1)

        with control_stub, runtime_stub:
            models = bedrock_models._fetch(_SECRET)

        assert [m.id for m in models] == ["eu.amazon.nova-pro-v1:0"]
        control_stub.assert_no_pending_responses()
        runtime_stub.assert_no_pending_responses()

    def test_a_throttled_probe_keeps_the_model(self):
        runtime, stub = _stubbed("bedrock-runtime")
        stub.add_client_error(
            "converse", service_error_code="ThrottlingException", http_status_code=429
        )
        with stub:
            assert bedrock_models._usable(runtime, "eu.amazon.nova-lite-v1:0") is True

    def test_the_client_is_built_for_the_keys_region(self):
        client = bedrock_models._client(_SECRET, "bedrock-runtime", read_timeout=5)
        assert client.meta.region_name == "eu-central-1"
        assert client.meta.service_model.service_name == "bedrock-runtime"

    def test_a_session_token_is_passed_on(self, monkeypatch: pytest.MonkeyPatch):
        seen: dict[str, object] = {}

        class _Session:
            def __init__(self, **kwargs: object) -> None:
                seen.update(kwargs)

            def client(self, service: str, **kwargs: object) -> str:
                return service

        monkeypatch.setattr(boto3.session, "Session", _Session)
        temporary = _SECRET.model_copy(
            update={"aws_session_token": SecretStr("session-token-value")}
        )
        assert bedrock_models._client(temporary, "bedrock", read_timeout=5) == "bedrock"
        assert seen["aws_session_token"] == "session-token-value"


class TestListing:
    async def test_an_answer_is_cached_until_refresh(self, monkeypatch: pytest.MonkeyPatch):
        calls: list[str] = []

        def fetch(secret: AwsCredentialsSecret) -> list[CatalogModel]:
            calls.append(secret.region_name)
            return [CatalogModel(id=f"eu.amazon.nova-pro-v1:{len(calls)}", name="Nova")]

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        first = await list_bedrock_models(_SECRET)
        second = await list_bedrock_models(_SECRET)
        refreshed = await list_bedrock_models(_SECRET, refresh=True)

        assert first == second
        assert refreshed[0].id == "eu.amazon.nova-pro-v1:2"
        assert calls == ["eu-central-1", "eu-central-1"]

    async def test_an_empty_answer_is_asked_again(self, monkeypatch: pytest.MonkeyPatch):
        calls: list[int] = []
        monkeypatch.setattr(bedrock_models, "_fetch", lambda secret: calls.append(1) or [])
        await list_bedrock_models(_SECRET)
        await list_bedrock_models(_SECRET)
        assert len(calls) == 2

    async def test_an_expired_answer_is_fetched_again(self, monkeypatch: pytest.MonkeyPatch):
        calls: list[int] = []

        def fetch(secret: AwsCredentialsSecret) -> list[CatalogModel]:
            calls.append(1)
            return [CatalogModel(id="eu.amazon.nova-pro-v1:0", name="Nova")]

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        await list_bedrock_models(_SECRET)
        key = bedrock_models._cache_key(_SECRET)
        entry = bedrock_models._cache[key]
        entry.fetched_at -= bedrock_models.CACHE_TTL_SECONDS + 1
        await list_bedrock_models(_SECRET)
        assert len(calls) == 2

    async def test_the_cache_holds_a_bounded_number_of_keys(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(
            bedrock_models,
            "_fetch",
            lambda secret: [CatalogModel(id="eu.amazon.nova-lite-v1:0", name="Nova")],
        )
        monkeypatch.setattr(bedrock_models, "MAX_CACHED_LISTINGS", 2)
        for region in ("eu-central-1", "eu-west-1", "eu-west-3"):
            await list_bedrock_models(_SECRET.model_copy(update={"region_name": region}))
        assert len(bedrock_models._cache) == 2
        assert bedrock_models._cache_key(_SECRET) not in bedrock_models._cache

    async def test_a_refused_listing_says_what_aws_said(self, monkeypatch: pytest.MonkeyPatch):
        def fetch(secret: AwsCredentialsSecret) -> list[CatalogModel]:
            raise ClientError(
                {"Error": {"Code": "AccessDeniedException", "Message": "no ListInferenceProfiles"}},
                "ListInferenceProfiles",
            )

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        with pytest.raises(
            BadRequestError,
            match="Bedrock refused the listing: AccessDeniedException - no ListInferenceProfiles",
        ):
            await list_bedrock_models(_SECRET)

    async def test_a_refusal_without_a_message_still_names_the_code(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        def fetch(secret: AwsCredentialsSecret) -> list[CatalogModel]:
            raise ClientError(
                {"Error": {"Code": "UnrecognizedClientException"}}, "ListFoundationModels"
            )

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        with pytest.raises(
            BadRequestError, match=r"refused the listing: UnrecognizedClientException$"
        ):
            await list_bedrock_models(_SECRET)

    async def test_an_unreachable_bedrock_is_reported(self, monkeypatch: pytest.MonkeyPatch):
        def fetch(secret: AwsCredentialsSecret) -> list[CatalogModel]:
            raise EndpointConnectionError(endpoint_url="https://bedrock.eu-central-1.amazonaws.com")

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        with pytest.raises(BadRequestError, match="Bedrock could not be reached"):
            await list_bedrock_models(_SECRET)

    async def test_a_listing_past_its_deadline_is_reported(self, monkeypatch: pytest.MonkeyPatch):
        def slow(secret: AwsCredentialsSecret) -> list[CatalogModel]:
            time.sleep(0.2)
            return []

        monkeypatch.setattr(bedrock_models, "_fetch", slow)
        monkeypatch.setattr(bedrock_models, "_LISTING_DEADLINE_SECONDS", 0.01)
        with pytest.raises(BadRequestError, match="Bedrock could not be reached"):
            await list_bedrock_models(_SECRET)
