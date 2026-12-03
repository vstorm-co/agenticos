"""Tests for listing what an AWS key pair can run on Amazon Bedrock.

The picker reads catalog/account availability rather than making paid model
requests. Bedrock is stubbed at the botocore layer; concurrency tests hold
actual local worker threads behind barriers. No test sends AWS requests.
"""

import asyncio
import threading
from collections.abc import Callable, Coroutine, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from uuid import UUID, uuid4

import boto3
import pytest
from botocore.client import BaseClient
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.stub import Stubber
from pydantic import SecretStr, ValidationError

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import AwsCredentialsSecret
from app.services import bedrock_models
from app.services.bedrock_models import (
    CatalogModel,
    candidates,
    list_bedrock_models,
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
    bedrock_models._inflight.clear()
    bedrock_models._slots = threading.BoundedSemaphore(4)
    yield
    assert not bedrock_models._inflight
    bedrock_models._cache.clear()


def _profile(profile_id: str, *, status: str = "ACTIVE") -> dict[str, object]:
    return {
        "inferenceProfileId": profile_id,
        "inferenceProfileName": f"Name of {profile_id}",
        "inferenceProfileArn": f"arn:aws:bedrock:eu-central-1:123456789012:inference-profile/{profile_id}",
        "models": [
            {
                "modelArn": "arn:aws:bedrock:eu-central-1::foundation-model/"
                + profile_id.partition(".")[2]
            }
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
        "inferenceTypesSupported": ["ON_DEMAND"],
        "modelLifecycle": {"status": status},
    }


class TestCandidates:
    def test_profiles_come_first_then_on_demand_models_no_profile_covers(self):
        listed = candidates(
            [_profile("eu.amazon.nova-pro-v1:0"), _profile("global.amazon.nova-2-lite-v1:0")],
            [_foundation("amazon.nova-pro-v1:0"), _foundation("mistral.pixtral-large-2502-v1:0")],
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

    def test_inactive_and_application_profiles_are_left_out(self) -> None:
        listed = candidates(
            [
                _profile("eu.amazon.nova-micro-v1:0", status="LEGACY"),
                {**_profile("us.amazon.nova-pro-v1:0"), "type": "APPLICATION"},
            ],
            [_foundation("amazon.titan-text-express-v1", status="LEGACY")],
        )
        assert listed == []

    def test_sparse_entries_still_list(self):
        listed = candidates(
            [{"inferenceProfileId": "eu.amazon.nova-lite-v1:0"}],
            [{"modelId": "amazon.nova-micro-v1:0", "inferenceTypesSupported": ["ON_DEMAND"]}],
        )
        assert [(m.id, m.name, m.output_modalities) for m in listed] == [
            ("eu.amazon.nova-lite-v1:0", "eu.amazon.nova-lite-v1:0", ()),
            ("amazon.nova-micro-v1:0", "amazon.nova-micro-v1:0", ()),
        ]

    def test_profile_modalities_come_from_foundation_metadata_not_the_profile_id(self):
        known = {**_foundation("vendor.image-model"), "outputModalities": ["IMAGE"]}
        listed = candidates(
            [_profile("eu.vendor.image-model"), _profile("eu.vendor.unknown-model")],
            [known],
        )
        assert {model.id: model.output_modalities for model in listed} == {
            "eu.vendor.image-model": ("image",),
            "eu.vendor.unknown-model": (),
        }


_ORG = UUID("90e4f415-96de-49a3-a838-6bd43332f457")


def _stubbed(*, region: str = "eu-central-1") -> tuple[BaseClient, Stubber]:
    client = boto3.client(
        "bedrock",
        region_name=region,
        aws_access_key_id="AKIATESTKEY",
        aws_secret_access_key="test-secret-access-key",
    )
    return client, Stubber(client)


def _availability(model_id: str) -> dict[str, object]:
    return {
        "modelId": model_id,
        "authorizationStatus": "AUTHORIZED",
        "entitlementAvailability": "AVAILABLE",
        "regionAvailability": "AVAILABLE",
        "agreementAvailability": {"status": "AVAILABLE"},
    }


def _catalog(stub: Stubber, ids: list[str]) -> None:
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": []},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    stub.add_response(
        "list_foundation_models",
        {"modelSummaries": [_foundation(mid) for mid in ids]},
        {},
    )


class TestFetchMetadata:
    def test_account_available_models_are_read_without_any_inference_client(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, stub = _stubbed()
        ids = ["amazon.nova-pro-v1:0", "anthropic.claude-sonnet-5-5"]
        _catalog(stub, ids)
        stub.add_response(
            "get_foundation_model_availability", _availability(ids[0]), {"modelId": ids[0]}
        )
        denied = {**_availability(ids[1]), "authorizationStatus": "NOT_AUTHORIZED"}
        stub.add_response("get_foundation_model_availability", denied, {"modelId": ids[1]})
        closed: list[bool] = []
        close = client.close

        def close_once() -> None:
            closed.append(True)
            close()

        monkeypatch.setattr(client, "close", close_once)
        monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
        with stub:
            offered = bedrock_models._fetch(_SECRET, threading.Event())
        assert [model.id for model in offered] == [ids[0]]
        assert closed == [True]
        stub.assert_no_pending_responses()

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("authorizationStatus", "NOT_AUTHORIZED"),
            ("entitlementAvailability", "NOT_AVAILABLE"),
            ("regionAvailability", "NOT_AVAILABLE"),
            ("agreementAvailability", {"status": "ERROR"}),
        ],
    )
    def test_explicit_unavailability_is_not_an_invocation_probe(
        self, monkeypatch: pytest.MonkeyPatch, field: str, value: object
    ) -> None:
        client, stub = _stubbed()
        mid = "amazon.nova-pro-v1:0"
        _catalog(stub, [mid])
        stub.add_response(
            "get_foundation_model_availability",
            {**_availability(mid), field: value},
            {"modelId": mid},
        )
        monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
        with stub:
            assert bedrock_models._fetch(_SECRET, threading.Event()) == []
        stub.assert_no_pending_responses()

    @pytest.mark.parametrize("agreement", ["NOT_AVAILABLE", "PENDING"])
    def test_a_model_the_account_has_never_run_is_offered(
        self, monkeypatch: pytest.MonkeyPatch, agreement: str
    ) -> None:
        # Bedrock creates a third-party model's agreement on its first invocation,
        # so an account that has run only Amazon's models reads NOT_AVAILABLE for
        # every other one. Requiring AVAILABLE listed a handful of models.
        client, stub = _stubbed()
        ids = ["amazon.nova-pro-v1:0", "mistral.mistral-large-2402-v1:0"]
        _catalog(stub, ids)
        stub.add_response(
            "get_foundation_model_availability", _availability(ids[0]), {"modelId": ids[0]}
        )
        stub.add_response(
            "get_foundation_model_availability",
            {**_availability(ids[1]), "agreementAvailability": {"status": agreement}},
            {"modelId": ids[1]},
        )
        monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
        with stub:
            offered = bedrock_models._fetch(_SECRET, threading.Event())
        assert [model.id for model in offered] == ids
        stub.assert_no_pending_responses()

    def test_a_failed_subscription_leaves_out_its_model_and_lists_the_rest(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        client, stub = _stubbed()
        ids = ["amazon.nova-pro-v1:0", "mistral.mistral-large-2402-v1:0"]
        _catalog(stub, ids)
        stub.add_response(
            "get_foundation_model_availability", _availability(ids[0]), {"modelId": ids[0]}
        )
        stub.add_response(
            "get_foundation_model_availability",
            {
                **_availability(ids[1]),
                "agreementAvailability": {
                    "status": "ERROR",
                    "errorMessage": "private vendor detail",
                },
            },
            {"modelId": ids[1]},
        )
        monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
        with stub:
            offered = bedrock_models._fetch(_SECRET, threading.Event())
        assert [model.id for model in offered] == [ids[0]]
        assert "private vendor detail" not in caplog.text

    @pytest.mark.security
    def test_client_uses_explicit_credentials_and_bounded_no_retry_control_plane(self) -> None:
        with closing(bedrock_models._client(_SECRET)) as client:
            assert client.meta.service_model.service_name == "bedrock"
            assert client.meta.region_name == "eu-central-1"
            assert client.meta.config.connect_timeout == 3
            assert client.meta.config.read_timeout == 5
            assert client.meta.config.retries["total_max_attempts"] == 1

    def test_temporary_credentials_are_forwarded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, object] = {}

        class Session:
            def __init__(self, **kwargs: object) -> None:
                seen.update(kwargs)

            def client(self, service: str, **kwargs: object) -> str:
                return service

        monkeypatch.setattr(boto3.session, "Session", Session)
        temporary = _SECRET.model_copy(update={"aws_session_token": SecretStr("temporary-token")})
        assert bedrock_models._client(temporary) == "bedrock"
        assert seen["aws_session_token"] == "temporary-token"


class TestListingOwnership:
    @pytest.mark.security
    async def test_cache_refresh_and_credential_versions_are_separate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []

        def fetch(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
            calls.append(1)
            return [CatalogModel(id=str(len(calls)), name="model")]

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        first = await list_bedrock_models(_SECRET, organization_id=_ORG)
        assert await list_bedrock_models(_SECRET, organization_id=_ORG) == first
        assert (await list_bedrock_models(_SECRET, organization_id=_ORG, refresh=True))[0].id == "2"
        for secret, org in [
            (
                _SECRET.model_copy(update={"aws_secret_access_key": SecretStr("rotated-secret")}),
                _ORG,
            ),
            (_SECRET.model_copy(update={"aws_session_token": SecretStr("rotated-session")}), _ORG),
            (_SECRET, uuid4()),
        ]:
            await list_bedrock_models(secret, organization_id=org)
        assert len(calls) == 5
        assert "rotated-secret" not in repr(bedrock_models._cache)
        assert "rotated-session" not in repr(bedrock_models._cache)

    async def test_empty_results_are_not_cached_and_cache_size_is_bounded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []

        def empty(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
            calls.append(1)
            return []

        monkeypatch.setattr(bedrock_models, "_fetch", empty)
        await list_bedrock_models(_SECRET, organization_id=_ORG)
        await list_bedrock_models(_SECRET, organization_id=_ORG)
        assert len(calls) == 2
        monkeypatch.setattr(
            bedrock_models, "_fetch", lambda secret, stop: [CatalogModel(id="model", name="model")]
        )
        monkeypatch.setattr(bedrock_models, "MAX_CACHED_LISTINGS", 2)
        for region in ("eu-central-1", "eu-west-1", "eu-west-3"):
            await list_bedrock_models(
                _SECRET.model_copy(update={"region_name": region}), organization_id=_ORG
            )
        assert len(bedrock_models._cache) == 2
        assert bedrock_models._cache_key(_SECRET, _ORG) not in bedrock_models._cache

    async def test_expired_result_is_fetched_again(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[int] = []

        def fetch(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
            calls.append(1)
            return [CatalogModel(id="model", name="model")]

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        await list_bedrock_models(_SECRET, organization_id=_ORG)
        bedrock_models._cache[bedrock_models._cache_key(_SECRET, _ORG)].fetched_at -= (
            bedrock_models.CACHE_TTL_SECONDS + 1
        )
        await list_bedrock_models(_SECRET, organization_id=_ORG)
        assert len(calls) == 2

    @pytest.mark.security
    @pytest.mark.parametrize("kind", ["aws", "transport"])
    async def test_vendor_errors_never_echo_secret_or_endpoint(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, kind: str
    ) -> None:
        sensitive = "https://private.invalid/?token=do-not-echo"

        def fetch(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
            if kind == "aws":
                raise ClientError(
                    {"Error": {"Code": "do-not-echo", "Message": sensitive}}, "ListFoundationModels"
                )
            raise EndpointConnectionError(endpoint_url=sensitive)

        monkeypatch.setattr(bedrock_models, "_fetch", fetch)
        with pytest.raises(BadRequestError) as error:
            await list_bedrock_models(_SECRET, organization_id=_ORG)
        assert "do-not-echo" not in str(error.value)
        assert "do-not-echo" not in caplog.text
        assert sensitive not in repr(error.value.details)

    @pytest.mark.parametrize("termination", ["cancel", "timeout", "cancel_twice"])
    async def test_actual_thread_keeps_admission_until_it_stops(
        self, monkeypatch: pytest.MonkeyPatch, termination: str
    ) -> None:
        entered = threading.Event()
        release = threading.Event()
        stops: list[threading.Event] = []
        slots = threading.BoundedSemaphore(1)
        monkeypatch.setattr(bedrock_models, "_slots", slots)
        if termination == "timeout":
            monkeypatch.setattr(bedrock_models, "_LISTING_DEADLINE_SECONDS", 0.1)

        def blocked(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
            stops.append(stop)
            entered.set()
            assert release.wait(5)
            return []

        monkeypatch.setattr(bedrock_models, "_fetch", blocked)
        task = asyncio.create_task(list_bedrock_models(_SECRET, organization_id=_ORG))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            if termination.startswith("cancel"):
                task.cancel()
            assert await asyncio.to_thread(stops[0].wait, 5)
            assert not task.done()
            if termination == "cancel_twice":
                task.cancel()
                await asyncio.sleep(0)
            with pytest.raises(BadRequestError, match="stopping"):
                await list_bedrock_models(_SECRET, organization_id=_ORG)
            with pytest.raises(BadRequestError, match="busy"):
                await list_bedrock_models(_SECRET, organization_id=uuid4())
        finally:
            release.set()
        with pytest.raises(
            asyncio.CancelledError if termination.startswith("cancel") else BadRequestError
        ):
            await task
        assert slots.acquire(blocking=False)
        slots.release()

    async def test_concurrent_refresh_readers_share_one_actual_worker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        entered = threading.Event()
        release = threading.Event()
        calls: list[int] = []

        def blocked(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
            calls.append(1)
            entered.set()
            assert release.wait(5)
            return [CatalogModel(id="model", name="model")]

        monkeypatch.setattr(bedrock_models, "_fetch", blocked)
        first = asyncio.create_task(
            list_bedrock_models(_SECRET, organization_id=_ORG, refresh=True)
        )
        assert await asyncio.to_thread(entered.wait, 5)
        second = asyncio.create_task(
            list_bedrock_models(_SECRET, organization_id=_ORG, refresh=True)
        )
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        assert (await second)[0].id == "model"
        assert calls == [1]


async def test_cancellation_closes_sdk_client_once_and_stops_before_next_metadata_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed()
    ids = ["amazon.nova-lite-v1:0", "amazon.nova-pro-v1:0"]
    _catalog(stub, ids)
    entered = threading.Event()
    release = threading.Event()
    calls: list[str] = []
    closed: list[bool] = []
    close = client.close

    def close_once() -> None:
        closed.append(True)
        close()

    def blocked_availability(*, modelId: str) -> dict[str, object]:
        calls.append(modelId)
        entered.set()
        assert release.wait(5)
        return _availability(modelId)

    monkeypatch.setattr(client, "close", close_once)
    monkeypatch.setattr(client, "get_foundation_model_availability", blocked_availability)
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub:
        task = asyncio.create_task(list_bedrock_models(_SECRET, organization_id=_ORG))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            stop = next(iter(bedrock_models._inflight.values())).stop
            task.cancel()
            assert await asyncio.to_thread(stop.wait, 5)
            assert closed == []
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert calls == [ids[0]]
    assert closed == [True]
    stub.assert_no_pending_responses()


async def test_malformed_metadata_is_not_a_successful_empty_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed()
    mid = "amazon.nova-pro-v1:0"
    _catalog(stub, [mid])
    monkeypatch.setattr(
        client, "get_foundation_model_availability", lambda **kwargs: {"modelId": mid}
    )
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub, pytest.raises(BadRequestError, match="invalid model availability metadata"):
        await list_bedrock_models(_SECRET, organization_id=_ORG)


def test_active_cross_region_profiles_do_not_require_local_on_demand_region_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed()
    mid = "anthropic.claude-sonnet-5-5"
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": [_profile("eu." + mid), _profile("global." + mid)]},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    stub.add_response(
        "list_foundation_models",
        {"modelSummaries": []},
        {},
    )
    stub.add_response(
        "get_foundation_model_availability",
        {**_availability(mid), "regionAvailability": "NOT_AVAILABLE"},
        {"modelId": mid},
    )
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub:
        offered = bedrock_models._fetch(_SECRET, threading.Event())
    assert [model.id for model in offered] == ["eu." + mid, "global." + mid]
    stub.assert_no_pending_responses()


def test_an_oversized_aggregate_catalog_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bedrock_models, "MAX_CATALOG_MODELS", 1)
    with pytest.raises(BadRequestError, match="too many model choices"):
        candidates(
            [],
            [_foundation("amazon.nova-lite-v1:0"), _foundation("amazon.nova-pro-v1:0")],
        )


def test_oversized_profile_pagination_is_refused_before_another_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed()
    monkeypatch.setattr(bedrock_models, "MAX_CATALOG_MODELS", 1)
    stub.add_response(
        "list_inference_profiles",
        {
            "inferenceProfileSummaries": [
                _profile("eu.amazon.nova-lite-v1:0"),
                _profile("eu.amazon.nova-pro-v1:0"),
            ]
        },
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub, pytest.raises(BadRequestError, match="too many model choices"):
        bedrock_models._fetch(_SECRET, threading.Event())
    stub.assert_no_pending_responses()


async def test_shutdown_cancellation_still_keeps_the_actual_worker_slot_until_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(bedrock_models, "_slots", slots)
    stops: list[threading.Event] = []
    worker = bedrock_models._worker

    def blocked(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
        stops.append(stop)
        entered.set()
        assert release.wait(5)
        assert stop.is_set()
        return []

    def observed_worker(
        secret: AwsCredentialsSecret, admission: bedrock_models._Admission
    ) -> list[CatalogModel]:
        try:
            return worker(secret, admission)
        finally:
            finished.set()

    monkeypatch.setattr(bedrock_models, "_fetch", blocked)
    monkeypatch.setattr(bedrock_models, "_worker", observed_worker)
    request = asyncio.create_task(list_bedrock_models(_SECRET, organization_id=_ORG))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        # Event-loop shutdown cancels owned tasks directly, unlike a disconnected
        # reader whose cancellation is shielded from the shared worker task.
        next(iter(bedrock_models._inflight.values())).task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        assert stops[0].is_set()
        with pytest.raises(BadRequestError, match="busy"):
            await list_bedrock_models(_SECRET, organization_id=uuid4())
    finally:
        release.set()
        assert await asyncio.to_thread(finished.wait, 5)
    assert slots.acquire(blocking=False)
    slots.release()


async def test_cancel_before_to_thread_coroutine_starts_restores_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(bedrock_models, "_slots", slots)
    calls: list[bool] = []
    monkeypatch.setattr(bedrock_models, "_fetch", lambda secret, stop: calls.append(True) or [])
    create_task = asyncio.create_task

    def cancelled_task(
        coro: Coroutine[object, object, list[CatalogModel]],
    ) -> asyncio.Task[list[CatalogModel]]:
        task = create_task(coro)
        task.cancel()
        return task

    monkeypatch.setattr(bedrock_models.asyncio, "create_task", cancelled_task)
    with pytest.raises(asyncio.CancelledError):
        await list_bedrock_models(_SECRET, organization_id=_ORG)
    assert calls == []
    assert slots.acquire(blocking=False)
    slots.release()


async def test_executor_rejection_before_worker_start_restores_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(bedrock_models, "_slots", slots)

    async def rejected(
        func: Callable[[AwsCredentialsSecret, bedrock_models._Admission], list[CatalogModel]],
        secret: AwsCredentialsSecret,
        admission: bedrock_models._Admission,
    ) -> list[CatalogModel]:
        raise RuntimeError("Executor is closed")

    monkeypatch.setattr(bedrock_models.asyncio, "to_thread", rejected)
    with pytest.raises(RuntimeError, match="Executor is closed"):
        await list_bedrock_models(_SECRET, organization_id=_ORG)
    assert slots.acquire(blocking=False)
    slots.release()


@pytest.mark.parametrize("termination", ["cancel", "timeout"])
def test_last_waiter_can_retire_a_queued_submission_without_waiting_for_unrelated_work(
    monkeypatch: pytest.MonkeyPatch, termination: str
) -> None:
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(bedrock_models, "_slots", slots)
    release = threading.Event()
    calls: list[bool] = []
    monkeypatch.setattr(bedrock_models, "_fetch", lambda secret, stop: calls.append(True) or [])
    real_to_thread = asyncio.to_thread
    real_wait_for = asyncio.wait_for
    with ThreadPoolExecutor(max_workers=1) as executor, asyncio.Runner() as runner:

        async def scenario() -> None:
            loop = asyncio.get_running_loop()
            loop.set_default_executor(executor)
            occupied, submitted = asyncio.Event(), asyncio.Event()

            def occupy_executor() -> None:
                loop.call_soon_threadsafe(occupied.set)
                assert release.wait(10)

            blocker = executor.submit(occupy_executor)
            await real_wait_for(occupied.wait(), 5)

            async def observed_submission(
                func: Callable[
                    [AwsCredentialsSecret, bedrock_models._Admission], list[CatalogModel]
                ],
                secret: AwsCredentialsSecret,
                admission: bedrock_models._Admission,
            ) -> list[CatalogModel]:
                submitted.set()
                return await real_to_thread(func, secret, admission)

            async def timeout_after_submission(
                future: asyncio.Future[list[CatalogModel]],
                timeout: float,
            ) -> list[CatalogModel]:
                await submitted.wait()
                raise TimeoutError()

            monkeypatch.setattr(bedrock_models.asyncio, "to_thread", observed_submission)
            if termination == "timeout":
                monkeypatch.setattr(bedrock_models.asyncio, "wait_for", timeout_after_submission)
            request = asyncio.create_task(list_bedrock_models(_SECRET, organization_id=_ORG))
            try:
                await real_wait_for(submitted.wait(), 5)
                if termination == "cancel":
                    request.cancel()
                with pytest.raises(
                    asyncio.CancelledError if termination == "cancel" else BadRequestError
                ):
                    await real_wait_for(request, 5)
                assert not blocker.done()
                assert calls == []
                assert slots.acquire(blocking=False)
                slots.release()
            finally:
                release.set()
                await asyncio.wrap_future(blocker)

        runner.run(scenario())


def test_a_worker_that_loses_the_dispatch_race_cannot_start_any_sdk_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slots = threading.BoundedSemaphore(1)
    assert slots.acquire(blocking=False)
    admission = bedrock_models._Admission(slots=slots)
    calls: list[bool] = []
    monkeypatch.setattr(bedrock_models, "_fetch", lambda secret, stop: calls.append(True) or [])
    assert admission.retire_pending()
    assert admission.retire_pending()
    with pytest.raises(bedrock_models._ListingStopped):
        bedrock_models._worker(_SECRET, admission)
    assert calls == []
    assert slots.acquire(blocking=False)
    slots.release()


async def test_successful_empty_refresh_cannot_resurrect_an_older_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results = iter([[CatalogModel(id="formerly-available", name="previous")], [], []])
    calls: list[bool] = []

    def fetch(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
        calls.append(True)
        return next(results)

    monkeypatch.setattr(bedrock_models, "_fetch", fetch)
    assert (await list_bedrock_models(_SECRET, organization_id=_ORG))[0].id == "formerly-available"
    assert await list_bedrock_models(_SECRET, organization_id=_ORG, refresh=True) == []
    assert await list_bedrock_models(_SECRET, organization_id=_ORG) == []
    assert len(calls) == 3


async def test_a_delayed_old_reader_cannot_overwrite_a_newer_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results = iter([[CatalogModel(id="old", name="old")], [CatalogModel(id="new", name="new")]])
    monkeypatch.setattr(bedrock_models, "_fetch", lambda secret, stop: next(results))
    reached, release = asyncio.Event(), asyncio.Event()
    slow: asyncio.Task[list[CatalogModel]] | None = None
    real_wait_for = asyncio.wait_for

    async def delay_reader(
        future: asyncio.Future[list[CatalogModel]],
        timeout: float,
    ) -> list[CatalogModel]:
        value = await real_wait_for(future, timeout)
        if asyncio.current_task() is slow:
            reached.set()
            await release.wait()
        return value

    monkeypatch.setattr(bedrock_models.asyncio, "wait_for", delay_reader)
    slow = asyncio.create_task(list_bedrock_models(_SECRET, organization_id=_ORG))
    try:
        await real_wait_for(reached.wait(), 5)
        refreshed = await list_bedrock_models(_SECRET, organization_id=_ORG, refresh=True)
        assert refreshed[0].id == "new"
    finally:
        release.set()
    assert (await slow)[0].id == "old"
    assert (await list_bedrock_models(_SECRET, organization_id=_ORG))[0].id == "new"


async def test_failed_refresh_reports_the_failure_and_keeps_only_the_previously_valid_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []

    def fetch(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
        calls.append(True)
        if len(calls) > 1:
            raise EndpointConnectionError(endpoint_url="https://bedrock.invalid")
        return [CatalogModel(id="old", name="old")]

    monkeypatch.setattr(bedrock_models, "_fetch", fetch)
    first = await list_bedrock_models(_SECRET, organization_id=_ORG)
    with pytest.raises(BadRequestError, match="could not complete"):
        await list_bedrock_models(_SECRET, organization_id=_ORG, refresh=True)
    assert await list_bedrock_models(_SECRET, organization_id=_ORG) == first
    assert len(calls) == 2


def test_sydney_keeps_active_au_profiles_returned_by_its_control_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed(region="ap-southeast-2")
    mid = "anthropic.claude-sonnet-4-5-20250929-v1:0"
    pid = f"au.{mid}"
    profile = {
        **_profile(pid),
        "inferenceProfileArn": f"arn:aws:bedrock:ap-southeast-2:123456789012:inference-profile/{pid}",
        "models": [{"modelArn": f"arn:aws:bedrock:ap-southeast-4::foundation-model/{mid}"}],
    }
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": [profile]},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    stub.add_response(
        "list_foundation_models",
        {"modelSummaries": []},
        {},
    )
    stub.add_response(
        "get_foundation_model_availability",
        {**_availability(mid), "regionAvailability": "NOT_AVAILABLE"},
        {"modelId": mid},
    )
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    secret = _SECRET.model_copy(update={"region_name": "ap-southeast-2"})
    with stub:
        offered = bedrock_models._fetch(secret, threading.Event())
    assert [model.id for model in offered] == [pid]
    stub.assert_no_pending_responses()


def test_foundation_metadata_does_not_hide_embedding_only_profiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed()
    mid = "cohere.embed-v4:0"
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": [_profile(f"eu.{mid}"), _profile(f"global.{mid}")]},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    stub.add_response(
        "list_foundation_models",
        {
            "modelSummaries": [
                {
                    **_foundation(mid),
                    "outputModalities": ["EMBEDDING"],
                    "inferenceTypesSupported": ["PROVISIONED"],
                }
            ]
        },
        {},
    )
    stub.add_response("get_foundation_model_availability", _availability(mid), {"modelId": mid})
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub:
        offered = bedrock_models._fetch(_SECRET, threading.Event())
    assert {model.id: model.output_modalities for model in offered} == {
        f"eu.{mid}": ("embedding",),
        f"global.{mid}": ("embedding",),
    }
    stub.assert_no_pending_responses()


@pytest.mark.parametrize("prefix", ["au", "eu", "global", "il", "future"])
def test_returned_system_profiles_are_not_filtered_by_a_region_prefix(prefix: str) -> None:
    pid = f"{prefix}.vendor.model"
    assert [model.id for model in candidates([_profile(pid)], [])] == [pid]


def test_profile_model_identity_comes_from_destination_arns_not_its_display_id() -> None:
    profile = {
        **_profile("au.vendor.not-the-model"),
        "models": [
            {"modelArn": "arn:aws:bedrock:ap-southeast-2::foundation-model/vendor.actual"},
            {"modelArn": "arn:aws:bedrock:ap-southeast-4::foundation-model/vendor.actual"},
        ],
    }
    foundation = {**_foundation("vendor.actual"), "outputModalities": ["EMBEDDING"]}
    [offered] = candidates([profile], [foundation])
    assert offered.id == "au.vendor.not-the-model"
    assert offered.output_modalities == ("embedding",)


def test_absent_profile_identity_never_borrows_modalities_from_its_name() -> None:
    profile = {**_profile("eu.vendor.image-model"), "models": [{}]}
    listed = candidates(
        [profile], [{**_foundation("vendor.image-model"), "outputModalities": ["IMAGE"]}]
    )
    assert {model.id: model.output_modalities for model in listed} == {
        "eu.vendor.image-model": (),
        "vendor.image-model": ("image",),
    }


def test_direct_models_require_stated_on_demand_support() -> None:
    listed = candidates(
        [],
        [
            _foundation("vendor.on-demand"),
            {**_foundation("vendor.provisioned"), "inferenceTypesSupported": ["PROVISIONED"]},
            {"modelId": "vendor.unstated"},
        ],
    )
    assert [model.id for model in listed] == ["vendor.on-demand"]


@pytest.mark.parametrize("identity", ["missing", "conflicting"])
def test_unresolved_profile_identity_is_not_guessed_for_account_availability(
    monkeypatch: pytest.MonkeyPatch, identity: str
) -> None:
    client, stub = _stubbed()
    profile = {
        **_profile("eu.vendor.apparently-text"),
        "models": [{}]
        if identity == "missing"
        else [
            {"modelArn": "arn:aws:bedrock:eu-central-1::foundation-model/vendor.first"},
            {"modelArn": "arn:aws:bedrock:eu-west-1::foundation-model/vendor.second"},
        ],
    }
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": [profile]},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub, pytest.raises(BadRequestError, match="did not identify one foundation model"):
        bedrock_models._fetch(_SECRET, threading.Event())
    stub.assert_no_pending_responses()


@pytest.mark.parametrize("unusable", ["inactive", "application"])
def test_unusable_profiles_do_not_trigger_account_checks_even_without_model_identity(
    monkeypatch: pytest.MonkeyPatch, unusable: str
) -> None:
    client, stub = _stubbed()
    profile = {
        **_profile("eu.vendor.unusable"),
        "status": "LEGACY" if unusable == "inactive" else "ACTIVE",
        "type": "APPLICATION" if unusable == "application" else "SYSTEM_DEFINED",
        "models": [{}],
    }
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": [profile]},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    stub.add_response("list_foundation_models", {"modelSummaries": []}, {})
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub:
        assert bedrock_models._fetch(_SECRET, threading.Event()) == []
    stub.assert_no_pending_responses()


def test_foundation_lifecycle_timestamps_do_not_reject_an_available_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, stub = _stubbed()
    mid = "amazon.nova-pro-v1:0"
    stub.add_response(
        "list_inference_profiles",
        {"inferenceProfileSummaries": []},
        {"typeEquals": "SYSTEM_DEFINED"},
    )
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    stub.add_response(
        "list_foundation_models",
        {
            "modelSummaries": [
                {
                    **_foundation(mid),
                    "modelLifecycle": {
                        "status": "ACTIVE",
                        "startOfLifeTime": stamp,
                        "endOfLifeTime": stamp,
                        "legacyTime": stamp,
                        "publicExtendedAccessTime": stamp,
                    },
                }
            ]
        },
        {},
    )
    stub.add_response("get_foundation_model_availability", _availability(mid), {"modelId": mid})
    monkeypatch.setattr(bedrock_models, "_client", lambda secret: client)
    with stub:
        offered = bedrock_models._fetch(_SECRET, threading.Event())
    assert [model.id for model in offered] == [mid]
    stub.assert_no_pending_responses()


_EU_DESTINATIONS = (
    "eu-central-1",
    "eu-north-1",
    "eu-south-1",
    "eu-south-2",
    "eu-west-1",
    "eu-west-3",
)


def test_eu_profiles_with_six_destination_regions_are_listed() -> None:
    mid = "anthropic.claude-opus-4-6-v1"
    profile = {
        **_profile(f"eu.{mid}"),
        "models": [
            {"modelArn": f"arn:aws:bedrock:{region}::foundation-model/{mid}"}
            for region in _EU_DESTINATIONS
        ],
    }
    [offered] = candidates([profile], [{**_foundation(mid), "outputModalities": ["TEXT"]}])
    assert offered.id == f"eu.{mid}"
    assert offered.output_modalities == ("text",)


def test_global_profiles_naming_a_region_less_destination_are_listed() -> None:
    mid = "anthropic.claude-opus-5-5"
    profile = {
        **_profile(f"global.{mid}"),
        "models": [
            {"modelArn": f"arn:aws:bedrock:::foundation-model/{mid}"},
            {"modelArn": f"arn:aws:bedrock:eu-central-1::foundation-model/{mid}"},
        ],
    }
    [offered] = candidates([profile], [{**_foundation(mid), "outputModalities": ["TEXT"]}])
    assert offered.id == f"global.{mid}"
    assert offered.output_modalities == ("text",)


def test_destination_arns_of_another_service_are_still_refused() -> None:
    profile = {
        **_profile("eu.vendor.model"),
        "models": [{"modelArn": "arn:aws:s3:::foundation-model/vendor.model"}],
    }
    with pytest.raises(ValidationError):
        candidates([profile], [])
