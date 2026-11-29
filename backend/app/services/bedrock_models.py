"""What an AWS key pair can actually run on Amazon Bedrock.

The generic model listing sends an API key to a provider's `/models`. An AWS key
pair is not an API key and Bedrock has no such endpoint, so the picker answered
"Choose an API key for this provider" and offered nothing. Bedrock is listed
from Bedrock itself instead, with the selected key pair, in that key's region:

- the system-defined cross-Region inference profiles - how most current models,
  Anthropic's among them, are invoked - limited to the key's own geography
  (`eu.` for an EU region) and `global.`;
- the foundation models the region serves on demand and no profile already
  offers.

The catalog says what exists, not what this key may run. A model can be listed,
and report its Marketplace agreement as available, while the account is not
entitled to it; an IAM policy may allow some models only; an organization
policy may deny a whole geography. No List call sees any of that, so every
candidate is probed with a one-token Converse request, and a model the probe is
refused access to is not offered. A probe that fails for another reason -
throttling, a model still warming up, a parameter it does not take - keeps the
model: the run will then report that error, which is better than a picker that
silently hides a model that works. A refusal of the List calls themselves, or
Bedrock being unreachable, fails the listing with the reason.

The answer is cached per key and region for an hour; the picker's refresh probes
again. An empty answer is not cached.
"""

import asyncio
import hashlib
import time
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from botocore.client import BaseClient

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import AwsCredentialsSecret
from app.services.model_catalog import CatalogModel

CACHE_TTL_SECONDS = 60 * 60
MAX_CACHED_LISTINGS = 16
_LIST_TIMEOUT_SECONDS = 15
_PROBE_TIMEOUT_SECONDS = 20
_PROBE_WORKERS = 8
_LISTING_DEADLINE_SECONDS = 120

# Inference profile prefixes by region family. `global.` is everyone's; a region
# family with no geography of its own sees only `global.`.
_GEOGRAPHY_BY_REGION_FAMILY = {"eu": "eu.", "us": "us.", "ap": "apac.", "ca": "ca."}

# What a probe answers when this key cannot use the model, as opposed to the call
# failing: no permission, no entitlement or Marketplace subscription, no such
# model here, or a model that is only served through an inference profile.
_REFUSED_CODES = frozenset({"AccessDeniedException", "ResourceNotFoundException"})
_REFUSED_VALIDATION = ("model identifier is invalid", "on-demand throughput")


@dataclass
class _Entry:
    models: tuple[CatalogModel, ...]
    fetched_at: float


_cache: OrderedDict[str, _Entry] = OrderedDict()
_lock = asyncio.Lock()


def _cache_key(secret: AwsCredentialsSecret) -> str:
    return hashlib.sha256(f"{secret.aws_access_key_id}:{secret.region_name}".encode()).hexdigest()


def _client(secret: AwsCredentialsSecret, service: str, *, read_timeout: int) -> BaseClient:
    import boto3
    from botocore.config import Config

    session = boto3.session.Session(
        aws_access_key_id=secret.aws_access_key_id,
        aws_secret_access_key=secret.aws_secret_access_key.get_secret_value(),
        aws_session_token=(
            secret.aws_session_token.get_secret_value() if secret.aws_session_token else None
        ),
        region_name=secret.region_name,
    )
    return session.client(
        service,
        config=Config(
            connect_timeout=5,
            read_timeout=read_timeout,
            retries={"max_attempts": 2, "mode": "standard"},
            max_pool_connections=_PROBE_WORKERS,
        ),
    )


def in_geography(profile_id: str, region: str) -> bool:
    """Whether a system inference profile belongs to the region's geography, or is global."""
    if profile_id.startswith("global."):
        return True
    own = _GEOGRAPHY_BY_REGION_FAMILY.get(region.split("-", 1)[0])
    return own is not None and profile_id.startswith(own)


def candidates(
    profiles: Iterable[Mapping[str, object]],
    foundation_models: Iterable[Mapping[str, object]],
    region: str,
) -> list[CatalogModel]:
    """Active profiles of the region's geography, then on-demand models no profile covers."""
    offered: list[CatalogModel] = []
    profiled: set[str] = set()
    for profile in profiles:
        profile_id = str(profile["inferenceProfileId"])
        if profile.get("status", "ACTIVE") != "ACTIVE" or not in_geography(profile_id, region):
            continue
        offered.append(
            CatalogModel(
                id=profile_id,
                name=str(profile.get("inferenceProfileName") or profile_id),
                output_modalities=("text",),
            )
        )
        profiled.add(profile_id.split(".", 1)[1])

    on_demand: list[CatalogModel] = []
    for model in foundation_models:
        model_id = str(model["modelId"])
        lifecycle = model.get("modelLifecycle")
        status = lifecycle.get("status") if isinstance(lifecycle, Mapping) else None
        if model_id in profiled or status not in (None, "ACTIVE"):
            continue
        provider = str(model.get("providerName") or "")
        name = str(model.get("modelName") or model_id)
        modalities = model.get("outputModalities")
        on_demand.append(
            CatalogModel(
                id=model_id,
                name=f"{provider} {name}".strip(),
                output_modalities=tuple(str(m).lower() for m in modalities)
                if isinstance(modalities, list)
                else (),
            )
        )
    return sorted(offered, key=lambda m: m.id) + sorted(on_demand, key=lambda m: m.id)


def refused(code: str, message: str) -> bool:
    """Whether a probe's error means this key cannot use the model."""
    if code in _REFUSED_CODES:
        return True
    lowered = message.lower()
    return code == "ValidationException" and any(text in lowered for text in _REFUSED_VALIDATION)


def _usable(runtime: BaseClient, model_id: str) -> bool:
    from botocore.exceptions import ClientError

    try:
        runtime.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": "Hi"}]}],
            inferenceConfig={"maxTokens": 1},
        )
    except ClientError as exc:
        error = exc.response.get("Error", {})
        return not refused(str(error.get("Code", "")), str(error.get("Message", "")))
    return True


def _fetch(secret: AwsCredentialsSecret) -> list[CatalogModel]:
    bedrock = _client(secret, "bedrock", read_timeout=_LIST_TIMEOUT_SECONDS)
    profiles = [
        profile
        for page in bedrock.get_paginator("list_inference_profiles").paginate(
            typeEquals="SYSTEM_DEFINED"
        )
        for profile in page.get("inferenceProfileSummaries", [])
    ]
    foundation_models = bedrock.list_foundation_models(
        byOutputModality="TEXT", byInferenceType="ON_DEMAND"
    ).get("modelSummaries", [])
    listed = candidates(profiles, foundation_models, secret.region_name)

    runtime = _client(secret, "bedrock-runtime", read_timeout=_PROBE_TIMEOUT_SECONDS)
    with ThreadPoolExecutor(max_workers=_PROBE_WORKERS) as pool:
        usable = list(pool.map(lambda model: _usable(runtime, model.id), listed))
    return [model for model, ok in zip(listed, usable, strict=True) if ok]


async def list_bedrock_models(
    secret: AwsCredentialsSecret, *, refresh: bool = False
) -> list[CatalogModel]:
    """The models this key can run, from the cache while it is fresh.

    Raises:
        BadRequestError: Bedrock refused the listing (with AWS's code and message)
            or could not be reached.
    """
    from botocore.exceptions import BotoCoreError, ClientError

    key = _cache_key(secret)
    async with _lock:
        entry = _cache.get(key)
        if (
            not refresh
            and entry is not None
            and time.monotonic() - entry.fetched_at < CACHE_TTL_SECONDS
        ):
            _cache.move_to_end(key)
            return list(entry.models)

    try:
        models = await asyncio.wait_for(
            asyncio.to_thread(_fetch, secret), timeout=_LISTING_DEADLINE_SECONDS
        )
    except ClientError as exc:
        error = exc.response.get("Error", {})
        code = error.get("Code", "error")
        message = error.get("Message")
        raise BadRequestError(
            message=f"Bedrock refused the listing: {code}" + (f" - {message}" if message else "")
        ) from exc
    except (BotoCoreError, TimeoutError) as exc:
        raise BadRequestError(message=f"Bedrock could not be reached: {exc}") from exc

    if models:
        async with _lock:
            _cache[key] = _Entry(models=tuple(models), fetched_at=time.monotonic())
            _cache.move_to_end(key)
            while len(_cache) > MAX_CACHED_LISTINGS:
                _cache.popitem(last=False)
    return models
