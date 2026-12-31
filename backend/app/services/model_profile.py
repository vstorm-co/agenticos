"""Provider credentials and model profiles - storage, validation, resolution.

The one place that unseals a provider credential. Everything above it deals in
profile ids; everything below deals in ciphertext.
"""

import logging
import os
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.member_assertion import (
    MEMBER_ASSERTION_PROVIDERS,
    MEMBER_ASSERTION_PURPOSE,
    MemberAssertionSigner,
    same_header,
)
from app.agents.model_resolver import (
    PROVIDERS,
    ModelApi,
    ModelRegion,
    ModelRequestSpec,
    ProfileFallback,
    ProviderSpec,
    ResolvedCredential,
    api_for_model,
    get_provider,
    is_decision_api,
    lacks_key,
    signs_in,
)
from app.clients.subscription_gateway import configured_gateway
from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    InUseError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.core.secret_kinds import (
    NOT_STORED_FOR_ADDRESS,
    NOT_STORED_FOR_ADDRESS_REASON,
    AwsCredentialsSecret,
    AzureOpenAISecret,
    GcpServiceAccountSecret,
    MemberAssertionKeySecret,
    NoSecret,
    OpenAIChatGPTSecret,
    OpenAICodexSecret,
    SecretKind,
    SecretValue,
    may_send,
    unseal_kind,
    unseal_secret,
)
from app.core.vault import VaultScope
from app.db.locks import LockScope, hold_subject
from app.db.models.agent import AgentStatus
from app.db.models.credential import ModelProfile
from app.repositories import (
    agent_repo,
    credential_repo,
    eval_run_repo,
    organization_repo,
    organization_secret_repo,
    system_agent_repo,
)
from app.schemas.currency import CurrencyContext
from app.schemas.model_profile import (
    MemberAssertion,
    ModelProfileUpdate,
    NativeRuntimeAvailability,
)
from app.schemas.token_pricing import TokenPricing
from app.services.authz import (
    Action,
    AuthorizationService,
    PrincipalService,
    SecretTarget,
)
from app.services.authz.types import Principal
from app.services.currency import CurrencyService
from app.services.model_catalog import CUSTOM_LISTINGS, CatalogModel, models_for
from app.services.model_outputs import model_outputs, not_chat_refusal
from app.services.openai_codex import VaultCodexCredentials, organization_codex_sign_in
from app.services.organization_secret import OrganizationSecretService
from app.services.subscription_accounts import bind_to_person

if TYPE_CHECKING:
    from app.services.chatgpt_plan import VaultChatGPTCredentials

logger = logging.getLogger(__name__)

# A fallback chain longer than this is a configuration mistake, not a strategy:
# every hop costs a failed request before the next is tried.
MAX_FALLBACK_DEPTH = 3

_ALLOWED_ENDPOINT_SCHEMES = frozenset({"http", "https"})

# The column is a plain string; this is what turns it back into the choice
# `create_profile` validated, and fails loudly on a value it never wrote.
_stored_api = TypeAdapter[ModelApi | None](ModelApi | None).validate_python
_stored_region = TypeAdapter[ModelRegion | None](ModelRegion | None).validate_python


def _stored_assertion(stored: Mapping[str, object] | None) -> MemberAssertion | None:
    return None if stored is None else MemberAssertion.model_validate(stored)


async def member_assertion_signer(
    db: AsyncSession, organization_id: UUID, profile: ModelProfile
) -> MemberAssertionSigner | None:
    """How the profile's requests say which member they are for, its key opened.

    Refused, rather than sent unsigned, when the key was deleted, is no longer
    a member assertion key or is no longer stored for the endpoint: a gateway
    that counts per person must not receive a profile's requests without the
    member they promised to name. The same for a run on a person's own model key
    (`PersonalModelKeyService.resolve`): the profile promised the member either way.
    """
    assertion = _stored_assertion(profile.member_assertion)
    if assertion is None:
        return None
    secret = await organization_secret_repo.get(
        db, assertion.secret_id, organization_id=organization_id
    )
    if (
        secret is None
        or secret.purpose != MEMBER_ASSERTION_PURPOSE
        or profile.base_url is None
        or not may_send(secret.endpoints, get_provider(profile.provider).sent_to(profile.base_url))
    ):
        raise BadRequestError(
            message=(
                f"Model '{profile.label}' signs its member assertions with a key this "
                "organization no longer holds for its endpoint. Choose a member assertion "
                "key stored for it in the model's settings"
            ),
            details={"profile_id": str(profile.id)},
        )
    key = unseal_kind(
        secret.sealed_secret,
        model=MemberAssertionKeySecret,
        scope=VaultScope.organization(organization_id),
        key_version=secret.key_version,
    )
    return MemberAssertionSigner(
        header=assertion.header,
        issuer=assertion.issuer,
        subject=assertion.subject,
        lifetime_seconds=assertion.lifetime_seconds,
        when_no_member=assertion.when_no_member,
        key=key.signing_key,
        audience=assertion.audience,
        include_email=assertion.include_email,
    )


def _check_header_free(assertion: MemberAssertion, params: Mapping[str, object]) -> None:
    """Refuse an assertion whose header the profile's own `extra_headers` already send.

    The assertion replaces that value on every request, so a gateway key sent
    there - a LiteLLM proxy's `x-api-key` - would be lost without a word.
    """
    extra_headers = params.get("extra_headers")
    if not isinstance(extra_headers, Mapping):
        return
    for name in extra_headers:
        if isinstance(name, str) and same_header(name, assertion.header):
            raise refused_field(
                "member_assertion",
                f"This profile's extra_headers already send {name}, which the member "
                "assertion would replace on every request. Give the assertion a header "
                "of its own",
            )


def _credential_routing(secret: SecretValue) -> Mapping[str, str | None]:
    """The provider's routing fields, excluding tokens and authentication material."""
    if isinstance(secret, AzureOpenAISecret):
        return {"azure_endpoint": secret.azure_endpoint, "api_version": secret.api_version}
    if isinstance(secret, AwsCredentialsSecret):
        return {"region_name": secret.region_name}
    if isinstance(secret, GcpServiceAccountSecret):
        return {
            "project": secret.project,
            "location": secret.location or os.getenv("GOOGLE_CLOUD_LOCATION") or "us-central1",
        }
    return {}


def _validate_model_id(provider: str, model: str) -> None:
    """Reject model ids a provider cannot parse, at configuration time.

    OpenRouter namespaces every model (`openai/gpt-4.1`) and fails on a bare
    id with `ValueError: not enough values to unpack` - deep inside a run,
    with nothing pointing at the profile that caused it. Catching it here costs
    one comparison and turns a baffling run-time crash into a form error.

    A form error the form can act on: the field, not the id it refused. This
    used to answer `details={"model": model}`, which posted the caller's own
    submission back into a body and a log line and marked nothing (#898).
    """
    if provider == "openrouter" and "/" not in model:
        raise refused_field("model", "OpenRouter model ids are namespaced, e.g. 'openai/gpt-4.1'")


async def validate_endpoint_url(url: str) -> str:
    """Check a provider `base_url` before the platform will store it.

    Everywhere else - webhooks, an MCP server the MCP allowlist does not admit - an
    internal address is an SSRF attempt and is refused. Here it is frequently
    the entire point: Ollama on `localhost:11434`, a vLLM server on the
    deployment's own network, a LiteLLM proxy beside the API. Local models are a first-class provider, so
    private, loopback and link-local addresses are allowed for model profiles -
    and for model profiles only; the platform's other URL checks are unchanged.

    The scheme and userinfo checks still apply - `file://` is never a model
    endpoint, and credentials in a URL are an ambiguity we do not need. What
    remains of the SSRF posture here is the permission gate: only members who
    may manage connections can store an endpoint at all.

    Every refusal here names the *field*, never the URL it was given. The last
    of the three exists because an endpoint sometimes arrives with a password in
    it, and `details` is both serialized into the response and logged by the
    exception handler - so echoing the value back would write the credential
    this check exists to refuse into the deployment's logs (agenticos#342). The
    scheme check reaches the same URLs (`ftp://user:pass@host`), so all three
    answer the same way.

    Raises:
        BadRequestError: If the URL is malformed, uses another scheme, or
            carries credentials.
    """
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_ENDPOINT_SCHEMES:
        raise refused_field("base_url", "A model endpoint must be an http or https URL")
    if not parsed.hostname:
        raise refused_field("base_url", "A model endpoint must include a host")
    if parsed.username is not None or parsed.password is not None:
        raise refused_field(
            "base_url",
            "A model endpoint must not carry credentials in the URL - store the key "
            "on the credential instead",
        )
    return url


def usable_for_agents(profile: ModelProfile) -> bool:
    """Whether an agent can run on this profile at all.

    A chat model (#2487) with something to authenticate with (#2478). Publish
    refuses a profile that fails either half, so anything choosing a model on
    somebody's behalf - the organization assistant's first publish, a new
    agent's only model (#2483) - takes only the ones this answers true for, and
    only those `choosable_for_others` also accepts. It cannot see a fallback
    chain, which publish checks.
    """
    if (
        is_decision_api(profile.provider, profile.api)
        or not model_outputs(profile.provider, profile.model, base_url=profile.base_url).chat
    ):
        return False
    return not lacks_key(
        profile.provider,
        secret_id=profile.secret_id,
        base_url=profile.base_url,
        runs_without_key=profile.runs_without_key,
    )


def is_sign_in(profile: ModelProfile) -> bool:
    """Whether the profile runs on a person's own subscription: a ChatGPT sign-in,
    or the subscription accounts each runner signs in to themselves."""
    return signs_in(profile.provider)


def choosable_for_others(profile: ModelProfile, profiles: Mapping[UUID, ModelProfile]) -> bool:
    """Whether the platform may put this profile in an agent nobody chose it for.

    `usable_for_agents`, and no run on it can reach a ChatGPT sign-in, one
    person's subscription: the profile is not one (#2535), and neither is any
    of its first `MAX_FALLBACK_DEPTH` fallbacks, all a run tries
    (`ModelProfileService.resolve`, #2545). A run on a sign-in spends it when
    the person who started the run may see it in the vault - its owner, anybody
    it is shared with, and the organization's owners and admins - and is refused
    otherwise (`_may_spend`). `profiles` is the organization's own, by id, so an
    id from elsewhere or one since deleted is not a fallback: the run skips both.

    The one rule for every model the platform picks rather than an author: a new
    agent's only model (#2483) and the organization assistant's publish. An
    author may still pick such a model deliberately and publish it themselves.
    """
    return usable_for_agents(profile) and not reaches_a_sign_in(profile, profiles)


def reaches_a_sign_in(profile: ModelProfile, profiles: Mapping[UUID, ModelProfile]) -> bool:
    """Whether a run on this profile can spend a ChatGPT sign-in (#2545).

    The profile itself, or one of the first `MAX_FALLBACK_DEPTH` fallbacks - all
    a run tries (`ModelProfileService.resolve`). `profiles` is the organization's
    own, by id, so an id from elsewhere or one since deleted is not a fallback:
    the run skips both. Anything choosing a model on somebody's behalf refuses
    such a profile, because the run of anybody who may see the sign-in - its
    owner, whoever it is shared with, the organization's owners and admins -
    spends that one person's subscription.
    """
    return is_sign_in(profile) or any(
        (fallback := profiles.get(UUID(fallback_id))) is not None and is_sign_in(fallback)
        for fallback_id in profile.fallback_profile_ids[:MAX_FALLBACK_DEPTH]
    )


async def _checked_endpoint(spec: ProviderSpec, base_url: str) -> str:
    """An endpoint this provider can be pointed at, or the refusal naming the field."""
    if not spec.supports_base_url:
        raise refused_field(
            "base_url",
            f"{spec.name} has no endpoint setting - its SDK always talks to the "
            "provider's own API, so a custom URL here would be ignored",
            provider=spec.id,
        )
    return spec.endpoint(await validate_endpoint_url(base_url))


def _check_shape(
    spec: ProviderSpec,
    *,
    secret_id: UUID | None,
    base_url: str | None,
    api: ModelApi | None,
    region: ModelRegion | None = None,
) -> None:
    """The rules a profile's key, endpoint and API obey together, wherever it is written.

    Shared by creation and by an edit, because an edit is the same profile
    arriving at a new combination: a key removed from an OpenAI profile with no
    endpoint is the same unrunnable model creation refuses.
    """
    if spec.personal_gateway:
        for name, value in (
            ("secret_id", secret_id),
            ("base_url", base_url),
            ("api", api),
            ("region", region),
        ):
            if value is not None:
                raise refused_field(
                    name,
                    f"{spec.name} run on each person's own signed-in accounts, "
                    "so the model takes no key, endpoint, API or region",
                    provider=spec.id,
                )
        if configured_gateway() is None:
            raise refused_field(
                "provider",
                f"{spec.name} are off on this deployment: the operator sets "
                "SUBSCRIPTION_GATEWAY_URL and SUBSCRIPTION_GATEWAY_TOKEN",
                provider=spec.id,
            )
        return
    if spec.requires_base_url and base_url is None:
        raise refused_field(
            "base_url", f"{spec.name} requires an explicit gateway endpoint", provider=spec.id
        )
    if base_url is None and spec.keyless and secret_id is None:
        raise refused_field(
            "base_url",
            f"{spec.name} runs without a key, so it needs an endpoint to reach - "
            "there is no public API to fall back on",
            provider=spec.id,
        )
    if api is not None and api not in spec.apis:
        raise refused_field(
            "api",
            f"{spec.name} serves one API, so there is nothing to choose",
            provider=spec.id,
        )
    if region is not None and region not in spec.regions:
        raise refused_field(
            "region",
            f"{spec.name} takes no region, so there is nothing to choose",
            provider=spec.id,
        )
    if secret_id is None and not spec.keyless:
        raise refused_field(
            "secret_id",
            f"{spec.name} needs a key. Store one in the vault, then add the model",
            provider=spec.id,
        )


def provider_catalog() -> list[ProviderSpec]:
    """Every provider a key can be stored for, ordered for a stable picker.

    Sorted by display name, case-insensitively: the select that renders this is
    thirty-one rows long, and an order that shifts between deployments is one
    nobody can build muscle memory against.
    """
    return sorted(PROVIDERS.values(), key=lambda spec: spec.name.lower())


class ModelProfileService:
    """Manage an organization's provider credentials and selectable models."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_profiles(self, ctx: Principal) -> list[ModelProfile]:
        return await credential_repo.list_profiles(self.db, organization_id=ctx.organization_id)

    async def currency_context(self, ctx: Principal) -> CurrencyContext:
        return await CurrencyService(self.db).context(ctx.organization_id)

    async def create_profile(
        self,
        ctx: Principal,
        *,
        label: str,
        provider: str,
        model: str,
        secret_id: UUID | None,
        base_url: str | None = None,
        api: ModelApi | None = None,
        region: ModelRegion | None = None,
        params: dict | None = None,
        fallback_profile_ids: list[UUID] | None = None,
        custom_pricing: TokenPricing | None = None,
        member_assertion: MemberAssertion | None = None,
    ) -> ModelProfile:
        """Define a selectable model.

        `base_url` points the profile somewhere other than the provider's public
        API - a gateway, a LiteLLM proxy, an Ollama on this network. It is only
        accepted for providers whose SDK names an endpoint parameter; offering it
        for the rest would store a value the client silently drops.

        `api` is accepted for the same reason only where the provider serves both
        of OpenAI's APIs, and stored for every profile on one: omitted, it is the
        provider's default for the endpoint, written down so that a later change
        of default cannot move an existing profile to an API its endpoint lacks.

        `secret_id` is optional exactly for the keyless providers, which is what
        makes a self-hosted model configurable at all: a model server on the
        deployment's own network usually has nothing to authenticate against. In
        exchange it *must* carry an endpoint, because there is no public API for
        the platform to fall back on.

        `member_assertion` makes every request say, signed, which member it is
        for; its key is checked as `secret_id` is (`_check_member_assertion`).

        Raises:
            AuthorizationError: If custom prices are supplied without budgets:manage.
            BadRequestError: If the key is not this organization's, is not one the
                caller can see in the vault, or is for a
                different provider than the profile claims - a mismatch that
                would otherwise surface as an authentication error from the
                provider, days later and far from its cause. Also on an endpoint
                for a provider that has none, an API choice for a provider
                that serves one API, a keyless provider with no endpoint, or a
                keyed provider with no key, or custom prices in a currency
                without a configured exchange rate. Also on a member assertion
                for another provider than `openai_compatible`, signed with a
                key that is not this organization's member assertion key, the
                caller's to see and stored for the endpoint, or sent in a header
                the profile's own `extra_headers` already set.
            AlreadyExistsError: If the label is taken. Agents reference a model
                by this name, so a duplicate is an agent nobody can point at
                the model they meant.
        """
        if custom_pricing is not None and not PrincipalService.holds(ctx, Perm.BUDGETS_MANAGE):
            raise AuthorizationError(
                message="Changing model prices requires budgets:manage",
                details={"permission": Perm.BUDGETS_MANAGE.value},
            )
        if custom_pricing is not None:
            await CurrencyService(self.db).validate_pricing(custom_pricing)
        spec = get_provider(provider)
        _validate_model_id(provider, model)
        if base_url is not None:
            base_url = await _checked_endpoint(spec, base_url)
        api_given = api is not None
        if api is None:
            api = spec.default_api(base_url)
        if region is None:
            region = spec.default_region()
        _check_shape(spec, secret_id=secret_id, base_url=base_url, api=api, region=region)
        if (
            is_decision_api(provider, api) or provider == "openai_chatgpt"
        ) and fallback_profile_ids:
            raise refused_field(
                "fallback_profile_ids",
                "Official ChatGPT plan usage cannot switch accounts or billing through automatic fallbacks"
                if provider == "openai_chatgpt"
                else "Decision model probabilities require an explicit model; automatic fallbacks are not supported",
            )
        await self._check_label_free(ctx, label)
        if secret_id is not None:
            if custom_pricing is not None:
                # Keep the validated credential stable until the approval commits.
                await hold_subject(self.db, LockScope.MODEL_PRICING_PER_SECRET, secret_id)
            await self._check_key(
                ctx,
                secret_id,
                provider=provider,
                sent_to=spec.sent_to(base_url) if base_url is not None else None,
            )
        if member_assertion is not None:
            _check_header_free(member_assertion, params or {})
            await self._check_member_assertion(
                ctx, member_assertion, provider=provider, base_url=base_url
            )
        listed = await self._listed_model(
            ctx, provider, model, base_url, secret_id, api=api, region=region
        )
        if not api_given and spec.api_from_model and listed is not None:
            # The model's own listing says which API it is served on (Stav.ai):
            # a Responses-only model gets Responses without anyone choosing it.
            api = api_for_model(listed.surfaces) or api

        profile = await credential_repo.create_profile(
            self.db,
            organization_id=ctx.organization_id,
            label=label,
            provider=provider,
            model=model,
            secret_id=secret_id,
            base_url=base_url,
            api=api,
            region=region,
            params=params,
            fallback_profile_ids=[str(pid) for pid in (fallback_profile_ids or [])],
            context_length=listed.context_length if listed is not None else None,
            runs_without_key=secret_id is None,
            custom_pricing=custom_pricing.model_dump(mode="json")
            if custom_pricing is not None
            else None,
            member_assertion=member_assertion.model_dump(mode="json")
            if member_assertion is not None
            else None,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="model_profile.created",
            target_type="model_profile",
            target_id=str(profile.id),
            details={"label": label, "provider": provider, "model": model},
        )
        # The agent registry reads this module's fallback depth, and system
        # agents are built on the registry: imported here, not at the top.
        from app.services.system_agents import SystemAgentService

        await SystemAgentService(self.db).adopt_model(organization_id=ctx.organization_id)
        return profile

    async def _listed_model(
        self,
        ctx: Principal,
        provider: str,
        model: str,
        base_url: str | None,
        secret_id: UUID | None,
        *,
        api: ModelApi | None = None,
        region: ModelRegion | None = None,
    ) -> CatalogModel | None:
        """Read creation-time metadata using the selected authenticated gateway credential.

        Read in the profile's region, so the model's metadata is the one its
        runs will be served with.
        """
        if provider == "openai_chatgpt":
            if secret_id is None:
                raise refused_field("secret_id", "Choose the official ChatGPT grant first")
            choices = await OrganizationSecretService(self.db).chatgpt_models(ctx, secret_id)
            selected = next((entry for entry in choices if entry.id == model), None)
            if selected is None:
                raise refused_field("model", "Select a model available to this ChatGPT account")
            return selected
        endpoint = base_url if CUSTOM_LISTINGS.get(provider) else None
        secrets = OrganizationSecretService(self.db)
        api_key = (
            await secrets.listing_key(
                ctx,
                provider,
                secret_id=secret_id,
                sent_to=None if endpoint is None else get_provider(provider).sent_to(endpoint),
            )
            if CUSTOM_LISTINGS.get(provider)
            else await secrets.listing_key(ctx, provider)
        )
        models, _ = await models_for(
            provider, api_key=api_key, base_url=endpoint, api=api, region=region
        )
        return next((entry for entry in models if entry.id == model), None)

    async def _check_label_free(self, ctx: Principal, label: str) -> None:
        """Refuse a label another profile in this organization already carries."""
        if await credential_repo.get_profile_by_label(
            self.db, label, organization_id=ctx.organization_id
        ):
            raise AlreadyExistsError(
                message=(
                    f"A model named '{label}' already exists. Agents pick a model by this name, "
                    "so it has to be unique - name this one for what makes it different, or "
                    "change the existing model's key or endpoint instead of adding another."
                ),
                details={"label": label},
            )

    async def _check_key(
        self, ctx: Principal, secret_id: UUID, *, provider: str, sent_to: str | None
    ) -> None:
        """The key has to be this organization's, the caller's to lend, for this
        provider, and stored for the endpoint it will be sent to.

        A Tavily key behind an OpenAI model authenticates against nothing. And a
        model is shared with everyone who can pick it, so keying one with a secret
        lends that secret: whoever does it has to be able to see the key in the
        vault themselves. The picker only offers what they can see, but the API
        takes an id. A key they cannot see is refused in the same words as one
        that does not exist, so the refusal cannot be used to map the vault.

        Seeing a key is not reading it, so an endpoint of the caller's choosing
        must be one stored with the key's value; the provider's own API needs none.
        """
        secret = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if (
            secret is None
            or not (
                await AuthorizationService(self.db).authorize(
                    ctx,
                    Action.SECRETS_VIEW,
                    SecretTarget(secret_id=secret.id, row=secret),
                )
            ).allowed
        ):
            raise BadRequestError(
                message="That key is not in this organization's vault",
                details={"secret_id": str(secret_id)},
            )
        if secret.purpose != provider:
            raise BadRequestError(
                message=f"That key is for {secret.purpose}, not {provider}",
                details={"secret_purpose": secret.purpose, "provider": provider},
            )
        if sent_to is not None and not may_send(secret.endpoints, sent_to):
            raise refused_field(
                "base_url", NOT_STORED_FOR_ADDRESS, reason=NOT_STORED_FOR_ADDRESS_REASON
            )

    async def _check_member_assertion(
        self,
        ctx: Principal,
        assertion: MemberAssertion,
        *,
        provider: str,
        base_url: str | None,
    ) -> None:
        """The signing key is lent as a provider key is, and only to the organization's own endpoint.

        A token signed with it vouches for a member until it expires, so it is as
        good as the key for that long: the key has to be this organization's
        member assertion key, one the caller can see in the vault, and stored for
        the endpoint the requests go to - set by whoever typed its value, so that
        nobody who can only see it has assertions sent to a server of their own.
        A vendor's public API is never told who the organization's members are.
        """
        if provider not in MEMBER_ASSERTION_PROVIDERS or base_url is None:
            raise refused_field(
                "member_assertion",
                "Only a profile on your own OpenAI-compatible endpoint can tell it which "
                "member each request is for",
            )
        secret = await organization_secret_repo.get(
            self.db, assertion.secret_id, organization_id=ctx.organization_id
        )
        if (
            secret is None
            or not (
                await AuthorizationService(self.db).authorize(
                    ctx,
                    Action.SECRETS_VIEW,
                    SecretTarget(secret_id=secret.id, row=secret),
                )
            ).allowed
        ):
            raise BadRequestError(
                message="That signing key is not in this organization's vault",
                details={"secret_id": str(assertion.secret_id)},
            )
        if secret.purpose != MEMBER_ASSERTION_PURPOSE:
            raise refused_field(
                "member_assertion",
                f"That key is for {secret.purpose}, not for model gateway member assertions",
            )
        if not may_send(secret.endpoints, get_provider(provider).sent_to(base_url)):
            raise refused_field(
                "member_assertion", NOT_STORED_FOR_ADDRESS, reason=NOT_STORED_FOR_ADDRESS_REASON
            )

    async def _get_profile(self, ctx: Principal, profile_id: UUID) -> ModelProfile:
        """The profile, locked until this transaction ends: every caller writes it."""
        profile = await credential_repo.get_profile(
            self.db, profile_id, organization_id=ctx.organization_id, for_update=True
        )
        if profile is None:
            raise NotFoundError(
                message="Model profile not found", details={"profile_id": str(profile_id)}
            )
        return profile

    async def update_profile(
        self, ctx: Principal, profile_id: UUID, changes: ModelProfileUpdate
    ) -> ModelProfile:
        """Change a model's key, endpoint, API, settings or name, keeping its id (#2478).

        The id is what every agent names, so an edit moves all of them at once:
        rotating a key or pointing a model at a gateway is one write, not a new
        profile and a republish of every agent. The provider and the model id stay;
        a different model is a different profile.

        The result is validated as a whole, by the rules creation applies, because
        an edit is the same profile arriving at a new combination. The key is
        checked against the vault - the caller has to be able to see it - when it
        changes *and* when the endpoint does: the endpoint is where the key is sent,
        so moving a model keyed by a colleague's private key to another host lends
        that key as surely as choosing it. A label, params or API change sends the
        key nowhere new and is not checked again.

        An endpoint change without an API keeps an API that was chosen on purpose,
        and moves one that was only the old endpoint's default to the new one's -
        the rule creation applies to an omitted API. Clearing a gateway therefore
        returns a profile on Chat Completions to the provider's own Responses.

        A member assertion is checked as on creation when it changes and when
        the endpoint does, for the reason the key is: its key goes where the
        requests go. Its header is checked against the profile's `extra_headers`
        when either changes.

        Audited with the names of the fields that changed and never their values -
        a URL can carry more than a host, and a key id says which secret moved.
        An edit that changes nothing writes nothing and records nothing.

        Raises:
            NotFoundError: If the profile is not this organization's.
            BadRequestError: On the combinations creation refuses, or a key that is
                not this organization's, not the caller's to see, or for another
                provider - the provider's key and a member assertion's alike.
            AlreadyExistsError: If the new label is taken.
            AuthorizationError: If prices are changed or reset, or a profile with custom
                prices is moved to a different key, endpoint or raw request settings,
                without budgets:manage.
        """
        can_manage_budgets = PrincipalService.holds(ctx, Perm.BUDGETS_MANAGE)
        if "custom_pricing" in changes.model_fields_set and not can_manage_budgets:
            raise AuthorizationError(
                message="Changing model prices requires budgets:manage",
                details={"permission": Perm.BUDGETS_MANAGE.value},
            )
        profile = await self._get_profile(ctx, profile_id)
        if changes.custom_pricing is not None:
            await CurrencyService(self.db).validate_pricing(changes.custom_pricing)
        spec = get_provider(profile.provider)
        sent = changes.model_fields_set

        secret_id = changes.secret_id if "secret_id" in sent else profile.secret_id
        base_url = profile.base_url
        if "base_url" in sent:
            base_url = (
                None
                if changes.base_url is None
                else await _checked_endpoint(spec, changes.base_url)
            )
        api: ModelApi | None = _stored_api(profile.api)
        if "api" in sent:
            api = changes.api if changes.api is not None else spec.default_api(base_url)
        elif api == spec.default_api(profile.base_url):
            api = spec.default_api(base_url)
        region: ModelRegion | None = _stored_region(profile.region)
        if "region" in sent:
            region = changes.region if changes.region is not None else spec.default_region()
        _check_shape(spec, secret_id=secret_id, base_url=base_url, api=api, region=region)

        if (
            is_decision_api(profile.provider, api) or profile.provider == "openai_chatgpt"
        ) and profile.fallback_profile_ids:
            raise refused_field(
                "api",
                "Official ChatGPT plan usage requires a profile without automatic fallbacks"
                if profile.provider == "openai_chatgpt"
                else "This profile has fallbacks. Create a separate decision model profile without fallbacks",
            )

        wanted: dict[str, object] = {
            "secret_id": secret_id,
            "base_url": base_url,
            "api": api,
            "region": region,
            # Saved with no key means meant to run with none (`_check_shape` has
            # just allowed it); saved with one means it needs one, so a later
            # delete of that key reads as "no key" rather than as self-hosted.
            # An edit that leaves the key alone keeps the intent stored: renaming
            # a gateway profile whose key was deleted does not make it keyless.
            "runs_without_key": secret_id is None
            and ("secret_id" in sent or profile.runs_without_key),
        }
        if "custom_pricing" in sent:
            wanted["custom_pricing"] = (
                changes.custom_pricing.model_dump(mode="json")
                if changes.custom_pricing is not None
                else None
            )
        if changes.label is not None:
            wanted["label"] = changes.label
        if changes.params is not None:
            wanted["params"] = changes.params
        if "member_assertion" in sent:
            wanted["member_assertion"] = (
                None
                if changes.member_assertion is None
                else changes.member_assertion.model_dump(mode="json")
            )
        update_data = {
            field: value for field, value in wanted.items() if getattr(profile, field) != value
        }
        if not update_data:
            return profile

        if (
            not can_manage_budgets
            and profile.custom_pricing is not None
            and (
                update_data.keys() & {"secret_id", "base_url", "runs_without_key"}
                or (
                    changes.params is not None
                    and any(
                        profile.params.get(setting) != changes.params.get(setting)
                        for setting in ("extra_body", "extra_headers")
                    )
                )
            )
        ):
            raise AuthorizationError(
                message="Changing the connection for a custom-priced model requires budgets:manage",
                details={"permission": Perm.BUDGETS_MANAGE.value},
            )

        if changes.label is not None and "label" in update_data:
            await self._check_label_free(ctx, changes.label)
        if secret_id is not None and (
            changes.custom_pricing is not None
            or ("secret_id" in update_data and profile.custom_pricing is not None)
        ):
            await hold_subject(self.db, LockScope.MODEL_PRICING_PER_SECRET, secret_id)
        if secret_id is not None and ("secret_id" in update_data or "base_url" in update_data):
            await self._check_key(
                ctx,
                secret_id,
                provider=profile.provider,
                sent_to=spec.sent_to(base_url) if base_url is not None else None,
            )
        assertion = (
            changes.member_assertion
            if "member_assertion" in sent
            else _stored_assertion(profile.member_assertion)
        )
        if assertion is not None and update_data.keys() & {"member_assertion", "params"}:
            _check_header_free(
                assertion, changes.params if changes.params is not None else profile.params
            )
        # The signing key goes where the requests go, so a new endpoint is checked
        # against it exactly as a new key is.
        if assertion is not None and update_data.keys() & {"member_assertion", "base_url"}:
            await self._check_member_assertion(
                ctx, assertion, provider=profile.provider, base_url=base_url
            )
        updated = await credential_repo.update_profile(
            self.db, organization_id=ctx.organization_id, profile=profile, update_data=update_data
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="model_profile.updated",
            target_type="model_profile",
            target_id=str(profile.id),
            details={"fields": sorted(update_data)},
        )
        return updated

    async def delete_profile(self, ctx: Principal, profile_id: UUID) -> None:
        """Delete a model profile no agent uses.

        Refused while an agent's draft, the version it serves or a version an
        environment pins names the profile anywhere - as its model, a reviewer's,
        a specialist's or a capability's (#2478) - archived agents included, since
        unarchiving one restores the version it served. The id is what those
        agents run on, so deleting it would leave each without a model until
        somebody edits and republishes it. The refusal names the agents the caller can see
        and counts the rest; to replace a model's key, edit the profile instead.

        Raises:
            NotFoundError: If the profile is not this organization's.
            InUseError: If an agent still names it.
            ConcurrentChangeError: A queued or running eval run has a side on it.
                Removing it would null that side's model, and its remaining cases
                would answer on another model than the ones before them.
        """
        # Exclusive against every write that can name a profile - a draft save,
        # a publish, a promotion - which take it shared: the check below and the
        # delete are then one step as far as those writes can see (#2478).
        await hold_subject(self.db, LockScope.MODEL_PROFILE_REFERENCES, ctx.organization_id)
        profile = await self._get_profile(ctx, profile_id)
        users = await agent_repo.naming_model_profile(
            self.db, organization_id=ctx.organization_id, profile_id=profile_id
        )
        if users:
            visible = await AuthorizationService(self.db).accessible_ids(
                ctx, Action.AGENTS_CONFIGURATION, users
            )
            named = [agent for agent in users if agent.id in visible]
            hidden = len(users) - len(named)
            names = ", ".join(agent.name for agent in named)
            # An archived agent cannot publish, so "move it" is not something it
            # can do where it is: it is deleted, or restored and moved.
            archived = sum(agent.status == AgentStatus.ARCHIVED.value for agent in named)
            raise InUseError(
                message=(
                    f"Model '{profile.label}' is used by {len(users)} "
                    f"agent{'' if len(users) == 1 else 's'}"
                    + (f": {names}" if names else "")
                    + (f" and {hidden} you cannot see" if named and hidden else "")
                    + ". Move them to another model first, or change this model's key "
                    "in place instead of deleting it."
                    + (
                        f" {archived} of them {'is' if archived == 1 else 'are'} archived: "
                        "delete those, or restore and move them."
                        if archived
                        else ""
                    )
                ),
                details={
                    "profile_id": str(profile_id),
                    "agents": [
                        {
                            "id": agent.id,
                            "name": agent.name,
                            "archived": agent.status == AgentStatus.ARCHIVED.value,
                        }
                        for agent in named
                    ],
                    "hidden_agents": hidden,
                },
            )
        live = await eval_run_repo.count_live_with_model(
            self.db, model_profile_id=profile_id, organization_id=ctx.organization_id
        )
        if live:
            raise ConcurrentChangeError(
                message=(
                    f"{live} eval run(s) on this model are still queued or running. "
                    "Remove it once they finish, or cancel them first."
                ),
                details={"profile_id": str(profile_id), "eval_runs": live},
            )
        # The organization's proactive work may run on this model. Its column
        # clears itself on delete, and on without a model is off in practice - so
        # it is switched off here, in the same transaction, rather than left
        # saying it is on (Codex on #2324).
        await organization_repo.stop_proactivity_on(
            self.db, organization_id=ctx.organization_id, model_profile_id=profile_id
        )
        await system_agent_repo.disable_for_model(
            self.db, organization_id=ctx.organization_id, model_profile_id=profile_id
        )
        await credential_repo.delete_profile(
            self.db, profile.id, organization_id=ctx.organization_id
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="model_profile.deleted",
            target_type="model_profile",
            target_id=str(profile_id),
        )

    async def resolve_credential(
        self, organization_id: UUID, profile: ModelProfile
    ) -> ResolvedCredential:
        """The key this model runs on, from whichever store holds it.

        Public because it has a second caller now: transcription runs on the
        credential the organization already configured for a provider, and a
        second implementation of "find the key for this profile" is how the two
        stores came apart in the first place.

        A vault secret first: that is the one people manage, and picking
        "OpenRouter" there is what makes OpenRouter's models runnable. A legacy
        `credential` is the fallback, so profiles created before the two stores
        were joined keep working without a migration that rewrites them.

        A keyless provider with an endpoint has no secret to resolve and is not an
        error: an Ollama or a LiteLLM proxy on this network authenticates nothing,
        which is why `NoSecret` is a kind the runtime can hold.

        **Both halves are required.** `keyless` is true of `openai` too, because
        OpenAI-compatible servers exist - so "keyless" alone does not distinguish a
        deliberate self-hosted profile from one whose key was deleted, and the
        foreign key is `ON DELETE SET NULL`, which makes that second case ordinary.
        The endpoint is what tells them apart: without one there is nowhere to send
        the request, and the honest answer is the same refusal as before.
        """
        pricing = (
            TokenPricing.model_validate(profile.custom_pricing)
            if profile.custom_pricing is not None
            else None
        )
        exchange_rates = await CurrencyService(self.db).rates_for(
            pricing, include_provider_rates=profile.provider == "stav"
        )
        member_assertion = await member_assertion_signer(self.db, organization_id, profile)
        if profile.secret_id is None:
            if not lacks_key(
                profile.provider,
                secret_id=None,
                base_url=profile.base_url,
                runs_without_key=profile.runs_without_key,
            ):
                return ResolvedCredential(
                    provider=profile.provider,
                    custom_pricing=pricing,
                    exchange_rates=dict(exchange_rates),
                    profile_id=profile.id,
                    secret=NoSecret(),
                    base_url=profile.base_url,
                    api=_stored_api(profile.api),
                    region=_stored_region(profile.region),
                    member_assertion=member_assertion,
                )
            raise BadRequestError(
                message=(
                    f"Model '{profile.label}' has no key configured - its key was deleted "
                    "or never set. Choose a key for it in the Builder's model panel"
                ),
                details={"profile_id": str(profile.id)},
            )
        secret = await organization_secret_repo.get(
            self.db, profile.secret_id, organization_id=organization_id
        )
        if secret is None:
            raise BadRequestError(
                message=f"Model '{profile.label}' points at a key this organization no longer has",
                details={"profile_id": str(profile.id)},
            )
        if profile.base_url is not None and not may_send(
            secret.endpoints, get_provider(profile.provider).sent_to(profile.base_url)
        ):
            raise BadRequestError(
                message=(
                    f"Model '{profile.label}' sends its key to an endpoint the key is not "
                    f"stored for. {NOT_STORED_FOR_ADDRESS}"
                ),
                details={"profile_id": str(profile.id)},
            )
        value = unseal_secret(
            secret.sealed_secret,
            kind=SecretKind(secret.kind),
            scope=VaultScope.organization(organization_id),
            key_version=secret.key_version,
        )
        return ResolvedCredential(
            provider=profile.provider,
            custom_pricing=pricing,
            exchange_rates=dict(exchange_rates),
            profile_id=profile.id,
            secret=value,
            credential_id=secret.id,
            authorization_generation=secret.authorization_generation,
            routing=_credential_routing(value),
            # A ChatGPT sign-in rotates as it is used, so the provider is handed
            # the secret's place in the vault rather than only what it holds now.
            chatgpt_source=(
                _chatgpt_source(organization_id, secret.id, secret.authorization_generation)
                if isinstance(value, OpenAIChatGPTSecret)
                else None
            ),
            credential_source=(
                VaultCodexCredentials(
                    organization_id=organization_id,
                    secret_id=secret.id,
                    organization_shared=organization_codex_sign_in(secret, organization_id),
                )
                if isinstance(value, OpenAICodexSecret)
                else None
            ),
            # The profile's, not the secret's. A secret says what authenticates;
            # where the request is sent is the profile's business, so the same key
            # can front a staging proxy and a production one as two profiles.
            # This was hardcoded to `None`, which is why no deployment could reach
            # a gateway however carefully it stored the URL.
            base_url=profile.base_url,
            api=_stored_api(profile.api),
            region=_stored_region(profile.region),
            member_assertion=member_assertion,
        )

    async def resolve(
        self,
        ctx: Principal,
        *,
        profile_id: UUID | None = None,
        decision: bool = False,
    ) -> ModelRequestSpec:
        """Resolve the model a run should use, credentials included.

        A personal ChatGPT sign-in is one person's subscription, so a run reaches it only
        for somebody who may see it in the vault - a model shared with the whole
        organization does not lend everybody that person's plan. A fallback on
        one is left out of the chain rather than failing the run.

        Raises:
            AuthorizationError: If the model itself runs on a sign-in the
                caller may not use.
        """
        spec = await self._resolve_in(ctx.organization_id, profile_id=profile_id, decision=decision)
        person = sign_in_person(ctx)
        if not await _may_spend(spec.credential, person):
            raise AuthorizationError(
                message=(
                    f"Model '{spec.label}' runs on a person's own subscription, "
                    "which only they can use from their own signed-in session"
                ),
                details={"profile_id": str(spec.profile_id)},
            )
        usable = [entry for entry in spec.fallbacks if await _may_spend(entry.credential, person)]
        if person is None or not any(
            _personal_gateway(credential)
            for credential in (spec.credential, *(entry.credential for entry in usable))
        ):
            return spec if len(usable) == len(spec.fallbacks) else replace(spec, fallbacks=usable)
        # Subscription accounts are the runner's own: bound only now, to the
        # person `_may_spend` just admitted.
        return replace(
            spec,
            credential=await bind_to_person(self.db, spec.credential, ctx.organization_id, person),
            fallbacks=[
                entry._replace(
                    credential=await bind_to_person(
                        self.db, entry.credential, ctx.organization_id, person
                    )
                )
                for entry in usable
            ],
        )

    async def resolve_for_organization(
        self,
        organization_id: UUID,
        *,
        profile_id: UUID | None = None,
    ) -> ModelRequestSpec:
        """The same resolution, for work that has an organization but no caller.

        An ownerless Codex secret shared with this organization works here.
        A personal sign-in cannot be spent and is omitted from fallbacks.

        Raises:
            BadRequestError: If the model itself needs a personal sign-in.
        """
        spec = await self._resolve_in(organization_id, profile_id=profile_id)
        if not await _may_spend(spec.credential, None):
            raise BadRequestError(
                message=(
                    f"Model '{spec.label}' runs on a person's own subscription, which "
                    "background work cannot use - pick a model on an API key"
                ),
                details={"profile_id": str(spec.profile_id)},
            )
        usable = [entry for entry in spec.fallbacks if await _may_spend(entry.credential, None)]
        return spec if len(usable) == len(spec.fallbacks) else replace(spec, fallbacks=usable)

    async def profile_for_organization(
        self, organization_id: UUID, *, profile_id: UUID | None
    ) -> ModelProfile:
        """Read the tenant's model identity without opening its credentials.

        A paired-device model uses this identity for attribution while replacing
        inference; it must not require a usable cloud credential first.
        """
        profile = None
        if profile_id is not None:
            profile = await credential_repo.get_profile(
                self.db, profile_id, organization_id=organization_id
            )
            if profile is None:
                raise NotFoundError(
                    message="Model profile not found", details={"profile_id": str(profile_id)}
                )
        else:
            # No fallback to "the organization's default". A model an agent did
            # not choose is a model somebody else's change can swap underneath
            # it - the same spec answering on a different model, at a different
            # price, because a flag moved on another page. An agent names its
            # model, and publish validation refuses a spec that does not.
            raise NotFoundError(
                message="This agent has no model selected",
            )

        return profile

    async def _resolve_in(
        self,
        organization_id: UUID,
        *,
        profile_id: UUID | None = None,
        decision: bool = False,
    ) -> ModelRequestSpec:
        """The profile and its fallbacks with their credentials, whoever is asking.

        Which model an organization runs on is a fact about that organization,
        not a permission decision - nothing here consults a role, and the
        request that *was* authorized may have finished hours ago. Background
        ingestion is the case: a document is parsed by a worker long after the
        upload that was allowed, and it still has to reach the same profile and
        unseal the same key. Taking the organization directly says that plainly,
        instead of inventing a caller for the sake of a signature.

        An explicit profile is required. There is no organization or environment
        default: a deployment serving several tenants must never quietly swap
        the model somebody chose or bill a platform-wide key.

        Raises:
            NotFoundError: If the named profile is missing or none was selected.
            BadRequestError: If the profile names a known non-chat model.
        """
        profile = await self.profile_for_organization(organization_id, profile_id=profile_id)

        native_decision = is_decision_api(profile.provider, profile.api)
        if native_decision and not decision:
            raise BadRequestError(
                message="This profile serves decisions, not conversation. Select a chat model."
            )
        outputs = model_outputs(profile.provider, profile.model, base_url=profile.base_url)
        if not outputs.chat:
            raise BadRequestError(
                message=not_chat_refusal(profile.label, profile.model, outputs),
                details={"profile_id": str(profile.id)},
            )
        credential = await self.resolve_credential(organization_id, profile)

        fallbacks: list[ProfileFallback] = []
        fallback_ids = [UUID(pid) for pid in profile.fallback_profile_ids[:MAX_FALLBACK_DEPTH]]
        if native_decision and fallback_ids:
            raise BadRequestError(
                message="A decision model cannot switch models automatically. Remove its fallbacks or create a separate profile."
            )
        if fallback_ids:
            by_id = await credential_repo.get_profiles_by_ids(
                self.db, fallback_ids, organization_id=organization_id
            )
            for fallback_id in fallback_ids:
                fallback = by_id.get(fallback_id)
                if fallback is None:
                    # A deleted fallback should degrade the chain, not the run.
                    logger.warning(
                        "Model profile %s lists missing fallback %s", profile.id, fallback_id
                    )
                    continue
                if (
                    fallback.provider == "openai_chatgpt"
                    or is_decision_api(fallback.provider, fallback.api)
                    or not model_outputs(
                        fallback.provider, fallback.model, base_url=fallback.base_url
                    ).chat
                ):
                    # A speech or embedding model cannot take over a conversation
                    # (#2487): publish refuses one, and a fallback added to the
                    # profile afterwards degrades the chain the same way.
                    logger.warning(
                        "Model profile %s lists fallback %s, which cannot be an automatic chat fallback; skipping",
                        profile.id,
                        fallback.id,
                    )
                    continue
                try:
                    fallbacks.append(
                        ProfileFallback(
                            await self.resolve_credential(organization_id, fallback),
                            fallback.model,
                            dict(fallback.params),
                        )
                    )
                except BadRequestError:
                    logger.warning(
                        "Fallback profile %s is not usable; skipping", fallback.id, exc_info=True
                    )

        return ModelRequestSpec(
            profile_id=profile.id,
            label=profile.label,
            provider=profile.provider,
            model=profile.model,
            params=dict(profile.params),
            credential=credential,
            secret_id=profile.secret_id,
            fallbacks=fallbacks,
            # The primary's window, even when the chain has fallbacks: a
            # `FallbackModel` has no window of its own to resolve, and the model
            # a run actually reaches is not known until one has refused.
            context_length=profile.context_length,
        )


def _personal_gateway(credential: ResolvedCredential) -> bool:
    provider = PROVIDERS.get(credential.provider)
    return provider is not None and provider.personal_gateway


async def _may_spend(credential: ResolvedCredential, user_id: UUID | None) -> bool:
    """Whether this person's run may use the credential - only a sign-in is anyone's own.

    An organization-wide Codex model can also run without a signed-in person.
    """
    if _personal_gateway(credential):
        return user_id is not None
    if credential.provider == "openai_chatgpt":
        return (
            user_id is not None
            and credential.chatgpt_source is not None
            and await credential.chatgpt_source.visible_to(user_id)
        )
    source = credential.credential_source
    if not isinstance(source, VaultCodexCredentials):
        return True
    return source.organization_shared or (user_id is not None and await source.visible_to(user_id))


def sign_in_person(ctx: Principal) -> UUID | None:
    """The person whose ChatGPT sign-ins this context may reach, or None for nobody.

    Only somebody actually asking: a publisher standing in for a visitor, and a
    key's issuer standing behind whoever holds it, are an account to bill, not
    the person whose subscription it is. Persisted run contexts retain a key's
    scope ceiling even without its live credential object; losing that object
    must never turn a key holder into a signed-in person. A run asks this
    (`ModelProfileService.resolve`), and so does publish (#2546): a context that
    may not spend a sign-in may not point an agent at one either.
    """
    if (
        ctx.subject_is_publisher_fallback
        or ctx.api_key_id is not None
        or ctx.key_scopes is not None
    ):
        return None
    return ctx.user_id


def _chatgpt_source(
    organization_id: UUID, secret_id: UUID, generation: UUID
) -> VaultChatGPTCredentials:
    from app.services.chatgpt_plan import VaultChatGPTCredentials

    return VaultChatGPTCredentials(
        organization_id=organization_id, secret_id=secret_id, generation=generation
    )


def native_runtime_availability() -> NativeRuntimeAvailability:
    """Report deployment eligibility switches without inspecting personal credentials."""
    return NativeRuntimeAvailability(
        codex=settings.CODEX_NATIVE_CONVERSATION_ENABLED,
        claude_code=settings.CLAUDE_NATIVE_CONVERSATION_ENABLED,
        external=settings.EXTERNAL_NATIVE_CONVERSATION_ENABLED,
    )
