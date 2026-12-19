"""Bedrock's model catalog and account availability, without running inference.

The picker reads control-plane metadata only. Availability is not proof that an
InvokeModel/Converse request will pass IAM, SCP, quotas, cross-region policy or a
provider's first-use form (Anthropic's FTU form for older Claude models); that
remains the explicit, budgeted Test/run operation. Listing never accepts a
Marketplace agreement or submits a prompt. Each process bounds actual blocking
workers, including workers whose HTTP caller was cancelled.
"""

import asyncio
import hmac
import json
import logging
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from botocore.client import BaseClient
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, Field, ValidationError

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import AwsCredentialsSecret
from app.services.model_catalog import MAX_CATALOG_FIELD, MAX_CATALOG_MODELS, CatalogModel

logger = logging.getLogger(__name__)
CACHE_TTL_SECONDS = 60 * 60
MAX_CACHED_LISTINGS = 16
_LIST_TIMEOUT_SECONDS = 5
_LISTING_DEADLINE_SECONDS = 30
_MAX_LISTING_WORKERS = 4
_FINGERPRINT_KEY = secrets.token_bytes(32)
# Destination regions of one cross-Region profile: six for eu.* today (eu-central-1,
# eu-west-1/3, eu-north-1, eu-south-1/2), so leave room for AWS adding more.
_MAX_PROFILE_DESTINATIONS = 64


class _ProfileModel(BaseModel):
    arn: str | None = Field(
        default=None,
        alias="modelArn",
        max_length=2048,
        # Global profiles also name a region-less destination: arn:aws:bedrock:::foundation-model/...
        pattern=r"^arn:aws(?:-[^:]+)?:bedrock:[a-z0-9-]{0,20}::foundation-model/[a-z0-9][a-z0-9.:-]*$",
    )


class _Profile(BaseModel):
    id: str = Field(alias="inferenceProfileId", min_length=1, max_length=MAX_CATALOG_FIELD)
    name: str | None = Field(
        default=None, alias="inferenceProfileName", max_length=MAX_CATALOG_FIELD
    )
    status: str = "ACTIVE"
    kind: str = Field(default="SYSTEM_DEFINED", alias="type", max_length=MAX_CATALOG_FIELD)
    models: list[_ProfileModel] = Field(default_factory=list, max_length=_MAX_PROFILE_DESTINATIONS)

    def foundation_id(self) -> str | None:
        """Read one model identity from destination ARNs, never from a geographic prefix."""
        identifiers = {
            model.arn.rsplit("/", 1)[1] if model.arn is not None else None for model in self.models
        }
        return identifiers.pop() if len(identifiers) == 1 else None


class _ProfilePage(BaseModel):
    profiles: list[_Profile] = Field(
        alias="inferenceProfileSummaries", default_factory=list, max_length=MAX_CATALOG_MODELS
    )


class _Lifecycle(BaseModel):
    status: str = "ACTIVE"


class _FoundationModel(BaseModel):
    id: str = Field(alias="modelId", min_length=1, max_length=MAX_CATALOG_FIELD)
    name: str | None = Field(default=None, alias="modelName", max_length=MAX_CATALOG_FIELD)
    provider: str = Field(default="", alias="providerName", max_length=MAX_CATALOG_FIELD)
    modalities: list[str] = Field(default_factory=list, alias="outputModalities", max_length=16)
    inference_types: list[str] = Field(
        default_factory=list, alias="inferenceTypesSupported", max_length=16
    )
    lifecycle: _Lifecycle | None = Field(default=None, alias="modelLifecycle")


class _FoundationResponse(BaseModel):
    models: list[_FoundationModel] = Field(
        alias="modelSummaries", default_factory=list, max_length=MAX_CATALOG_MODELS
    )


class _Agreement(BaseModel):
    status: Literal["AVAILABLE", "NOT_AVAILABLE", "PENDING", "ERROR"]


class _Availability(BaseModel):
    authorization: Literal["AUTHORIZED", "NOT_AUTHORIZED"] = Field(alias="authorizationStatus")
    entitlement: Literal["AVAILABLE", "NOT_AVAILABLE"] = Field(alias="entitlementAvailability")
    region: Literal["AVAILABLE", "NOT_AVAILABLE"] = Field(alias="regionAvailability")
    agreement: _Agreement = Field(alias="agreementAvailability")

    def available(self, *, require_local_region: bool = True) -> bool:
        # A third-party model's Marketplace agreement is created by the account's
        # first invocation of it, so NOT_AVAILABLE (never used) and PENDING (being
        # set up) do not refuse it: requiring AVAILABLE hid every model nobody had
        # run yet. ERROR is a subscription attempt that failed, and invoking then
        # answers AccessDenied until the account fixes it.
        return (
            self.authorization == "AUTHORIZED"
            and self.entitlement == "AVAILABLE"
            and (not require_local_region or self.region == "AVAILABLE")
            and self.agreement.status != "ERROR"
        )


@dataclass
class _Entry:
    models: tuple[CatalogModel, ...]
    fetched_at: float


class _ListingStopped(Exception):
    """A cancelled or expired worker must not start another SDK request."""


@dataclass
class _Admission:
    slots: threading.BoundedSemaphore
    stop: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    started: bool = False
    released: bool = False

    def begin(self) -> bool:
        with self.lock:
            if self.released:
                return False
            self.started = True
            return True

    def retire_pending(self) -> bool:
        with self.lock:
            self.stop.set()
            if self.started:
                return False
            if not self.released:
                self.released = True
                self.slots.release()
            return True

    def finish(self) -> None:
        with self.lock:
            self.released = True
            self.slots.release()


@dataclass
class _Work:
    task: asyncio.Task[list[CatalogModel]]
    admission: _Admission
    waiters: int = 0

    @property
    def stop(self) -> threading.Event:
        return self.admission.stop


_cache: OrderedDict[str, _Entry] = OrderedDict()
_inflight: dict[str, _Work] = {}
_lock = asyncio.Lock()
_slots = threading.BoundedSemaphore(_MAX_LISTING_WORKERS)


def _cache_key(secret: AwsCredentialsSecret, organization_id: UUID) -> str:
    # Include the full credential version, including STS session token, without
    # retaining a reusable plaintext or stable cross-process fingerprint.
    material = json.dumps(
        [
            str(organization_id),
            secret.aws_access_key_id,
            secret.aws_secret_access_key.get_secret_value(),
            secret.region_name,
            secret.aws_session_token.get_secret_value() if secret.aws_session_token else None,
        ]
    ).encode()
    return hmac.digest(_FINGERPRINT_KEY, material, "sha256").hex()


def _client(secret: AwsCredentialsSecret) -> BaseClient:
    import boto3
    from botocore.config import Config

    session = boto3.session.Session(
        aws_access_key_id=secret.aws_access_key_id,
        aws_secret_access_key=secret.aws_secret_access_key.get_secret_value(),
        aws_session_token=secret.aws_session_token.get_secret_value()
        if secret.aws_session_token
        else None,
        region_name=secret.region_name,
    )
    return session.client(
        "bedrock",
        config=Config(
            connect_timeout=3,
            read_timeout=_LIST_TIMEOUT_SECONDS,
            retries={"total_max_attempts": 1, "mode": "standard"},
            max_pool_connections=1,
        ),
    )


def _candidates(
    profiles: Iterable[_Profile], models: Iterable[_FoundationModel]
) -> list[CatalogModel]:
    models = tuple(models)
    stated_modalities = {
        model.id: tuple(modality.lower() for modality in model.modalities) for model in models
    }
    offered: list[CatalogModel] = []
    profiled: set[str] = set()
    for profile in profiles:
        if profile.status != "ACTIVE" or profile.kind != "SYSTEM_DEFINED":
            continue
        foundation_id = profile.foundation_id()
        offered.append(
            CatalogModel(
                id=profile.id,
                name=profile.name or profile.id,
                output_modalities=(
                    stated_modalities.get(foundation_id, ()) if foundation_id is not None else ()
                ),
            )
        )
        if foundation_id is not None:
            profiled.add(foundation_id)
    on_demand = [
        CatalogModel(
            id=model.id,
            name=f"{model.provider} {model.name or model.id}".strip(),
            output_modalities=tuple(m.lower() for m in model.modalities),
        )
        for model in models
        if model.id not in profiled
        and "ON_DEMAND" in model.inference_types
        and (model.lifecycle is None or model.lifecycle.status == "ACTIVE")
    ]
    result = sorted(offered, key=lambda model: model.id) + sorted(
        on_demand, key=lambda model: model.id
    )
    if len(result) > MAX_CATALOG_MODELS:
        raise BadRequestError(message="Bedrock returned too many model choices.")
    return result


def candidates(
    profiles: Iterable[Mapping[str, object]],
    foundation_models: Iterable[Mapping[str, object]],
) -> list[CatalogModel]:
    """Combine source-region system profiles with explicit, uncovered on-demand models."""
    return _candidates(
        (_Profile.model_validate(p) for p in profiles),
        (_FoundationModel.model_validate(m) for m in foundation_models),
    )


def _check_running(stop: threading.Event, deadline: float) -> None:
    if stop.is_set() or time.monotonic() >= deadline:
        raise _ListingStopped()


def _fetch(secret: AwsCredentialsSecret, stop: threading.Event) -> list[CatalogModel]:
    deadline = time.monotonic() + _LISTING_DEADLINE_SECONDS
    with closing(_client(secret)) as bedrock:
        profiles: list[_Profile] = []
        pages = iter(
            bedrock.get_paginator("list_inference_profiles").paginate(typeEquals="SYSTEM_DEFINED")
        )
        while True:
            _check_running(stop, deadline)
            try:
                page = next(pages)
            except StopIteration:
                break
            profiles.extend(_ProfilePage.model_validate(page).profiles)
            if len(profiles) > MAX_CATALOG_MODELS:
                raise BadRequestError(message="Bedrock returned too many model choices.")
        _check_running(stop, deadline)
        # Source-region ListInferenceProfiles is authoritative, including AU
        # profiles in Sydney. Destination ARNs identify the underlying model.
        profile_foundations: dict[str, str] = {}
        for profile in profiles:
            if profile.status != "ACTIVE" or profile.kind != "SYSTEM_DEFINED":
                continue
            foundation_id = profile.foundation_id()
            if foundation_id is None:
                raise BadRequestError(
                    message="Bedrock did not identify one foundation model for an inference profile."
                )
            profile_foundations[profile.id] = foundation_id
        # TEXT filtering would hide embedding/image metadata for retained profiles.
        # Direct choices are separately fenced by inferenceTypesSupported.
        response = bedrock.list_foundation_models()
        models = _FoundationResponse.model_validate(response).models
        listed = _candidates(profiles, models)
        availability: dict[str, _Availability] = {}
        available: list[CatalogModel] = []
        for model in listed:
            _check_running(stop, deadline)
            foundation_id = profile_foundations.get(model.id, model.id)
            if foundation_id not in availability:
                result = bedrock.get_foundation_model_availability(modelId=foundation_id)
                availability[foundation_id] = _Availability.model_validate(result)
            if availability[foundation_id].available(
                require_local_region=model.id not in profile_foundations
            ):
                available.append(model)
        _check_running(stop, deadline)
        return available


def _worker(secret: AwsCredentialsSecret, admission: _Admission) -> list[CatalogModel]:
    # Cancellation may retire a queued call just as the executor starts it.
    # Claiming admission and refusing a retired call use the same thread lock.
    if not admission.begin():
        raise _ListingStopped()
    try:
        return _fetch(secret, admission.stop)
    finally:
        # The blocking thread owns admission. Cancelling an async caller cannot
        # free this slot while an SDK request still uses it.
        admission.finish()


def _finished(key: str, work: _Work, task: asyncio.Task[list[CatalogModel]]) -> None:
    del _inflight[key]
    stopped = work.stop.is_set()
    # Also handles executor submission failures before the worker could begin.
    work.admission.retire_pending()
    if not task.cancelled():
        error = task.exception()
        if error is not None:
            if not isinstance(error, _ListingStopped):
                logger.warning("Bedrock model listing failed (%s)", type(error).__name__)
        elif not stopped:
            # Publish once, in completion order. A delayed reader must never
            # overwrite a newer refresh, including an explicitly empty result.
            models = task.result()
            _cache.pop(key, None)
            if models:
                _cache[key] = _Entry(models=tuple(models), fetched_at=time.monotonic())
                while len(_cache) > MAX_CACHED_LISTINGS:
                    _cache.popitem(last=False)


async def _settle(task: asyncio.Task[list[CatalogModel]]) -> None:
    # Drain only the last waiter's cancelled worker. Its per-call SDK deadlines
    # bound ordinary cleanup; a repeated cancellation still cannot free admission.
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            continue
        except Exception:
            # The done callback observes the error without logging vendor text.
            return


async def list_bedrock_models(
    secret: AwsCredentialsSecret, *, organization_id: UUID, refresh: bool = False
) -> list[CatalogModel]:
    """Read account-available catalog metadata; never submit an inference request.

    Concurrent readers of one credential version share a worker. Unknown metadata
    or transport failures are explicit errors, never proof of invocation access.
    A failed/cancelled refresh preserves previously cached metadata until its TTL;
    a successful empty refresh discards that prior catalog.
    """
    key = _cache_key(secret, organization_id)
    async with _lock:
        entry = _cache.get(key)
        if (
            not refresh
            and entry is not None
            and time.monotonic() - entry.fetched_at < CACHE_TTL_SECONDS
        ):
            _cache.move_to_end(key)
            return list(entry.models)
        work = _inflight.get(key)
        if work is None:
            if not _slots.acquire(blocking=False):
                raise BadRequestError(message="Bedrock model listing is busy. Try again shortly.")
            admission = _Admission(slots=_slots)
            task = asyncio.create_task(asyncio.to_thread(_worker, secret, admission))
            work = _Work(task=task, admission=admission)
            _inflight[key] = work
            task.add_done_callback(lambda task: _finished(key, work, task))
        elif work.stop.is_set():
            raise BadRequestError(message="Bedrock model listing is stopping. Try again shortly.")
        work.waiters += 1
    try:
        models = await asyncio.wait_for(
            asyncio.shield(work.task), timeout=_LISTING_DEADLINE_SECONDS
        )
    except ClientError as exc:
        raise BadRequestError(
            message="Bedrock refused model listing. Check AWS catalog and availability permissions."
        ) from exc
    except (BotoCoreError, TimeoutError, _ListingStopped) as exc:
        raise BadRequestError(
            message="Bedrock model listing could not complete. Try again later."
        ) from exc
    except ValidationError as exc:
        raise BadRequestError(
            message="Bedrock returned invalid model availability metadata."
        ) from exc
    finally:
        work.waiters -= 1
        if work.waiters == 0 and not work.task.done():
            if work.admission.retire_pending():
                work.task.cancel()
            await _settle(work.task)
    return list(models)
