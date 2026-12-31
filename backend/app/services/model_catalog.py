"""What models a provider offers, for the field where a model id is chosen.

Two sources, in this order:

**Live.** Most providers publish a list endpoint, and it is the only source that
knows about the model that shipped this morning. The shapes disagree - the array
is at `data`, `models` or the document root; the id is `id`, `name` or
`model`; Gemini prefixes it with `models/` - so each one is described by a
:class:`ListingSpec` rather than by a branch.

**Curated.** A short, hand-kept list per provider, used when the provider
publishes nothing (Anthropic-style deployments behind a proxy), when the call
fails, or when there is no key to make it with. It is deliberately small: the
five or six models somebody would actually pick, not a mirror of the catalog.

Neither is authoritative and the field they fill stays free text. A provider
ships a model the morning after this cache was warmed, and a picker that cannot
express "that one" is a picker people work around by editing the spec by hand.

Live listings are cached in-process for an hour. OpenRouter's own edge caches
for five minutes and no provider documents a rate limit for these routes, so an
hour is politeness rather than necessity: the lists move on the order of weeks.
"""

import asyncio
import hmac
import json
import logging
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import httpx
import httpx2
from genai_prices.data_snapshot import get_snapshot
from pydantic import TypeAdapter

from app.agents.model_resolver import (
    PROVIDERS,
    STAV_REGION_HEADER,
    ModelApi,
    ModelRegion,
    is_decision_api,
    otari_price_identity,
)
from app.core import catalog

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 60 * 60
LISTING_TIMEOUT_SECONDS = 6.0
MAX_LISTING_BYTES = 2 * 1024 * 1024
MAX_CATALOG_MODELS = 2048
MAX_CATALOG_FIELD = 256
MAX_CACHED_CATALOGS = 16
# Cache partitions last only for this process; avoid a reusable credential
# fingerprint in cache diagnostics across process lifetimes.
_CACHE_FINGERPRINT_KEY = secrets.token_bytes(32)

CatalogSource = Literal["live", "curated", "unlisted"]
"""Where a picker's suggestions came from, and it is three answers rather than two.

`live` is the provider's own listing; `curated` is this deployment's short
list, served when the provider cannot be asked. `unlisted` is neither, and it
exists because the difference matters on screen: seven providers publish no
listing this platform can read *and* have no curated entry, so they answered
`([], "curated")` - a dropdown saying the provider offers nothing, about a
provider that offers plenty. `unlisted` says the platform cannot enumerate
this one and the id has to be typed, which is true (#923).
"""


class MalformedCatalog(ValueError):
    """A provider answered with something that is not a model catalog.

    A ValueError like the other malformed answers - bad JSON, oversized fields -
    so a caller can tell a provider's bad response from a defect here by type.
    """


@dataclass(frozen=True, slots=True)
class CatalogModel:
    """One model, as a picker needs it."""

    id: str
    name: str
    context_length: int | None = None
    # What the model emits, where its provider says so - `("text",)`,
    # `("text", "image")`. Empty when the listing carries no such field, which is
    # most of them: absent means "not stated", never "text only", because a
    # picker that filtered on a guess would hide models that do work.
    output_modalities: tuple[str, ...] = ()
    # Which APIs the provider serves the model on, where its listing says -
    # Stav.ai's `stav_surfaces`, `("chat", "messages", "responses")`. Empty
    # means not stated.
    surfaces: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ListingSpec:
    """How to read one provider's model list.

    Data rather than a function per provider: the calls differ only in a URL, an
    auth header and three JSON paths, and eleven near-identical functions is
    eleven places for the next one to be subtly different.
    """

    # The provider's own listing endpoint. Empty for a provider that exists
    # only at an endpoint the caller names: the path there is derived from that
    # endpoint rather than from here (see `models_for`).
    url: str
    # Where the array lives in the response body. Empty means the body *is* the
    # array, which is what Together answers with.
    array_path: str
    id_field: str
    name_field: str | None = None
    context_field: str | None = None
    # The header a key goes in, and its value template. None means the endpoint
    # is public - OpenRouter, TrustedRouter and a local Ollama among them.
    auth_header: str | None = None
    auth_template: str = "{key}"
    extra_headers: dict[str, str] = field(default_factory=dict)
    # Stripped from every id. Gemini answers `models/gemini-3.6-flash` and
    # expects `gemini-3.6-flash` back.
    id_prefix: str = ""
    # Dotted path to a list of what the model emits, where the listing says.
    # OpenRouter and the Hugging Face router both answer
    # `architecture.output_modalities`; nobody else states it at all.
    modalities_path: str | None = None
    # Dotted path to the list of APIs a model is served on, where the listing
    # says. Only Stav.ai states it (`stav_surfaces`).
    surfaces_path: str | None = None
    # A gateway may list embeddings, audio and Responses-only models alongside chat.
    operations_path: str | None = None
    required_operation: str | None = None
    # Or it states one kind per model, as a plain string: AI API's `"type": "text"`.
    # A row is listed only when every field named here holds exactly this value.
    required_fields: dict[str, str] = field(default_factory=dict)
    # Some catalogs label both a classifier and a general-purpose model as chat.
    allowed_ids: tuple[str, ...] = ()


# Loaded from data rather than written out here. Every field is declarative - a
# URL, three JSON paths, an auth header - so adding a provider that publishes a
# list is a catalog entry, not a Python edit. Ten were added by hand before this,
# which is nine more than the point at which that stops being reasonable.
LISTINGS: dict[str, ListingSpec] = catalog.load(
    "model_listings.json", TypeAdapter(dict[str, ListingSpec])
)


@dataclass(frozen=True, slots=True)
class FallbackModel:
    """One curated suggestion: an id and what to call it, and no more.

    Deliberately no context length. `genai-prices` carries one for every model it
    prices and updates itself, so a number written here is a number that goes
    stale silently - and two of them already had: this file said 1,048,576 for
    `gemini-3.6-flash` where the snapshot says 1,000,000, and the same model was
    written twice with two different figures under `google` and `openrouter`.
    """

    id: str
    name: str


# The handful somebody would actually pick, per provider - the fallback for when
# the provider cannot be asked: no key stored yet, an endpoint that does not list,
# a call that failed.
#
# Curated rather than taken from `genai-prices`, and that is a decision worth
# recording, because the library is already a dependency and does list models. It
# is a *price* dataset: it carries `ada` and `babbage` under OpenAI, `claude-2`
# under Anthropic, 690 rows under OpenRouter, and almost nothing is marked
# deprecated - sorted alphabetically, the first thing a picker would offer for
# OpenAI is `ada`. A short current list beats a long misleading one.
#
# What the library *is* used for is the half that rots: every context length comes
# from it at read time. The catalog test requires either a pricing snapshot row
# or direct evidence from the subscription catalog for a new Codex model.
CURATED: dict[str, tuple[FallbackModel, ...]] = catalog.load(
    "curated_models.json", TypeAdapter(dict[str, tuple[FallbackModel, ...]])
)


def priced_model(provider: str, model_id: str) -> Any | None:
    """This model as `genai-prices` knows it, or None where it has no row for it.

    Two questions come off this and they are not the same one: whether the model
    is recorded in the price catalog, and how much context that row says it takes.
    A new subscription model can appear before the price snapshot records it.

    The provider ids differ in a handful of places - the snapshot writes `x-ai`
    where the platform writes `xai` - so the alias table is part of the lookup
    rather than a caller's problem. An OpenRouter id *is* `<provider>/<model>`, and
    the snapshot prices those rows under the provider rather than under the
    namespaced spelling.
    """
    if provider == "otari":
        identity = otari_price_identity(model_id)
        return priced_model(*identity) if identity is not None else None
    if provider == "openrouter" and "/" in model_id:
        upstream, _, bare = model_id.partition("/")
        return priced_model(upstream, bare)

    snapshot_provider = _PRICE_PROVIDER_ALIASES.get(provider, provider)
    for entry in get_snapshot().providers:
        if entry.id == snapshot_provider:
            return entry.find_model(model_id)
    return None


def context_window(provider: str, model_id: str) -> int | None:
    """What the price snapshot says this model accepts, where it says anything."""
    model = priced_model(provider, model_id)
    return None if model is None else model.context_window


# Where the price snapshot spells a provider differently from the platform.
# A ChatGPT subscription runs OpenAI's own models, so they are priced as OpenAI's.
_PRICE_PROVIDER_ALIASES = {
    "xai": "x-ai",
    "bedrock": "aws",
    "google_cloud": "google",
    "openai_codex": "openai",
}


def curated_models(provider: str) -> tuple[CatalogModel, ...]:
    """The fallback list for one provider, with the windows filled in."""
    return tuple(
        CatalogModel(
            id=entry.id, name=entry.name, context_length=context_window(provider, entry.id)
        )
        for entry in CURATED.get(provider, ())
    )


@dataclass
class _Entry:
    models: tuple[CatalogModel, ...]
    fetched_at: float


_cache: OrderedDict[str, _Entry] = OrderedDict()
_lock = asyncio.Lock()


def cached_listing(provider: str) -> tuple[CatalogModel, ...]:
    """The last live listing fetched for this provider, however old, or nothing.

    For a reader that may not call a provider - a response serializer, publish
    validation - and asks a question the listing's age does not change: what a
    model emits. Never fetches.
    """
    entry = _cache.get(provider)
    return () if entry is None else entry.models


def _read_listing(payload: Any, spec: ListingSpec, *, bounded: bool = False) -> list[CatalogModel]:
    """Turn one provider's response into models, skipping rows it cannot read."""
    if spec.array_path == "":
        rows = payload
    else:
        rows = payload.get(spec.array_path) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MalformedCatalog(f"Expected a list at {spec.array_path or '<root>'}")

    if bounded and len(rows) > MAX_CATALOG_MODELS:
        raise ValueError("The model catalog has too many entries")
    models: list[CatalogModel] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw = row.get(spec.id_field)
        if not isinstance(raw, str) or not raw:
            continue
        if spec.required_operation is not None and spec.required_operation not in _modalities(
            row, spec.operations_path
        ):
            continue
        if any(row.get(name) != value for name, value in spec.required_fields.items()):
            continue
        model_id = raw.removeprefix(spec.id_prefix)
        if spec.allowed_ids and model_id not in spec.allowed_ids:
            continue
        name = row.get(spec.name_field) if spec.name_field else None
        context = row.get(spec.context_field) if spec.context_field else None
        modalities = _modalities(row, spec.modalities_path)
        surfaces = _modalities(row, spec.surfaces_path)
        if bounded and (
            len(raw) > MAX_CATALOG_FIELD
            or (isinstance(name, str) and len(name) > MAX_CATALOG_FIELD)
            or len(modalities) > 16
            or any(len(entry) > 32 for entry in modalities)
            or len(surfaces) > 16
            or any(len(entry) > 32 for entry in surfaces)
        ):
            raise ValueError("The model catalog has oversized fields")
        models.append(
            CatalogModel(
                id=model_id,
                name=name if isinstance(name, str) and name else model_id,
                context_length=context if isinstance(context, int) else None,
                output_modalities=modalities,
                surfaces=surfaces,
            )
        )
    return sorted(models, key=lambda entry: listing_order(entry.id))


def listing_order(model_id: str) -> tuple[tuple[tuple[int, int | str], ...], str]:
    """Where a model sorts in a picker: by name, versions as numbers, variants last.

    Plain string order put `:` after `.` and `-`, so OpenRouter's
    `openai/gpt-5:batch` landed below every `gpt-5.6-terra-*` rather than beside
    `gpt-5`, and `gpt-5.10` would sort before `gpt-5.9`. A variant suffix is split
    off and ordered after its base, and each run of digits compares as a number.
    """
    base, _, variant = model_id.lower().partition(":")
    parts = (part for part in re.split(r"([0-9]+)", base) if part)
    return (
        tuple((0, int(part)) if re.fullmatch(r"[0-9]+", part) else (1, part) for part in parts),
        variant,
    )


def _modalities(row: dict[str, Any], path: str | None) -> tuple[str, ...]:
    """What one row says the model emits, or nothing when it does not say.

    Only strings are kept: a listing that answers `[null]` or `[{...}]` for this
    is a listing whose shape has moved, and a picker filtering on the wreckage
    would be worse than one filtering on nothing.
    """
    if path is None:
        return ()
    node: Any = row
    for step in path.split("."):
        if not isinstance(node, dict):
            return ()
        node = node.get(step)
    if not isinstance(node, list):
        return ()
    return tuple(entry for entry in node if isinstance(entry, str) and entry)


_HEADER_SAFE_KEY = re.compile(r"[!-~]+")
"""A key a header can carry as it is: printable ASCII, with no whitespace."""

_listing_client: httpx.AsyncClient | None = None
_listing_loop: asyncio.AbstractEventLoop | None = None


def _client() -> httpx.AsyncClient:
    """The shared client for provider listing fetches, built once and reused.

    A catalog refresh asks several providers in turn, and a client per call threw
    the connection pool away before it was reused (#1263). Built lazily and
    rebuilt if it was closed; `close_listing_client` closes it at shutdown. The
    timeout rides each request, so one client serves every listing.

    **Rebuilt when the event loop changes, and that is not tidiness.** An
    `AsyncClient` holds connections bound to the loop that opened them, so one
    built on one loop and reused on another - or closed at shutdown from a
    different loop - raises `RuntimeError: Event loop is closed` rather than
    answering. It is the same hazard `rag_tasks._ingestion_service` builds
    per-job engines for (#948); one process here runs several loops, and this
    is the one client shared across all of them.
    """
    global _listing_client, _listing_loop
    loop = asyncio.get_running_loop()
    if _listing_client is None or _listing_client.is_closed or _listing_loop is not loop:
        _listing_client = httpx.AsyncClient()
        _listing_loop = loop
    return _listing_client


async def close_listing_client() -> None:
    """Close the shared listing client at shutdown.

    A client whose loop has already gone has nothing left to release, and
    `aclose` says so by raising. Dropping the reference is the whole of the
    close in that case; raising would take the application's shutdown down with
    it over a socket that is already unusable.
    """
    global _listing_client, _listing_loop
    if _listing_client is not None and not _listing_client.is_closed:
        try:
            await _listing_client.aclose()
        except RuntimeError:
            logger.debug("listing client outlived its event loop; dropping it unclosed")
    _listing_client = None
    _listing_loop = None


async def _fetch(
    spec: ListingSpec, api_key: str | None, *, custom: bool = False
) -> list[CatalogModel]:
    headers = dict(spec.extra_headers)
    if spec.auth_header is not None:
        if api_key is None:
            raise ValueError("This provider's listing needs a key")
        if not _HEADER_SAFE_KEY.fullmatch(api_key):
            # Refused before the request, without repeating it: the HTTP library's
            # own refusal quotes the whole header value, key and all, and
            # `models_for` logs that traceback when a listing fails.
            raise ValueError("The stored key holds characters an HTTP header cannot carry")
        headers[spec.auth_header] = spec.auth_template.format(key=api_key)
    if custom:
        # Enforce the limit on uncompressed wire bytes too: an arbitrary gateway
        # must not allocate an unbounded decompressed chunk before the cap runs.
        headers["Accept-Encoding"] = "identity"
        async with _client().stream(
            "GET", spec.url, headers=headers, timeout=LISTING_TIMEOUT_SECONDS
        ) as response:
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ValueError("Custom model catalogs must use identity encoding")
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=65536):
                if len(body) + len(chunk) > MAX_LISTING_BYTES:
                    raise ValueError("The model catalog response is too large")
                body.extend(chunk)
            payload: object = json.loads(body)
            return _read_listing(payload, spec, bounded=True)
    response = await _client().get(spec.url, headers=headers, timeout=LISTING_TIMEOUT_SECONDS)
    response.raise_for_status()
    return _read_listing(response.json(), spec)


def _fallback(curated: list[CatalogModel]) -> tuple[list[CatalogModel], CatalogSource]:
    """What to answer when the provider could not be asked, or said nothing.

    One function because there are four such paths - no listing, no key, a call
    that failed, an empty response - and the interesting half is what they all
    do when there is nothing curated either. Nothing to show and nothing to fall
    back on is not "this provider has no models"; it is this platform not being
    able to enumerate them, and `curated` about an empty list claims a shortlist
    that does not exist. `mistral` is exactly this case: it publishes a listing
    and has no curated entry, so a failed call used to answer `curated` with
    nothing in it (#923).
    """
    return (curated, "curated") if curated else ([], "unlisted")


CUSTOM_LISTINGS: dict[str, bool] = {
    "openrouter": False,
    "nodecode": False,
    "trustedrouter": False,
    "stav": True,
    "otari": True,
    "zai": True,
    "kimi_code": True,
    "alibaba_coding_plan": True,
    "opencode_go": True,
    "ollama_cloud": True,
    "nous_portal": True,
    "inception": True,
    "cline": True,
    "martllm": True,
    "requesty": True,
    "atlara": True,
    "straitly": True,
    "bf16": True,
    "worldrouter": True,
    "cheaper_inference": True,
    "hopscotch": True,
    "voight": True,
    "xindu": True,
    "aiapi_network": True,
    "quicksilverpro": True,
    "chutes": True,
    "synthetic": True,
    "cliproxyapi": True,
    "openai_compatible": True,
    "anthropic_compatible": True,
}
"""Providers whose model list can be read at an endpoint the caller names, and
whether the vault key goes with that request.

OpenRouter, Nodecode and TrustedRouter publish their lists, so these endpoints
are asked with no key.
The others need one; the key is the one the profile sends to that same
endpoint on every run - listing there reaches no host the profile does not.
The two custom providers need one for the same reason: the endpoint is the
organization's own server, and it is the key stored for it that authenticates
the listing.
"""


DECISION_SUGGESTIONS: dict[str, tuple[FallbackModel, ...]] = catalog.load(
    "decision_provider_models.json", TypeAdapter(dict[str, tuple[FallbackModel, ...]])
)


async def _decision_models_for(
    provider: str, *, base_url: str | None, refresh: bool = False
) -> tuple[list[CatalogModel], CatalogSource]:
    """Keep native-decision suggestions and caches separate from text models."""
    curated = [
        CatalogModel(id=model.id, name=model.name, output_modalities=("decisions",))
        for model in DECISION_SUGGESTIONS.get(provider, ())
    ]
    if provider != "openrouter":
        return (
            ([], "unlisted")
            if base_url is not None
            else (curated, "curated" if curated else "unlisted")
        )
    endpoint = (base_url or "https://openrouter.ai/api/v1").rstrip("/")
    listing = replace(LISTINGS["openrouter"], url=f"{endpoint}/models?output_modalities=decisions")
    try:
        models = await _listed(
            f"openrouter:decisions:{endpoint}",
            listing,
            None,
            custom=base_url is not None,
            refresh=refresh,
        )
    except httpx.HTTPError, ValueError:
        logger.warning("The native decision model catalog could not be reached", exc_info=True)
        return _fallback([] if base_url is not None else curated)
    return models, "live"


async def models_for(
    provider: str,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    api: ModelApi | None = None,
    refresh: bool = False,
    region: ModelRegion | None = None,
) -> tuple[list[CatalogModel], CatalogSource]:
    """What this provider offers, and where the answer came from.

    Never raises for a provider that cannot be reached. The curated list is the
    answer then, because the field this fills is a suggestion box: an empty one
    is a worse outcome than a slightly stale one, and a 502 in a dropdown is the
    worst of the three.

    Args:
        provider: The provider id, as `PROVIDERS` spells it.
        api_key: A key for the provider, where its listing needs one. Only
            OpenRouter's is public.
        base_url: A validated endpoint for a provider in `CUSTOM_LISTINGS`,
            authorized by the caller. Its catalog never uses the global curated
            fallback.
        region: The profile's region, for a provider that takes one (Stav.ai).
            `eu` and `eea` are sent as the header the runs send, so the
            gateway lists only the models it would serve there; `global` and
            `None` ask for the whole list. A regional list is cached apart and
            never falls back to the global curated one.
    """
    if provider == "github_copilot":
        from app.clients.github_copilot import CopilotAccountClient
        from app.core.exceptions import BadRequestError

        if base_url is not None:
            raise ValueError("Copilot account models require the fixed GitHub.com gateway")
        if api_key is None:
            return [], "unlisted"
        try:
            models = await CopilotAccountClient().models(api_key)
        except BadRequestError, httpx.HTTPError, httpx2.HTTPError:
            logger.warning(
                "Could not list this Copilot account's supported chat models", exc_info=True
            )
            return [], "unlisted"
        return [
            CatalogModel(id=model.id, name=model.name or model.id, surfaces=("chat",))
            for model in models
        ], "live"
    if is_decision_api(provider, api):
        return await _decision_models_for(provider, base_url=base_url, refresh=refresh)
    if (
        base_url is None
        and (provider_spec := PROVIDERS.get(provider)) is not None
        and provider_spec.requires_base_url
    ):
        return [], "unlisted"
    spec = LISTINGS.get(provider)
    curated = list(curated_models(provider))
    cache_key = provider
    if base_url is not None:
        if provider not in CUSTOM_LISTINGS or spec is None:
            raise ValueError(
                "Custom model listing endpoints are supported only for "
                + ", ".join(sorted(CUSTOM_LISTINGS))
            )
        # Regional catalogs must never inherit the global fallback or cache.
        endpoint = base_url.rstrip("/")
        # The SDK's own path sits below the endpoint: Anthropic lists its models
        # at `<endpoint>/v1/models`, while OpenAI lists them at `<endpoint>/models`
        # because its endpoint already is the `/v1` root.
        provider_spec = PROVIDERS.get(provider)
        prefix = provider_spec.api_prefix if provider_spec is not None else ""
        # The listing's own filter goes along: TrustedRouter's unfiltered list is
        # larger than `MAX_LISTING_BYTES`, and its text models fit.
        _, question, query = spec.url.partition("?")
        spec = replace(spec, url=f"{endpoint}{prefix}/models{question}{query}")
        curated = []
        cache_key = f"{provider}:{endpoint}"

    if spec is not None and region is not None and region != "global":
        # The same header the runs send: a list wider than what a run may use
        # offers models whose first run is refused (403).
        spec = replace(spec, extra_headers={**spec.extra_headers, STAV_REGION_HEADER: region})
        curated = []
        cache_key = f"{cache_key}:{region}"

    if spec is None or (spec.auth_header is not None and api_key is None):
        return _fallback(curated)

    if spec.auth_header is not None and api_key is not None:
        fingerprint = hmac.digest(_CACHE_FINGERPRINT_KEY, api_key.encode(), "sha256").hex()
        cache_key = f"{cache_key}:{fingerprint}"

    try:
        models = await _listed(
            cache_key, spec, api_key, custom=base_url is not None, refresh=refresh
        )
    except Exception:
        # The catalog's own key, equal to `provider` (it has a listing to be
        # here), so the line carries nothing a request wrote.
        listed = next(key for key in LISTINGS if key == provider)
        # What is said has to match what is answered: for a provider with no
        # curated entry there is no list to fall back to, and a log line during
        # an outage claiming there was is the opposite account of the response.
        # The exception goes with it, because the fallback hides the failure
        # from the picker: an endpoint certificate this deployment does not
        # trust, a refused key or a wrong path can be read nowhere else.
        logger.warning(
            "Could not list models for %s; %s",
            listed,
            "using the curated list" if curated else "and there is no curated list to fall back to",
            exc_info=True,
        )
        return _fallback(curated)

    if not models:
        return _fallback(curated)
    return models, "live"


async def embedding_models_at(base_url: str) -> tuple[CatalogModel, ...] | None:
    """The embedding models an OpenRouter endpoint lists, or None when it cannot be asked.

    OpenRouter's `/models` leaves embedding models out unless asked for them by
    output modality, and a regional endpoint serves far fewer than the global
    one: `eu.openrouter.ai` lists three, none of them OpenAI's. A collection on
    a model its endpoint does not serve fails every upload with "No endpoints
    found supporting your data region", so the create form offers only what the
    endpoint lists and the service refuses the rest.

    An empty tuple is an answer - the endpoint serves no embedding model - and
    None is the absence of one, which the caller must not read as "serves
    nothing". Only a failed request or a malformed response is None.

    Args:
        base_url: A validated OpenRouter endpoint, authorized by the caller.
    """
    endpoint = base_url.rstrip("/")
    spec = replace(LISTINGS["openrouter"], url=f"{endpoint}/models?output_modalities=embeddings")
    try:
        models = await _listed(f"openrouter:embeddings:{endpoint}", spec, None, custom=True)
    except httpx.HTTPError, ValueError:
        # Unreachable, refused, or answered with something that is not a
        # catalog - the endpoint's problem, and an unanswered question. Anything
        # else is a defect here and propagates: read as "unconfirmed" it would
        # let the validation this answer feeds wave every model through.
        logger.warning(
            "Could not list the embedding models of a custom OpenRouter endpoint", exc_info=True
        )
        return None
    return tuple(models)


async def _listed(
    cache_key: str, spec: ListingSpec, api_key: str | None, *, custom: bool, refresh: bool = False
) -> list[CatalogModel]:
    """One listing, from the cache while it is fresh, fetched and cached otherwise.

    An empty answer is not cached, so a provider that answered nothing once is
    asked again on the next call rather than for an hour.

    Raises:
        Exception: Whatever the fetch raised; the caller decides what a failure means.
    """
    async with _lock:
        entry = _cache.get(cache_key)
        if (
            not refresh
            and entry is not None
            and time.monotonic() - entry.fetched_at < CACHE_TTL_SECONDS
        ):
            _cache.move_to_end(cache_key)
            return list(entry.models)

    models = await _fetch(spec, api_key, custom=custom)
    if models:
        async with _lock:
            _cache[cache_key] = _Entry(models=tuple(models), fetched_at=time.monotonic())
            _cache.move_to_end(cache_key)
            while len(_cache) > MAX_CACHED_CATALOGS:
                _cache.popitem(last=False)
    elif refresh and entry is not None:
        async with _lock:
            # A concurrent refresh may already have replaced the old catalog.
            if _cache.get(cache_key) is entry:
                del _cache[cache_key]
    return models
