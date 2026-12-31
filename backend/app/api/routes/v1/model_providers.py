"""Settings -> AI providers: the models an organization can select.

Credentials are write-only from the API's point of view. They go in, they are
sealed, and what comes back is a label and four characters - there is no
endpoint that returns a secret, because no legitimate client needs one.

The catalog endpoint is what the model form is built from: it says which shape
of key each provider takes, so a Bedrock form asks for an AWS key
pair and an Ollama form asks for a URL and nothing else.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.agents.model_resolver import PROVIDERS, ModelApi, ModelRegion, is_decision_api
from app.agents.profile_pricing import catalog_token_pricing
from app.api.deps import (
    Auth,
    ModelProfileSvc,
    SecretSvc,
    SubscriptionAccountSvc,
    limit_connection_test,
    require,
)
from app.api.public_api import ASSISTANT, PUBLIC
from app.clients.subscription_gateway import configured_gateway
from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.schemas.currency import CurrencyContext
from app.schemas.model_profile import (
    ImageModelRead,
    ImageProviderList,
    ImageProviderRead,
    LocalModelSearch,
    ModelProfileCreate,
    ModelProfileList,
    ModelProfileRead,
    ModelProfileUpdate,
    ProviderCatalog,
    ProviderInfo,
    ProviderModelList,
    ProviderModelRead,
    RealtimeModelRead,
    RealtimeProviderList,
    RealtimeProviderRead,
    SpeechToTextModelRead,
    SpeechToTextProviderList,
    SpeechToTextProviderRead,
    TextToSpeechModelRead,
    TextToSpeechProviderList,
    TextToSpeechProviderRead,
    TextToSpeechVoiceRead,
    VideoModelRead,
    VideoProviderList,
    VideoProviderRead,
)
from app.services import realtime_models
from app.services.authz import PrincipalService
from app.services.image_models import image_providers
from app.services.local_models import find_local_models
from app.services.model_catalog import CUSTOM_LISTINGS, models_for
from app.services.model_outputs import stated_outputs
from app.services.model_profile import (
    native_runtime_availability,
    provider_catalog,
    validate_endpoint_url,
)
from app.services.speech_to_text import LANGUAGES as SPEECH_TO_TEXT_LANGUAGES
from app.services.speech_to_text import providers as speech_to_text_providers
from app.services.text_to_speech_models import providers as text_to_speech_providers
from app.services.video_models import providers as video_providers

router = APIRouter()


@router.get(
    "/currencies", response_model=CurrencyContext, dependencies=[Depends(require(Perm.AGENTS_VIEW))]
)
async def currency_context(service: ModelProfileSvc, ctx: Auth) -> Any:
    """Effective organization currency and manual rates; never provider credentials."""
    return await service.currency_context(ctx)


@router.get(
    "/catalog",
    response_model=ProviderCatalog,
    dependencies=[ASSISTANT, Depends(require(Perm.AGENTS_VIEW))],
)
async def list_provider_catalog() -> Any:
    """Every provider a credential can be stored for, and what it needs.

    Gated on `agents:view` rather than `connections:manage`: the Builder's
    model picker reads it to label a profile, and knowing that Bedrock takes an
    AWS key pair is not a secret.
    """
    items = [
        ProviderInfo(
            id=spec.id,
            name=spec.name,
            secret_kind=spec.secret_kind,
            supports_base_url=spec.supports_base_url,
            keyless=spec.keyless,
            requires_base_url=spec.requires_base_url,
            apis=list(spec.apis),
            native_api=spec.native_api,
            regions=list(spec.regions),
            api_from_model=spec.api_from_model,
            personal_gateway=spec.personal_gateway,
        )
        for spec in provider_catalog()
        # Offered only where the deployment runs the gateway.
        if not spec.personal_gateway or configured_gateway() is not None
    ]
    return ProviderCatalog(
        items=items, total=len(items), native_runtimes=native_runtime_availability()
    )


@router.get(
    "/model-profiles",
    response_model=ModelProfileList,
    dependencies=[PUBLIC, Depends(require(Perm.AGENTS_VIEW))],
)
async def list_model_profiles(service: ModelProfileSvc, ctx: Auth) -> Any:
    """Selectable models. Readable by anyone who can see agents - the Builder's dropdown.

    Public, so a key - and the Architect, choosing the model a draft publishes
    on - can read which models the organization has (#2301).
    """
    items = await service.list_profiles(ctx)
    return ModelProfileList(items=items, total=len(items))


@router.post(
    "/model-profiles",
    response_model=ModelProfileRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[ASSISTANT, Depends(require(Perm.MODELS_MANAGE))],
)
async def create_model_profile(
    data: ModelProfileCreate, service: ModelProfileSvc, ctx: Auth
) -> Any:
    """Define a selectable model with optional custom USD token prices.

    On your own OpenAI-compatible endpoint, `member_assertion` makes each request
    carry a signed statement of the member it is for; its key must be a member
    assertion key you can see in the vault, stored for that endpoint.
    """
    return await service.create_profile(
        ctx,
        label=data.label,
        provider=data.provider,
        model=data.model,
        secret_id=data.secret_id,
        base_url=data.base_url,
        api=data.api,
        region=data.region,
        params=data.params,
        fallback_profile_ids=data.fallback_profile_ids,
        custom_pricing=data.custom_pricing,
        member_assertion=data.member_assertion,
    )


@router.patch(
    "/model-profiles/{profile_id}",
    response_model=ModelProfileRead,
    dependencies=[ASSISTANT, Depends(require(Perm.MODELS_MANAGE))],
)
async def update_model_profile(
    profile_id: UUID, data: ModelProfileUpdate, service: ModelProfileSvc, ctx: Auth
) -> Any:
    """Change a model's key, endpoint, API, prices, settings, member assertion or name in place.

    The profile keeps its id, so every agent on it uses the change from its next
    run - rotating a key is one call rather than a new model and a republish of
    each agent. Gated like creating one: `models:manage`, and a new key - or
    a new endpoint for the stored key, which is where the key is sent - must be
    one the caller can see in the vault. Answers with the profile; the key itself
    is never in a response.
    """
    return await service.update_profile(ctx, profile_id, data)


@router.delete(
    "/model-profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require(Perm.MODELS_MANAGE))],
)
async def delete_model_profile(profile_id: UUID, service: ModelProfileSvc, ctx: Auth) -> None:
    """Delete a model no agent uses.

    Refused with `409 IN_USE` while an agent's draft, served version or an
    environment's pinned version names the profile anywhere - its model, a
    reviewer, a specialist, a capability - archived agents included.
    `details.agents` lists the ones the caller can see by id, name and whether
    they are archived, and `details.hidden_agents` counts the rest.
    """
    await service.delete_profile(ctx, profile_id)


@router.get(
    "/image-models",
    response_model=ImageProviderList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_image_models() -> Any:
    """Which providers can draw an image, and which of their models may be asked to.

    Answered here rather than decided in the console, because both halves are the
    platform's: whether a provider's model class honours the image tool is
    `supported_native_tools()` on the SDK, and which models it offers is
    `app/core/catalog/image_models.json`. A console that kept either would be a
    second copy - one that an SDK upgrade makes wrong, and one that makes adding a
    model released this morning a frontend release.

    No credential is read: this is a catalog, not a listing. It says nothing about
    what the organization has a key for - the secret field beside it does that.

    Declared before `/{provider}/models`, because that path would otherwise match
    "image-models" as a provider.
    """
    providers = image_providers()
    return ImageProviderList(
        items=[
            ImageProviderRead(
                provider=entry.provider,
                name=entry.name,
                models=[
                    ImageModelRead(id=model.id, name=model.name, description=model.description)
                    for model in entry.models
                ],
            )
            for entry in providers
        ],
        total=len(providers),
    )


@router.get(
    "/speech-to-text-models",
    response_model=SpeechToTextProviderList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_speech_to_text_models() -> Any:
    """Which providers can transcribe a voice note, and with which models.

    The same shape and the same reasoning as `/image-models`: both halves are the
    platform's, so a console that kept either would hold a copy that a catalog
    change makes wrong. The filtering matters more here than the listing does - an
    entry whose credential is not a plain API key, or whose API shape has no
    client, is dropped, because a picker entry that fails when somebody sends a
    voice note is worse than one that is absent.

    No credential is read. This says what the deployment can offer; the key a
    pair is sent with is chosen beside it, from the vault keys whose purpose is
    the provider, and the picker that offers them is what says a provider has
    none.

    `languages` is the ISO-639-1 codes a recording may be pinned to, which an
    organization's dictation settings choose from.

    A provider reached through a `speech` service connection (`openai_compatible`)
    is not listed: it has no models to pick and no key to choose beside them. Its
    servers are listed by `GET /service-connections`, and the organization's
    settings name one by id.

    Declared before `/{provider}/models`, which would otherwise match
    "speech-to-text-models" as a provider.
    """
    offered = [entry for entry in speech_to_text_providers() if not entry.via_connection]
    return SpeechToTextProviderList(
        items=[
            SpeechToTextProviderRead(
                provider=entry.provider,
                name=entry.name,
                models=[
                    SpeechToTextModelRead(
                        id=model.id, name=model.name, description=model.description
                    )
                    for model in entry.models
                ],
            )
            for entry in offered
        ],
        total=len(offered),
        languages=list(SPEECH_TO_TEXT_LANGUAGES),
    )


@router.get(
    "/realtime-models",
    response_model=RealtimeProviderList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_realtime_models() -> Any:
    """Which providers can hold a voice conversation, with which models and voices.

    The same shape and reasoning as `/speech-to-text-models`. No credential is
    read; the key is chosen beside the pair, from vault keys whose purpose is
    the provider. Declared before `/{provider}/models`.
    """
    offered = realtime_models.providers()
    return RealtimeProviderList(
        items=[
            RealtimeProviderRead(
                provider=entry.provider,
                name=entry.name,
                secret_kind=entry.secret_kind.value,
                deployment=entry.deployment,
                models=[
                    RealtimeModelRead(
                        id=model.id,
                        name=model.name,
                        description=model.description,
                        transport=model.transport,
                        voices=list(model.voices),
                        default_voice=model.default_voice,
                        supports_thinking=model.supports_thinking,
                        input_sample_rate=model.input_sample_rate,
                        output_sample_rate=model.output_sample_rate,
                        unreported_token_usage=model.unreported_token_usage,
                        default_language=model.default_language,
                    )
                    for model in entry.models
                ],
            )
            for entry in offered
        ],
        total=len(offered),
    )


@router.get(
    "/text-to-speech-models",
    response_model=TextToSpeechProviderList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_text_to_speech_models() -> Any:
    """Which providers can speak a text aloud, with which models, voices and formats.

    The same shape and the same reasoning as `/image-models`: the catalog is the
    platform's, so a console that kept a copy would hold one a catalog change makes
    wrong. Voices are listed per model because OpenAI's older models speak in only
    some of its voices. A provider whose voices belong to the account - ElevenLabs -
    lists none and says so in `account_voices`, and a binding names one by id.

    No credential is read. This says what the deployment can offer, not what this
    organization has a key for - the secret field beside it does that.

    Declared before `/{provider}/models`, which would otherwise match
    "text-to-speech-models" as a provider.
    """
    offered = text_to_speech_providers()
    return TextToSpeechProviderList(
        items=[
            TextToSpeechProviderRead(
                provider=entry.provider,
                name=entry.name,
                formats=list(entry.formats),
                account_voices=entry.account_voices,
                models=[
                    TextToSpeechModelRead(
                        id=model.id,
                        name=model.name,
                        description=model.description,
                        max_characters=model.max_characters,
                        takes_instructions=model.takes_instructions,
                        voices=[
                            TextToSpeechVoiceRead(
                                id=voice.id, name=voice.name, description=voice.description
                            )
                            for voice in entry.voices_for(model)
                        ],
                    )
                    for model in entry.models
                ],
            )
            for entry in offered
        ],
        total=len(offered),
    )


@router.get(
    "/video-models",
    response_model=VideoProviderList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_video_models() -> Any:
    """Which providers can make a video, and what each of their models can make.

    The same shape and the same reasoning as `/image-models`. Each model states the
    lengths, aspect ratios and resolutions it takes and whether its clips carry
    sound, because the providers differ on every one and the Builder offers only
    what the chosen model can make. No credential is read.

    Declared before `/{provider}/models`, which would otherwise match
    "video-models" as a provider.
    """
    offered = video_providers()
    return VideoProviderList(
        items=[
            VideoProviderRead(
                provider=entry.provider,
                name=entry.name,
                models=[
                    VideoModelRead(
                        id=model.id,
                        name=model.name,
                        description=model.description,
                        min_seconds=model.min_seconds,
                        max_seconds=model.max_seconds,
                        duration_choosable=model.duration_choosable,
                        aspect_ratios=list(model.aspect_ratios),
                        resolutions=list(model.resolutions),
                        audio=model.audio,
                        first_frame=model.first_frame,
                    )
                    for model in entry.models
                ],
            )
            for entry in offered
        ],
        total=len(offered),
    )


@router.get(
    "/local-models",
    response_model=LocalModelSearch,
    dependencies=[Depends(require(Perm.MODELS_MANAGE)), Depends(limit_connection_test)],
)
async def search_local_models(
    ctx: Auth,
    base_url: Annotated[str | None, Query(max_length=2048)] = None,
) -> Any:
    """The Ollama this deployment reaches: at `base_url`, or in the usual places.

    Gated like storing an endpoint is, because it sends the deployment to one, and
    counted with connection tests, which do the same.
    """
    return LocalModelSearch(server=await find_local_models(ctx.organization_id, base_url))


@router.get(
    "/{provider}/models",
    response_model=ProviderModelList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def list_provider_models(
    provider: str,
    secrets: SecretSvc,
    ctx: Auth,
    accounts: SubscriptionAccountSvc,
    base_url: str | None = None,
    secret_id: UUID | None = None,
    api: ModelApi | None = None,
    refresh: bool = False,
    region: ModelRegion | None = None,
) -> Any:
    """List models; `refresh` rereads metadata while preserving key and endpoint checks.

    `region` narrows a provider that takes one (Stav.ai) to the models a profile
    in that region can run, the list the form should offer.

    Bedrock uses catalog/account availability metadata and never tests inference
    from this read route. Invocation permissions still belong to an explicit run.
    """
    regional = PROVIDERS.get(provider)
    if region is not None and (regional is None or region not in regional.regions):
        raise refused_field("region", f"{provider} takes no region {region!r}")
    if provider == "subscription_accounts":
        # The caller's own signed-in accounts decide what the gateway serves;
        # somebody who signed in to none sees nothing to pick from.
        if configured_gateway() is None:
            return ProviderModelList(items=[], total=0, source="unlisted")
        served = await accounts.models(ctx)
        return ProviderModelList(
            items=[
                ProviderModelRead(
                    id=model,
                    name=model,
                    context_length=None,
                    output_modalities=[],
                    apis=[],
                    chat_capable=True,
                )
                for model in served
            ],
            total=len(served),
            source="live",
        )
    if provider == "openai_chatgpt":
        if base_url is not None or api not in (None, "responses"):
            raise BadRequestError(
                message="Official ChatGPT usage requires its fixed public Responses API"
            )
        choices = await secrets.chatgpt_models(ctx, secret_id) if secret_id is not None else []
        return ProviderModelList(
            items=[
                ProviderModelRead(
                    id=model.id,
                    name=model.name,
                    context_length=None,
                    output_modalities=[],
                    apis=["responses"],
                    chat_capable=True,
                )
                for model in choices
            ],
            total=len(choices),
            source="live" if secret_id is not None else "unlisted",
        )
    if provider == "bedrock" and base_url is None and secret_id is not None:
        # An AWS key pair, not an API key: listed from Bedrock itself.
        choices = await secrets.bedrock_models(ctx, secret_id, refresh=refresh)
        return ProviderModelList(
            items=[
                ProviderModelRead(
                    id=model.id,
                    name=model.name,
                    context_length=None,
                    output_modalities=list(model.output_modalities),
                    apis=[],
                    chat_capable=stated_outputs(provider, model.id, model.output_modalities).chat,
                )
                for model in choices
            ],
            total=len(choices),
            source="live",
        )
    if (
        base_url is None
        and (spec := PROVIDERS.get(provider)) is not None
        and spec.requires_base_url
    ):
        return ProviderModelList(items=[], total=0, source="unlisted")
    if base_url is not None:
        if provider not in CUSTOM_LISTINGS:
            raise refused_field(
                "base_url",
                "Custom model listing endpoints are supported only for "
                + ", ".join(sorted(CUSTOM_LISTINGS)),
            )
        if not PrincipalService.holds(ctx, Perm.MODELS_MANAGE):
            raise AuthorizationError(
                message="Managing models is required for a custom endpoint",
                details={"permission": Perm.MODELS_MANAGE.value},
            )
        base_url = await validate_endpoint_url(base_url)
        # The SDK's own path is below the endpoint, so an endpoint that already
        # carries it is trimmed: the listing is asked for where the requests go.
        if (spec := PROVIDERS.get(provider)) is not None:
            base_url = spec.endpoint(base_url)
    sends_key = base_url is None or CUSTOM_LISTINGS[provider]
    if base_url is not None and sends_key and secret_id is None:
        raise refused_field("secret_id", "Choose a vault key before listing this endpoint")
    api_key = (
        await secrets.listing_key(
            ctx,
            provider,
            secret_id=secret_id,
            sent_to=(
                None
                if base_url is None
                else spec.sent_to(base_url)
                if (spec := PROVIDERS.get(provider)) is not None
                else base_url
            ),
        )
        if sends_key
        else None
    )
    models, source = await models_for(
        provider,
        api_key=api_key,
        base_url=base_url,
        api=api,
        refresh=refresh,
        region=region,
    )
    return ProviderModelList(
        items=[
            ProviderModelRead(
                id=entry.id,
                name=entry.name,
                automatic_pricing=catalog_token_pricing(provider, entry.id),
                context_length=entry.context_length,
                output_modalities=list(entry.output_modalities),
                apis=[api for api in ("chat", "responses") if api in entry.surfaces],
                chat_capable=not is_decision_api(provider, api)
                and stated_outputs(provider, entry.id, entry.output_modalities).chat,
            )
            for entry in models
        ],
        total=len(models),
        source=source,
    )
