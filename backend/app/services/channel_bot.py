"""ChannelBotService - business logic for bot management (PostgreSQL async).

A bot token is sealed with :mod:`app.core.vault`, bound to the organization the
bot belongs to. It used to be Fernet-encrypted with one deployment-wide key,
which meant a ciphertext copied from one tenant's row into another's decrypted
happily - the token itself is what talks to Slack or Telegram as that
organization, so that was a tenant boundary with nothing behind it.
"""

import hashlib
import logging
import secrets
from dataclasses import replace
from typing import Any, cast
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from pydantic import JsonValue, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.audit import record_audit
from app.core.background import spawn_after_commit
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.core.secret_kinds import endpoint_origin
from app.core.vault import SealedSecret, VaultScope, seal, unseal
from app.db.models.agent import AgentStatus
from app.db.models.agent_exposure import AgentExposure
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.teams_conversation import TeamsConversation
from app.db.updates import cleared, writable
from app.repositories import (
    agent_environment_repo,
    agent_exposure_repo,
    agent_repo,
    channel_bot_repo,
    channel_identity_repo,
    channel_session_repo,
    discord_role_mapping_repo,
    mcp_connection_repo,
    member_repo,
    organization_assistant_repo,
    teams_conversation_repo,
    whatsapp_customer_repo,
)
from app.schemas.channel_bot import (
    SELF_HOSTED,
    AccessPolicy,
    BotAgent,
    ChannelBotCreate,
    ChannelBotRead,
    ChannelBotUpdate,
    ChannelDiagnosticCheck,
    ChannelDiagnosticsRead,
    InheritedSpeechToTextRead,
    PublicLineRead,
    WhatsAppCustomerList,
    WhatsAppCustomerRead,
    WhatsAppLateTemplateChoice,
)
from app.services.authz import PrincipalService
from app.services.channels import (
    INBOUND_PATHS,
    SECRET_MINTED_BY_US,
    STREAM_ONLY,
    connection_state,
    get_adapter,
    inbound_webhook_url,
    prepare_adapter,
)
from app.services.channels.base import IncomingMessage
from app.services.channels.email import is_address
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.feishu_auth import (
    FeishuCredentials,
    FeishuRegion,
    FeishuSecrets,
    room_scope,
)
from app.services.channels.feishu_auth import user_key as feishu_user_key
from app.services.channels.google_chat_auth import GoogleChatCredentials
from app.services.channels.identity_scope import canonical_matrix_server
from app.services.channels.imessage import TAPBACK_REACTIONS
from app.services.channels.imessage_transport import BridgeCredentials
from app.services.channels.public_line import (
    PLATFORMS_THAT_ANSWER_STRANGERS,
    answers_unlinked_on,
    bot_answers_unlinked_direct,
    bot_served_spec,
    reach_of,
    refuse_without_ceiling,
)
from app.services.channels.slack_manifest import slack_manifest
from app.services.channels.sms import split_credentials
from app.services.channels.supervisor import close_inbound_stream, open_inbound_stream
from app.services.channels.teams import ConversationRef
from app.services.channels.teams_auth import TeamsCredentials
from app.services.channels.teams_package import teams_app_package
from app.services.channels.webhooks import SEND_HEALTH_PLATFORMS
from app.services.channels.whatsapp_erasure import (
    CustomerErasure,
    NamedBy,
    Via,
    WhatsAppErasureService,
)
from app.services.channels.whatsapp_graph import (
    TOKEN_REFUSED,
    WhatsAppCredentials,
    WhatsAppGraph,
    WhatsAppGraphError,
    WhatsAppMessagingHealth,
    WhatsAppTokenRefused,
)
from app.services.channels.whatsapp_templates import LateTemplate, to_stored, usable_templates
from app.services.channels.zalo_format import TOKEN_PATTERN as ZALO_TOKEN_PATTERN
from app.services.custom_role import choice_of, ctx_role_perms, may_assign
from app.services.speech_to_text import SELF_HOSTED_IS_THE_ORGANIZATIONS
from app.services.speech_to_text import is_offered as stt_is_offered
from app.services.speech_to_text import via_connection as stt_via_connection
from app.services.speech_to_text_settings import SpeechToTextSettingsService
from app.services.transcription import TranscriptionService

logger = logging.getLogger(__name__)


def seal_bot_token(token: str, *, organization_id: UUID) -> SealedSecret:
    """Seal a bot token for the organization that owns the bot."""
    return seal(token, scope=VaultScope.organization(organization_id))


def unseal_bot_token(bot: ChannelBot) -> str:
    """Recover a bot's token.

    A module-level function rather than a method because the inbound paths -
    the webhook router and the polling loop at startup - have the row and no
    service, and the row is what carries the organization the envelope is bound
    to.

    A Teams bot's token is its client secret, and signing in needs the app and
    tenant beside it; the three travel as one string, so every adapter call
    still takes one token (#1985). A WhatsApp bot's is its access token with the
    number it sends from, composed the same way (#2076).
    """
    token = unseal(
        bot.token_encrypted,
        scope=VaultScope.organization(bot.organization_id),
        key_version=bot.secret_key_version,
    )
    if bot.platform == "teams":
        return TeamsCredentials(
            app_id=bot.teams_app_id or "",
            tenant_id=bot.teams_tenant_id or "",
            client_secret=token,
        ).encode()
    if bot.platform == "google_chat":
        return GoogleChatCredentials.decode(token).encode(
            cache_scope=f"{bot.organization_id}:{bot.id}:{bot.authorization_generation}"
        )
    if bot.platform == "feishu":
        return FeishuCredentials(
            region=cast(FeishuRegion, bot.feishu_region or ""),
            app_id=bot.feishu_app_id or "",
            app_secret=FeishuSecrets.decode(token).app_secret,
            room_scope=room_scope(
                bot.organization_id,
                bot.feishu_region or "",
                bot.feishu_app_id or "",
                bot.feishu_tenant_key or "",
            ),
            cache_scope=f"{bot.organization_id}:{bot.id}:{bot.authorization_generation}",
        ).encode()
    if bot.platform == "imessage":
        secret = unseal_webhook_secret(bot)
        return BridgeCredentials(
            bot_id=bot.id,
            server=bot.api_base_url or "",
            password=SecretStr(token),
            webhook_secret=SecretStr(secret) if secret is not None else None,
        ).encode()
    if bot.platform == "whatsapp":
        return WhatsAppCredentials(
            bot_id=str(bot.id),
            access_token=token,
            phone_number_id=bot.whatsapp_phone_number_id or "",
        ).encode()
    return token


def unseal_webhook_secret(bot: ChannelBot) -> str | None:
    """The secret an inbound webhook is authenticated against, or None if unset.

    A module-level function for the same reason :func:`unseal_bot_token` is: the
    two webhook routes hold the row and no service, and the row carries the
    organization the envelope is bound to.

    None is the caller's problem to name, and both callers name it the same way -
    a webhook that cannot be authenticated is refused rather than trusted.
    """
    if bot.webhook_secret_encrypted is None:
        return None
    return unseal(
        bot.webhook_secret_encrypted,
        scope=VaultScope.organization(bot.organization_id),
        key_version=bot.secret_key_version,
    )


def unseal_feishu_secrets(bot: ChannelBot) -> FeishuSecrets:
    """A Feishu bot's App Secret and Verification Token, for an inbound check or a call.

    Raises:
        ValueError: If the sealed envelope is not one this build reads.
    """
    return FeishuSecrets.decode(
        unseal(
            bot.token_encrypted,
            scope=VaultScope.organization(bot.organization_id),
            key_version=bot.secret_key_version,
        )
    )


def unseal_whatsapp_verify_token(bot: ChannelBot) -> str | None:
    """The token Meta's subscription handshake is checked against, or None if unset."""
    if bot.whatsapp_verify_token_encrypted is None:
        return None
    return unseal(
        bot.whatsapp_verify_token_encrypted,
        scope=VaultScope.organization(bot.organization_id),
        key_version=bot.secret_key_version,
    )


def unseal_slack_signing_secret(bot: ChannelBot) -> str | None:
    """The secret inbound Slack events are verified with, or None if unset.

    None is the caller's problem to name: a webhook that cannot be verified
    must refuse, and the refusal should say which bot to configure.
    """
    if bot.slack_signing_secret_encrypted is None:
        return None
    return unseal(
        bot.slack_signing_secret_encrypted,
        scope=VaultScope.organization(bot.organization_id),
        key_version=bot.secret_key_version,
    )


def unseal_command_token(bot: ChannelBot) -> str | None:
    """The token a Mattermost `/agent` request is verified with, or None if unset."""
    if bot.command_token_encrypted is None:
        return None
    return unseal(
        bot.command_token_encrypted,
        scope=VaultScope.organization(bot.organization_id),
        key_version=bot.secret_key_version,
    )


def unseal_slack_app_token(bot: ChannelBot) -> str | None:
    """The app-level token Socket Mode connects with, or None if unset."""
    if bot.slack_app_token_encrypted is None:
        return None
    return unseal(
        bot.slack_app_token_encrypted,
        scope=VaultScope.organization(bot.organization_id),
        key_version=bot.secret_key_version,
    )


def _transcription_is_off() -> BadRequestError:
    """The refusal for a transcription pair named for a bot that does not transcribe.

    One sentence for create and update alike, so the form marks the same switch
    whichever it was saving.
    """
    return refused_field(
        "transcribe_voice_notes",
        "Transcription is off for this bot - turn it on to choose a model",
    )


def _key_without_pair() -> BadRequestError:
    """The refusal for a transcription key named with no pair of the bot's own."""
    return refused_field(
        "speech_to_text_secret_id",
        "A transcription key goes with the bot's own provider and model - an "
        "inheriting bot uses the key of the level it inherits from",
    )


class ChannelBotService:
    """Service for channel bot management.

    `organization_id` is the tenant every management call is scoped to. It is
    `None` only on the inbound path (webhook / poller), where no member is
    making the request and the bot row itself carries the organization - those
    callers may use :meth:`find_active`, :meth:`get_decrypted_token` and
    :meth:`queue_delivery`.
    """

    def __init__(self, db: AsyncSession, organization_id: UUID | None = None) -> None:
        self.db = db
        self.organization_id = organization_id

    @property
    def _org_id(self) -> UUID:
        """The tenant for management calls, or a loud failure if unscoped."""
        if self.organization_id is None:
            raise RuntimeError(
                "ChannelBotService was built without an organization - this instance may only "
                "serve inbound dispatch. Use the org-scoped dependency for management calls."
            )
        return self.organization_id

    def _reopen_stream(self, bot: ChannelBot) -> None:
        """Make this bot's inbound connection match the row it now has.

        One method for every write, because "does this change the stream" is a
        question with a long and growing answer - the token, the server address,
        the delivery mode and whether the bot is switched on at all - and a rule
        listing them is a rule the next column forgets. Reopening a stream
        nobody changed costs one reconnect.

        Deferred with `spawn_after_commit`, never spawned: a connection opened
        against a row the transaction then rolls back is one talking to
        somebody's Mattermost about a bot that does not exist. Every value the
        deferred coroutine needs is read out here, while the row is still
        attached to this session - it must hold primitives and nothing else.

        A bot in webhook mode has no stream to open, and neither has a paused
        one; both are *closed*, which is what makes switching a bot to webhooks
        or pausing it take effect now rather than at the next restart.
        """
        bot_id, platform = str(bot.id), bot.platform
        if bot.webhook_mode or not bot.is_active:
            spawn_after_commit(
                self.db,
                close_inbound_stream(bot_id=bot_id, platform=platform),
                name=f"close_channel_stream:{bot_id}",
            )
            return
        spawn_after_commit(
            self.db,
            open_inbound_stream(
                bot_id=bot_id,
                platform=platform,
                token=unseal_bot_token(bot),
                api_base_url=bot.api_base_url,
                app_token=unseal_slack_app_token(bot),
                approved_guild_ids=(
                    tuple(AccessPolicy.model_validate(bot.access_policy).discord_guild_ids)
                    if bot.platform == "discord"
                    else ()
                ),
            ),
            name=f"open_channel_stream:{bot_id}",
        )

    async def queue_message(self, bot: ChannelBot, incoming: IncomingMessage) -> None:
        """Commit-safe admission of a normalized message before the provider is acknowledged."""
        from app.services.channels.ingress import queue_message

        await queue_message(self.db, bot, incoming)

    async def queue_delivery(
        self, bot: ChannelBot, payload: dict[str, JsonValue], incoming: IncomingMessage
    ) -> None:
        """Persist an authenticated SMS/iMessage before the provider receives its acknowledgement."""
        from app.repositories import background_job as job_repo
        from app.services.background_jobs import enqueue
        from app.worker.jobs import PROCESS_CHANNEL_DELIVERY, ChannelDelivery

        if bot.platform not in {"sms", "imessage"}:
            raise ValueError("This delivery queue accepts SMS and iMessage only")
        job = ChannelDelivery.model_validate(
            {
                "organization_id": bot.organization_id,
                "bot_id": bot.id,
                "platform": bot.platform,
                "payload": payload,
            }
        )
        key = (
            f"channel:{bot.id}:{hashlib.sha256(incoming.message_id.encode()).hexdigest()}"
            if incoming.message_id
            else None
        )
        if (
            key is not None
            and await job_repo.get_by_idempotency_key(
                self.db, organization_id=bot.organization_id, idempotency_key=key
            )
            is not None
        ):
            return
        try:
            async with self.db.begin_nested():
                await enqueue(
                    self.db,
                    PROCESS_CHANNEL_DELIVERY,
                    job,
                    organization_id=bot.organization_id,
                    idempotency_key=key,
                    concurrency_key=f"channel:{bot.id}:{hashlib.sha256(incoming.platform_chat_id.encode()).hexdigest()}",
                )
        except IntegrityError:
            if (
                key is not None
                and await job_repo.get_by_idempotency_key(
                    self.db, organization_id=bot.organization_id, idempotency_key=key
                )
                is not None
            ):
                return
            raise

    async def create(
        self, data: ChannelBotCreate, *, actor_user_id: UUID | None = None
    ) -> ChannelBot:
        """Create a new channel bot with its credentials sealed, and open its stream.

        A polling bot is reached over a connection this process holds, and only
        the lifespan ever opened one - so registering a bot wrote a row and
        produced silence until somebody restarted the API.

        Raises:
            BadRequestError: If Slack-app credentials arrive on a bot that is
                not a Slack bot - accepting them would store secrets nothing
                will ever read - or a transcription pair arrives with
                transcription off, refused as an update refuses it rather than
                stored as a pair that can never run. Also a policy that opens
                the line to strangers on a bot that cannot take it, or with no
                spending limit to bound it.
        """
        self._check_slack_fields(data.platform, data.slack_signing_secret, data.slack_app_token)
        self._check_discord_policy(data.platform, data.access_policy)
        self._check_public_line(data.platform, data.access_policy)
        opens_the_line = answers_unlinked_on(data.platform, data.access_policy.model_dump())
        if opens_the_line:
            # No binding yet - a bot is bound after it exists - so only the
            # organization's cap can bound it.
            await refuse_without_ceiling(
                self.db, organization_id=self._org_id, spec=None, channel_bot_id=None
            )
        if data.speech_to_text_provider is not None:
            # The schema has already made the pair whole, and refused a key
            # without one, so the provider stands for all three.
            if not data.transcribe_voice_notes:
                raise _transcription_is_off()
            await self._check_key(
                data.speech_to_text_secret_id, provider=data.speech_to_text_provider
            )
        self._check_command_token(data.platform, data.command_token)
        self._check_sms(data)
        self._check_email(data)
        self._check_imessage_reaction(data.platform, data.ack_reaction)
        token = (
            self._feishu_secrets(data)
            if data.platform == "feishu"
            else self._checked_token(data.platform, data.token)
        )
        sealed = seal_bot_token(token, organization_id=self._org_id)
        webhook_secret = self._initial_webhook_secret(data)
        bot = await channel_bot_repo.create(
            self.db,
            organization_id=self._org_id,
            platform=data.platform,
            name=data.name,
            token_encrypted=sealed.ciphertext,
            secret_key_version=sealed.key_version,
            webhook_mode=data.webhook_mode,
            webhook_url=data.webhook_url,
            api_base_url=data.api_base_url,
            webhook_secret_encrypted=self._seal_at(webhook_secret, key_version=sealed.key_version),
            access_policy=data.access_policy.model_dump(),
            slack_signing_secret_encrypted=self._seal_at(
                data.slack_signing_secret, key_version=sealed.key_version
            ),
            slack_app_token_encrypted=self._seal_at(
                data.slack_app_token, key_version=sealed.key_version
            ),
            command_token_encrypted=self._seal_at(
                data.command_token, key_version=sealed.key_version
            ),
            transcribe_voice_notes=data.transcribe_voice_notes,
            teams_app_id=data.teams_app_id,
            teams_tenant_id=data.teams_tenant_id,
            whatsapp_phone_number_id=data.whatsapp_phone_number_id,
            whatsapp_account_id=data.whatsapp_account_id,
            feishu_region=data.feishu_region,
            feishu_app_id=data.feishu_app_id,
            feishu_tenant_key=data.feishu_tenant_key,
            whatsapp_verify_token_encrypted=self._seal_at(
                data.whatsapp_verify_token, key_version=sealed.key_version
            ),
            speech_to_text_provider=data.speech_to_text_provider,
            speech_to_text_model=data.speech_to_text_model,
            speech_to_text_secret_id=data.speech_to_text_secret_id,
            ack_reaction=data.ack_reaction,
            stream_answers=data.stream_answers,
            step_display=data.step_display,
            rate_answers=data.rate_answers,
        )
        if opens_the_line:
            await self._audit_public_line(bot, answers=True, actor_user_id=actor_user_id)
        self._reopen_stream(bot)
        return bot

    @staticmethod
    def _initial_webhook_secret(data: ChannelBotCreate) -> str | None:
        """The secret this bot's inbound webhook will be authenticated against.

        Supplied wins, because the platform that generated the token is the one
        that has to recognise it: a Mattermost outgoing webhook is created in its
        own System Console and *it* mints the token. Minting one here regardless
        is what made the Mattermost webhook path unusable - the bot looked
        configured and compared Mattermost's token against a local random string
        nobody could overwrite.

        Otherwise one is minted only where the deployment is the side that hands
        it over, which is Telegram's `setWebhook`. A bot in webhook mode on a
        platform we cannot tell gets none, and refuses inbound calls until an
        operator pastes the platform's own token - which is the honest state, not
        a broken one.
        """
        if data.webhook_secret is not None:
            return data.webhook_secret
        if data.webhook_mode and data.platform in SECRET_MINTED_BY_US:
            return secrets.token_urlsafe(32)
        return None

    def _seal_at(self, value: str | None, *, key_version: int) -> str | None:
        """Seal an optional credential at the row's key version.

        All of a bot's ciphertexts share one `secret_key_version` column, so a
        value sealed later must use the version the row already carries - or
        rotating the master key would leave a row whose column is honest about
        only some of its envelopes.
        """
        if value is None:
            return None
        return seal(
            value, scope=VaultScope.organization(self._org_id), key_version=key_version
        ).ciphertext

    async def _check_transcription(self, bot: ChannelBot, update_data: dict[str, Any]) -> None:
        """The transcription pair and its key, against what is already stored.

        The schema can only see the request, and a patch legitimately carries one
        field: somebody switching model keeps the provider. So the pairing is
        decided here, where the other half is known - a provider with no model has
        nothing to call and a model with no provider has nowhere to send it, and
        either alone is a setting that reads as configured and does nothing. That
        is the state somebody debugs by sending voice notes into silence.

        A pair goes with a key named beside it (`_check_key`). Changing the
        provider without naming a key is refused rather than keeping the old
        one: a key never carries over to another provider.

        Clearing is a pair too: both fields null, and the key with them, not a
        provider left pointing at nothing. Null is "inherit" since #1797; "off"
        is `transcribe_voice_notes`, and switching it off clears the pair and
        the key here so an off bot never carries an engine it will not use. A
        pair or a key named for a bot that is switched off in the same request,
        or that stays off, is refused for the same reason rather than dropped or
        stored - the answer `create` gives too.
        """
        fields = ("speech_to_text_provider", "speech_to_text_model", "speech_to_text_secret_id")
        if update_data.get("transcribe_voice_notes") is False:
            if any(update_data.get(field) is not None for field in fields):
                raise _transcription_is_off()
            for field in fields:
                update_data[field] = None
            return
        provider_given = "speech_to_text_provider" in update_data
        model_given = "speech_to_text_model" in update_data
        key_given = "speech_to_text_secret_id" in update_data
        if not provider_given and not model_given and not key_given:
            return
        provider = (
            update_data["speech_to_text_provider"]
            if provider_given
            else bot.speech_to_text_provider
        )
        model = update_data["speech_to_text_model"] if model_given else bot.speech_to_text_model
        secret_id = (
            update_data["speech_to_text_secret_id"] if key_given else bot.speech_to_text_secret_id
        )
        if (provider is None) != (model is None):
            raise BadRequestError(
                message=(
                    "Transcription needs a provider and a model together - one without "
                    "the other is a setting that cannot run"
                ),
                details={"fields": ["speech_to_text_provider", "speech_to_text_model"]},
            )
        if provider is None:
            if key_given and secret_id is not None:
                raise _key_without_pair()
            update_data["speech_to_text_secret_id"] = None
            return
        if model is not None and not stt_is_offered(provider, model):
            raise refused_field(
                "speech_to_text_model",
                f"'{model}' is not a transcription model this deployment offers for {provider}",
            )
        if not update_data.get("transcribe_voice_notes", bot.transcribe_voice_notes):
            raise _transcription_is_off()
        await self._check_key(secret_id, provider=provider)

    async def _check_key(self, secret_id: UUID | None, *, provider: str) -> None:
        """Refuse a bot pair with no key, or with one a bot may not be saved with.

        A bot's voice notes are paid for on behalf of whoever writes to it, so
        its key is held to the organization's rule - organization-visible, an
        API key for this provider (`SpeechToTextSettingsService.key_problem`).
        A self-hosted server is the organization's choice alone; a bot reaches
        it by inheriting.
        """
        if stt_via_connection(provider):
            raise refused_field(
                "speech_to_text_provider",
                SELF_HOSTED_IS_THE_ORGANIZATIONS.format(subject="A channel bot"),
            )
        if secret_id is None:
            raise refused_field(
                "speech_to_text_secret_id", f"Choose a key for {provider} to transcribe with"
            )
        problem = await SpeechToTextSettingsService(self.db).key_problem(
            secret_id, organization_id=self._org_id, provider=provider, ctx=None
        )
        if problem is not None:
            raise refused_field("speech_to_text_secret_id", problem)

    @staticmethod
    def _refuse_token_left_behind(bot: ChannelBot, api_base_url: str | None, token: object) -> None:
        """A self-hosted bot's token does not follow it to another server.

        The token was entered for one server and goes with every reply, stream and
        attachment fetch, so moving the bot to another host takes the token again
        in the same request. A new path on the same host keeps it.

        Raises:
            BadRequestError: On `token`, for a move to another host without one.
        """
        if (
            bot.platform in SELF_HOSTED
            and token is None
            and api_base_url is not None
            and bot.api_base_url is not None
            and endpoint_origin(api_base_url) != endpoint_origin(bot.api_base_url)
        ):
            raise refused_field(
                "token",
                "Enter the bot token again: moving the bot to another server sends it there",
            )

    @staticmethod
    def _check_server_url(platform: str, api_base_url: str | None) -> None:
        """Which platform may carry a server URL, and which may not lose one.

        The create path states this as a schema rule, where it can see the
        platform and the URL in one object. An update sees only the fields that
        were sent, so the platform comes from the row - and clearing the URL is
        the case the schema cannot express at all: a Mattermost bot whose server
        is set back to null stops being able to reply, open its stream, or fetch
        an attachment, which is the state every Mattermost bot was in before the
        field existed.
        """
        if platform == "matrix" and api_base_url is not None:
            try:
                canonical_matrix_server(api_base_url)
            except ValueError as exc:
                raise refused_field("api_base_url", str(exc)) from exc
        if platform in SELF_HOSTED and api_base_url is None:
            raise refused_field(
                "api_base_url",
                "A self-hosted bot cannot lose its server URL - "
                "so there is no default address to fall back to",
                platform=platform,
            )
        if platform == "imessage" and api_base_url is not None:
            endpoint = urlsplit(api_base_url)
            if endpoint.query or endpoint.fragment:
                raise refused_field(
                    "api_base_url", "An iMessage bridge endpoint cannot contain query or fragment"
                )
        if platform not in SELF_HOSTED and api_base_url is not None:
            raise refused_field(
                "api_base_url",
                f"A server URL is for a self-hosted platform - a {platform} bot "
                "has one address for everybody",
                platform=platform,
            )

    @staticmethod
    def _check_imessage_reaction(platform: str, reaction: str | None) -> None:
        if (
            platform == "imessage"
            and reaction is not None
            and reaction not in TAPBACK_REACTIONS | {"eyes"}
        ):
            raise refused_field(
                "ack_reaction", "Choose a supported iMessage tapback or turn it off"
            )

    @staticmethod
    def _feishu_secrets(data: ChannelBotCreate) -> str:
        """Seal the App Secret and, for webhooks only, the Verification Token."""
        secret = ChannelBotService._checked_token("feishu", data.token)
        verification = data.feishu_verification_token
        return FeishuSecrets(
            app_secret=SecretStr(secret),
            verification_token=SecretStr(verification.get_secret_value().strip())
            if verification
            else None,
        ).encode()

    @staticmethod
    def _feishu_update(bot: ChannelBot, update_data: dict[str, object]) -> None:
        """A mode switch invalidates the old subscription and never reuses stale webhook keys."""
        if update_data.get("webhook_url") is not None:
            raise refused_field("webhook_url", "Use the endpoint displayed in the bot settings")
        if update_data.get("api_base_url") is not None:
            raise refused_field("api_base_url", "A Feishu bot's address follows from its region")
        webhook = update_data.get("webhook_mode", bot.webhook_mode)
        if webhook is None:
            update_data.pop("webhook_mode")
            webhook = bot.webhook_mode
        switching = webhook != bot.webhook_mode
        verification = update_data.pop("feishu_verification_token", None)
        rotated = (
            verification.get_secret_value().strip() if isinstance(verification, SecretStr) else None
        )
        key = update_data.get("webhook_secret")
        if not webhook:
            if verification is not None or key is not None:
                raise refused_field(
                    "webhook_mode", "A Feishu WebSocket bot takes no webhook credentials"
                )
            if switching:
                update_data["webhook_secret"] = None
        else:
            if (switching or "webhook_secret" in update_data) and not key:
                raise refused_field("webhook_secret", "Feishu webhooks require an Encrypt Key")
            if (switching and rotated is None) or (rotated is not None and len(rotated) < 8):
                raise refused_field(
                    "feishu_verification_token",
                    "A Verification Token must contain at least eight characters",
                )
        app_secret = update_data.get("token")
        if not switching and rotated is None and app_secret is None:
            return
        credentials = unseal_feishu_secrets(bot).with_changes(
            app_secret=ChannelBotService._checked_token("feishu", app_secret)
            if isinstance(app_secret, str)
            else None,
            verification_token=rotated,
        )
        if not webhook:
            credentials = FeishuSecrets(credentials.app_secret, None)
        update_data["token"] = credentials.encode()

    @staticmethod
    def _checked_token(platform: str, token: str) -> str:
        """The token to seal: a Google Chat key reduced to what signing needs, others as given.

        A service account key file carries its project, client id and
        certificate URLs beside the private key; only the address and the key
        sign, so only those are sealed.
        """
        if platform != "google_chat":
            if len(token) > 500:
                raise refused_field("token", "A bot token is at most 500 characters")
            if platform == "zalo" and ZALO_TOKEN_PATTERN.fullmatch(token) is None:
                raise refused_field(
                    "token", "A Zalo bot token looks like 12345689:abc-xyz - copy it whole"
                )
            return token
        try:
            return GoogleChatCredentials.decode(token).encode()
        except ValueError as exc:
            raise refused_field("token", str(exc)) from exc

    @staticmethod
    def _check_sms(data: ChannelBotCreate) -> None:
        """An SMS bot is a Twilio number: webhook only, and a token that can sign and send."""
        if data.platform != "sms":
            return
        if not data.webhook_mode:
            raise refused_field(
                "webhook_mode", "SMS arrives only by webhook; there is no connection to open"
            )
        ChannelBotService._check_sms_token(data.platform, data.token)

    @staticmethod
    def _check_sms_token(platform: str, token: str) -> None:
        """A replacement token for an SMS bot must still be one that can sign and send."""
        if platform != "sms":
            return
        try:
            split_credentials(token)
        except ChannelNotConfigured as exc:
            raise refused_field("token", exc.message) from exc

    @staticmethod
    def _check_email(data: ChannelBotCreate) -> None:
        """An e-mail bot is an address and a relay: webhook only, signed with a secret it was given."""
        if data.platform != "email":
            return
        if not data.webhook_mode:
            raise refused_field(
                "webhook_mode", "E-mail arrives only through the relay's webhook; nothing to poll"
            )
        ChannelBotService._check_email_token(data.platform, data.token)
        if data.webhook_secret is None:
            raise refused_field(
                "webhook_secret", "Give the secret the mail relay will sign its requests with"
            )

    @staticmethod
    def _check_email_token(platform: str, token: str) -> None:
        """An e-mail bot's token is the address its replies come from."""
        if platform == "email" and not is_address(token):
            raise refused_field("token", "An e-mail bot's token is the address it sends from")

    @staticmethod
    def _check_command_token(platform: str, command_token: str | None) -> None:
        if platform != "mattermost" and command_token is not None:
            raise refused_field(
                "command_token", "Only a Mattermost bot has a slash command token to verify"
            )

    @staticmethod
    def _check_whatsapp_update(bot: ChannelBot, data: ChannelBotUpdate) -> None:
        """What a WhatsApp bot may not lose, and what only it may carry.

        A null, or webhooks switched off, would leave a bot that is saved and
        cannot send, cannot be believed or cannot be subscribed - refused with the
        field named rather than dropped as `writable` drops a null on a NOT NULL
        column, because these columns are nullable and a null would be kept.
        """
        if bot.platform != "whatsapp":
            for field in (
                "whatsapp_phone_number_id",
                "whatsapp_account_id",
                "whatsapp_verify_token",
            ):
                if field in data.model_fields_set:
                    raise refused_field(
                        field, "Only a WhatsApp bot has a phone number, account or verify token"
                    )
            if "whatsapp_late_template" in data.model_fields_set:
                raise refused_field(
                    "whatsapp_late_template", "Only a WhatsApp bot has a late-answer template"
                )
            return
        for field in (
            "whatsapp_phone_number_id",
            "whatsapp_account_id",
            "whatsapp_verify_token",
            "webhook_secret",
        ):
            if cleared(data, field):
                raise refused_field(
                    field, "A WhatsApp bot needs it - send a new value to replace it"
                )
        if data.webhook_mode is False:
            raise refused_field("webhook_mode", "A WhatsApp bot is reached by webhook only")

    @staticmethod
    def _check_slack_fields(
        platform: str, signing_secret: str | None, app_token: str | None
    ) -> None:
        if platform != "slack" and (signing_secret is not None or app_token is not None):
            raise BadRequestError(
                message="Signing secret and app token are Slack-app credentials - "
                f"a {platform} bot has nothing to verify with them",
                details={"platform": platform},
            )

    @staticmethod
    def _check_discord_policy(platform: str, policy: AccessPolicy) -> None:
        if platform != "discord" and policy.discord_guild_ids:
            raise refused_field(
                "access_policy.discord_guild_ids", "Only Discord bots use Discord server approvals"
            )

    @staticmethod
    def _check_public_line(platform: str, policy: AccessPolicy) -> None:
        """What only a WhatsApp bot may carry, and what the open line may not combine with.

        The keys that open a line to people with no account are WhatsApp's: they
        are refused elsewhere rather than stored as a setting that does nothing,
        since a stored `true` reads as a promise. A line that answers strangers
        also admits no room restriction - `group_only` would name rooms a customer's
        private chat is not in.
        """
        for key in ("answer_unlinked_direct", "accept_customer_files"):
            if platform not in PLATFORMS_THAT_ANSWER_STRANGERS and getattr(policy, key):
                raise refused_field(
                    f"access_policy.{key}", "Only a WhatsApp bot can answer people with no account"
                )
        if policy.answer_unlinked_direct and policy.mode == "group_only":
            raise refused_field(
                "access_policy.mode",
                "A line that answers people with no account is not limited to groups",
            )

    async def _audit_public_line(
        self, bot: ChannelBot, *, answers: bool, actor_user_id: UUID | None
    ) -> None:
        """Record that the bot started or stopped answering people with no account.

        The state alone, and none of the rest of the policy: a whitelist is a list
        of numbers.
        """
        await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            organization_id=bot.organization_id,
            action="channel.bot.public_line_changed",
            target_type="channel_bot",
            target_id=str(bot.id),
            details={"answers_unlinked": answers},
        )

    async def get(self, bot_id: UUID, *, for_update: bool = False) -> ChannelBot:
        """Get one of this organization's bots; raises NotFoundError if not found.

        A bot belonging to another organization is reported as missing rather
        than forbidden, so the endpoint cannot be used to probe for bot ids.
        """
        bot = await channel_bot_repo.get_for_org(
            self.db, bot_id, organization_id=self._org_id, for_update=for_update
        )
        if not bot:
            raise NotFoundError(
                message="Channel bot not found",
                details={"bot_id": str(bot_id)},
            )
        return bot

    async def public_line(self, bot_id: UUID) -> PublicLineRead:
        """What this bot would answer people with no account with, and what bounds it."""
        return await reach_of(self.db, await self.get(bot_id))

    async def _diagnostic_spec(self, binding: AgentExposure) -> AgentSpec | None:
        """Inspect this organization's binding without borrowing the manager's run rights."""
        agent = await agent_repo.get(self.db, binding.agent_id, organization_id=self._org_id)
        if (
            agent is None
            or agent.status == AgentStatus.ARCHIVED.value
            or agent.current_version_id is None
        ):
            return None
        assistant = await organization_assistant_repo.for_agent(self.db, agent.id)
        if assistant is not None and not assistant.enabled:
            return None
        version_id = agent.current_version_id
        if binding.environment_id is not None:
            environment = await agent_environment_repo.get(
                self.db, binding.environment_id, organization_id=self._org_id
            )
            if environment is None or environment.agent_id != agent.id:
                return None
            version_id = environment.version_id
        version = await agent_repo.get_version(self.db, version_id, organization_id=self._org_id)
        if version is None or version.agent_id != agent.id:
            return None
        return AgentSpec.model_validate(version.spec)

    @staticmethod
    def _matches_identity(bot: ChannelBot, identity: ChannelIdentity) -> bool:
        if identity.platform != bot.platform:
            return False
        if bot.platform != "feishu":
            return True
        # Rebuild the inbound key from this app's scope, not the stored account's prefix.
        return (
            identity.is_active
            and identity.server_url == ""
            and identity.platform_user_id
            == feishu_user_key(
                organization_id=bot.organization_id,
                region=bot.feishu_region or "",
                app_id=bot.feishu_app_id or "",
                tenant_key=bot.feishu_tenant_key or "",
                open_id=identity.platform_user_id.rpartition(":")[2],
            )
        )

    async def diagnostics(self, bot_id: UUID, ctx: AuthContext) -> ChannelDiagnosticsRead:
        """Inspect configuration without invoking a model or refreshing credentials."""
        bot = await self.get(bot_id)
        checks = [
            ChannelDiagnosticCheck(code="active", status="ok" if bot.is_active else "blocked")
        ]
        state = None if bot.webhook_mode else await connection_state.read(bot.id)
        missing = (
            (bot.platform == "slack" and not bot.webhook_mode and not bot.slack_app_token_encrypted)
            or (
                bot.platform == "slack"
                and bot.webhook_mode
                and not bot.slack_signing_secret_encrypted
            )
            or (
                bot.platform in {"mattermost", "telegram", "feishu"}
                and bot.webhook_mode
                and not bot.webhook_secret_encrypted
            )
        )
        checks.append(
            ChannelDiagnosticCheck(
                code="transport",
                status="blocked"
                if missing or (state is not None and state.state == "down")
                else "unknown"
                if bot.webhook_mode or state is None
                else "ok",
                detail=None if state is None else state.reason,
            )
        )
        binding = await agent_exposure_repo.bound_to_bot(self.db, channel_bot_id=bot.id)
        checks.append(
            ChannelDiagnosticCheck(
                code="binding",
                status="ok" if binding is not None and binding.is_active else "blocked",
            )
        )
        identities = (
            (await channel_identity_repo.list_for_user(self.db, user_id=ctx.user_id))
            if ctx.user_id is not None
            else []
        )
        linked = any(self._matches_identity(bot, identity) for identity in identities)
        checks.append(ChannelDiagnosticCheck(code="identity", status="ok" if linked else "warning"))
        if binding is not None and binding.is_active:
            spec = await self._diagnostic_spec(binding)
            if spec is None:
                checks.append(ChannelDiagnosticCheck(code="published", status="blocked"))
            else:
                checks.append(ChannelDiagnosticCheck(code="published", status="ok"))
                for reference in spec.mcp_servers:
                    if reference.account != "personal":
                        continue
                    accounts = (
                        (
                            await mcp_connection_repo.list_user_scoped_by_catalog_key(
                                self.db, user_id=ctx.user_id, catalog_key=reference.catalog_key
                            )
                        )
                        if ctx.user_id is not None
                        else []
                    )
                    checks.append(
                        ChannelDiagnosticCheck(
                            code="personal_service",
                            status="ok" if linked and accounts else "warning",
                            detail=reference.catalog_key,
                        )
                    )
                checks.extend(await self._native_personal_checks(spec, ctx, linked=linked))
        return ChannelDiagnosticsRead(checks=checks)

    async def _native_personal_checks(
        self, spec: AgentSpec, ctx: AuthContext, *, linked: bool
    ) -> list[ChannelDiagnosticCheck]:
        """Use the same tenant/account selection as tools, without spending credentials."""
        from app.services.integrations import PRODUCTS, AccountSelection, IntegrationService
        from app.services.integrations.service import can_read_feed

        checks: list[ChannelDiagnosticCheck] = []
        for capability in spec.capabilities:
            product = PRODUCTS.get(capability.id)
            if product is None or not capability.enabled:
                continue
            selection = AccountSelection.model_validate(capability.config)
            if selection.account != "personal":
                continue
            connected = False
            if linked and ctx.user_id is not None:
                try:
                    accounts = await IntegrationService(self.db).available_accounts(
                        product, selection, organization_id=self._org_id, person_id=ctx.user_id
                    )
                except AuthorizationError, BadRequestError, NotFoundError:
                    accounts = []
                connected = any(
                    account.account_authorized
                    and not account.authorization_expired
                    and can_read_feed(account, product.id)
                    for account in accounts
                )
            checks.append(
                ChannelDiagnosticCheck(
                    code="personal_service",
                    status="ok" if connected else "warning",
                    detail=product.name,
                )
            )
        return checks

    async def read(self, bot_id: UUID) -> ChannelBotRead:
        """One bot as its form reads it, with what "inherit" would transcribe on.

        The inherited engine is resolved here and not on the listing: it reads
        the version of the agent the bot serves, and a page of bots is a page of
        those reads (#1797).
        """
        bot = await self.get(bot_id)
        settings = await SpeechToTextSettingsService(self.db).for_bot(bot, inherited=True)
        resolved = settings.resolved
        inherited = (
            None
            if resolved is None or resolved.pair_source == "bot"
            else InheritedSpeechToTextRead(
                provider=resolved.provider,
                model=resolved.model,
                has_key=await TranscriptionService(self.db).has_key(
                    bot.organization_id,
                    provider=resolved.provider,
                    secret_id=resolved.secret_id,
                    shared_key=resolved.shared_key,
                    service_id=resolved.service_id,
                ),
                language=resolved.language,
                pair_source=resolved.pair_source,
                language_source=resolved.language_source,
                agent_name=settings.agent_name,
            )
        )
        return ChannelBotRead.model_validate(bot).model_copy(
            update={"inherited_speech_to_text": inherited}
        )

    async def _whatsapp_bot(self, bot_id: UUID) -> ChannelBot:
        bot = await self.get(bot_id)
        if bot.platform != "whatsapp":
            raise refused_field("bot_id", "Only a WhatsApp bot has customers", bot_id=str(bot_id))
        return bot

    async def _customers(
        self, rows: list[whatsapp_customer_repo.CustomerRow], total: int
    ) -> WhatsAppCustomerList:
        """Rows as the manager's view reads them; a linked member's number is never shown."""
        user_ids = [r.identity.user_id for r in rows if r.identity and r.identity.user_id]
        active = await member_repo.get_active_ids(
            self.db, organization_id=self._org_id, user_ids=user_ids
        )
        items = []
        for row in rows:
            identity = row.identity
            linked = identity is not None and identity.user_id in active
            items.append(
                WhatsAppCustomerRead(
                    id=row.customer.id,
                    bsuid=row.customer.bsuid,
                    phone=None if linked else row.customer.phone,
                    profile_name=identity.platform_display_name if identity else None,
                    username=identity.platform_username if identity else None,
                    last_message_at=row.customer.last_inbound_at,
                    linked=linked,
                )
            )
        return WhatsAppCustomerList(items=items, total=total)

    async def whatsapp_customers(
        self, bot_id: UUID, *, skip: int, limit: int
    ) -> WhatsAppCustomerList:
        """A WhatsApp bot's customers, newest message first, with their full numbers.

        Only a caller holding `channels:manage` reaches this; the route gates it.

        Raises:
            NotFoundError: If the bot is not this organization's.
            BadRequestError: If it is not a WhatsApp bot.
        """
        bot = await self._whatsapp_bot(bot_id)
        rows, total = await whatsapp_customer_repo.list_for_bot(
            self.db, organization_id=self._org_id, bot_id=bot.id, skip=skip, limit=limit
        )
        return await self._customers(rows, total)

    async def find_whatsapp_customers(self, bot_id: UUID, phone: str) -> WhatsAppCustomerList:
        """The bot's customers with this number, however it was typed.

        Raises:
            NotFoundError: If the bot is not this organization's.
            BadRequestError: If it is not a WhatsApp bot.
        """
        bot = await self._whatsapp_bot(bot_id)
        digits = "".join(ch for ch in phone if ch.isdigit())
        if not 1 <= len(digits) <= 15:
            return WhatsAppCustomerList(items=[], total=0)
        rows = await whatsapp_customer_repo.find_by_phone(
            self.db, organization_id=self._org_id, bot_id=bot.id, phone=digits
        )
        return await self._customers(rows, len(rows))

    async def forget_whatsapp_customer(
        self, bot_id: UUID, customer_id: UUID, *, actor_user_id: UUID | None
    ) -> CustomerErasure:
        """Erase one customer of a WhatsApp bot from every store of the organization.

        The customer is found by id inside this bot, so an id from another bot or
        another organization is not found.

        Raises:
            NotFoundError: If the bot or the customer in it is not this organization's.
            BadRequestError: If it is not a WhatsApp bot.
            ConflictError: If the customer is linked to a member account.
        """
        bot = await self._whatsapp_bot(bot_id)
        customer = await whatsapp_customer_repo.get_in_bot(
            self.db, organization_id=self._org_id, bot_id=bot.id, customer_id=customer_id
        )
        if customer is None:
            raise NotFoundError(
                message="Customer not found", details={"customer_id": str(customer_id)}
            )
        return await self.forget_whatsapp_bsuid(
            bot_id,
            bsuid=customer.bsuid,
            named_by="bsuid",
            actor_user_id=actor_user_id,
            via="console",
        )

    async def forget_whatsapp_bsuid(
        self, bot_id: UUID, *, bsuid: str, named_by: NamedBy, actor_user_id: UUID | None, via: Via
    ) -> CustomerErasure:
        """Erase the customer with this business-scoped id from the organization's WhatsApp bots.

        Raises:
            NotFoundError: If the bot is not this organization's.
            BadRequestError: If it is not a WhatsApp bot.
            ConflictError: If the customer is linked to a member account.
        """
        bot = await self._whatsapp_bot(bot_id)
        return await WhatsAppErasureService(self.db).forget(
            bot, bsuid=bsuid, named_by=named_by, actor_user_id=actor_user_id, via=via
        )

    async def teams_app_package(self, bot_id: UUID) -> bytes:
        """The Teams app package for one bot, to upload to the tenant's app catalog.

        Raises:
            BadRequestError: If the bot is not a Teams bot.
        """
        bot = await self.get(bot_id)
        if bot.platform != "teams" or not bot.teams_app_id:
            raise BadRequestError(
                message="Only a Teams bot has an app package", details={"bot_id": str(bot_id)}
            )
        return teams_app_package(bot)

    async def record_teams_conversation(self, bot: ChannelBot, ref: ConversationRef) -> None:
        """Remember where a Teams conversation lives, for answers and posts after this one."""
        await teams_conversation_repo.record(
            self.db,
            organization_id=bot.organization_id,
            bot_id=bot.id,
            key=ref.key,
            conversation_id=ref.conversation_id,
            service_url=ref.service_url,
            tenant_id=ref.tenant_id,
            conversation_type=ref.conversation_type,
            name=ref.name,
        )

    async def teams_conversations(
        self, *, user_id: UUID | None, agent_id: UUID | None
    ) -> list[TeamsConversation]:
        """Where a routine this person sets up may post (#3854).

        The team channels this organization's Teams bots are in, and the group
        chats Teams says the person is in. With `agent_id`, only the
        conversations of that agent's own bot. A personal chat is somebody's own,
        so it is never offered.
        """
        # Imported here: the membership check imports this module.
        from app.services.channels.teams_post import postable_for

        return await postable_for(
            self.db, organization_id=self._org_id, user_id=user_id, agent_id=agent_id
        )

    async def slack_manifest(self, bot_id: UUID) -> dict[str, Any]:
        """The Slack app manifest for one of this organization's Slack bots (#2067).

        Raises:
            NotFoundError: If the bot is not this organization's.
            BadRequestError: If it is not a Slack bot.
        """
        bot = await self.get(bot_id)
        if bot.platform != "slack":
            raise BadRequestError(
                message="Only a Slack bot has a Slack app manifest",
                details={"bot_id": str(bot_id), "platform": bot.platform},
            )
        return slack_manifest(bot)

    async def _chosen_template(
        self, bot: ChannelBot, choice: WhatsAppLateTemplateChoice, changes: ChannelBotUpdate
    ) -> dict[str, str]:
        """The stored form of the template a WhatsApp bot was told to use, as Meta lists it now.

        Listed with the access token and account the same save sets, if it sets
        them. The stored body is Meta's, never the caller's, because the send path
        sizes its parameter against it.
        """
        for template in await self._list_templates(bot, changes):
            if (template.name, template.language) == (choice.name, choice.language):
                return to_stored(template)
        raise refused_field(
            "whatsapp_late_template",
            "Meta lists no approved utility template with that name and language, "
            "one variable in its body and at most one quick-reply button",
        )

    async def whatsapp_messaging_health(self, bot_id: UUID) -> WhatsAppMessagingHealth:
        """Read Meta's current ability to send from an organization-owned bot."""
        bot = await self._whatsapp_bot(bot_id)
        creds = WhatsAppCredentials.decode(unseal_bot_token(bot))
        graph = WhatsAppGraph()
        try:
            return await graph.messaging_health(creds)
        except WhatsAppTokenRefused as exc:
            raise ExternalServiceError(
                message="Meta refused the health check. Check the token and its management permission",
                details=exc.details,
            ) from None
        except WhatsAppGraphError as exc:
            raise ExternalServiceError(
                message="Could not read messaging health from Meta", details=exc.details
            ) from None
        finally:
            await graph.aclose()

    async def whatsapp_templates(self, bot_id: UUID) -> list[LateTemplate]:
        """The templates on this WhatsApp bot's account that can carry a late answer (#2076).

        Raises:
            NotFoundError: If the bot is not this organization's.
            BadRequestError: If it is not a WhatsApp bot with an account id.
            ExternalServiceError: If Meta refuses the token or the listing. Only
                Graph's numeric code is carried, never what it said.
        """
        return await self._list_templates(await self.get(bot_id), None)

    async def _list_templates(
        self, bot: ChannelBot, changes: ChannelBotUpdate | None
    ) -> list[LateTemplate]:
        account_id = (changes.whatsapp_account_id if changes else None) or bot.whatsapp_account_id
        if bot.platform != "whatsapp" or not account_id:
            raise refused_field("bot_id", "Only a WhatsApp bot has message templates")
        creds = WhatsAppCredentials.decode(unseal_bot_token(bot))
        if changes:
            creds = replace(
                creds,
                access_token=changes.token or creds.access_token,
                phone_number_id=changes.whatsapp_phone_number_id or creds.phone_number_id,
            )
        graph = WhatsAppGraph()
        try:
            listing = await graph.message_templates(creds, account_id=account_id)
        except WhatsAppTokenRefused as exc:
            raise ExternalServiceError(message=TOKEN_REFUSED, details=exc.details) from None
        except WhatsAppGraphError as exc:
            raise ExternalServiceError(
                message="Meta did not list this bot's message templates", details=exc.details
            ) from None
        finally:
            await graph.aclose()
        return usable_templates(listing)

    async def find_active(self, bot_id: UUID) -> ChannelBot | None:
        """Return an active bot by ID, or None (inbound webhook / poller path)."""
        bot = await channel_bot_repo.get_for_inbound(self.db, bot_id)
        if not bot or not bot.is_active:
            return None
        return bot

    async def list_all(self, *, skip: int = 0, limit: int = 50) -> tuple[list[ChannelBotRead], int]:
        """This organization's bots, with the binding on each (paused or not), and the total.

        The agents come back with the rows rather than being fetched per bot by
        the client: "registered and silent" is the state somebody opens this
        page to explain, and a listing that named only the bot could not tell it
        from "working". One grouped query for the page, not one per row.
        """
        bots = await channel_bot_repo.list_for_org(
            self.db, organization_id=self._org_id, skip=skip, limit=limit
        )
        bound = await agent_exposure_repo.bindings_for_bots(
            self.db, channel_bot_ids=[bot.id for bot in bots]
        )
        total = await channel_bot_repo.count(self.db, organization_id=self._org_id)
        # One read per row, from the Redis every worker shares - the supervisor
        # holding the socket is usually in another process, so this cannot be
        # asked of the adapter here. A webhook bot is not asked at all: it holds
        # no connection, and a `down` beside one would be a fault reported about
        # a design (#1351) - except where `down` means a refused send.
        connections = {
            bot.id: await connection_state.read(bot.id)
            for bot in bots
            if not bot.webhook_mode or bot.platform in SEND_HEALTH_PLATFORMS
        }
        return [
            ChannelBotRead.model_validate(bot).model_copy(
                update={
                    "connection": connections.get(bot.id),
                    "agents": [
                        BotAgent(
                            exposure_id=exposure.id,
                            is_active=exposure.is_active,
                            id=agent.id,
                            name=agent.name,
                            slug=agent.slug,
                            has_avatar=agent.has_avatar,
                            avatar_color=agent.avatar_color,
                        )
                        for exposure, agent in bound.get(bot.id, [])
                    ],
                }
            )
            for bot in bots
        ], total

    async def list_by_platform(self, platform: str | None = None) -> list[ChannelBot]:
        """Return this organization's bots, optionally filtered by platform."""
        if platform:
            return await channel_bot_repo.get_by_platform(
                self.db, platform, organization_id=self._org_id
            )
        return await channel_bot_repo.list_for_org(self.db, organization_id=self._org_id)

    async def update(self, bot_id: UUID, data: ChannelBotUpdate, ctx: AuthContext) -> ChannelBot:
        actor_user_id = ctx.subject_id
        """Update a channel bot. Only the fields the caller sent are applied;
        an explicit null clears a Slack credential, an omission leaves it.

        Raises:
            AuthorizationError: A new token for a bot holding Discord role
                mappings the caller could not delete. A token of another
                application is in none of the mapped servers, and the next sync
                reads that as everybody having left them, so replacing the token
                takes what deleting the mappings takes.
        """
        if data.token is not None:
            candidate = await self.get(bot_id)
            if candidate.platform == "sms":
                from app.db.locks import LockScope, hold_subject
                from app.repositories import telephony as phone_repo

                # Match admission/deletion ordering: the org fence precedes the bot row.
                await hold_subject(self.db, LockScope.PHONE_CALLS_PER_ORG, self._org_id)
                if await phone_repo.bot_has_unfinished_calls(
                    self.db, organization_id=self._org_id, bot_id=bot_id
                ):
                    raise ConflictError(
                        message="End all telephone calls before replacing this SMS bot's credentials"
                    )
        # Locked from the read: every credential below is sealed at the row's
        # recorded key version, and a rotation committing between an unlocked
        # read and this write would tag the new envelopes with a version they
        # were not sealed under.
        #
        # A template is checked with Meta first, on an unlocked read: a call that
        # can take a minute must not hold the bot's row, which every new customer,
        # chat and prompt of the bot takes a key-share lock on.
        chosen: dict[str, str] | None = None
        if data.whatsapp_late_template is not None:
            unlocked = await self.get(bot_id)
            self._check_whatsapp_update(unlocked, data)
            chosen = await self._chosen_template(unlocked, data.whatsapp_late_template, data)
        bot = await self.get(bot_id, for_update=True)
        answered_before = bot_answers_unlinked_direct(bot)
        answers_now = answered_before
        if data.access_policy is not None:
            self._check_discord_policy(bot.platform, data.access_policy)
            self._check_public_line(bot.platform, data.access_policy)
            answers_now = answers_unlinked_on(bot.platform, data.access_policy.model_dump())
        # Turning the bot back on is the same way in as `activate`, and an update can
        # send `is_active` as well.
        comes_back = data.is_active is True and not bot.is_active
        if answers_now and (not answered_before or comes_back):
            await refuse_without_ceiling(
                self.db,
                organization_id=self._org_id,
                spec=await bot_served_spec(self.db, bot.id),
                channel_bot_id=bot.id,
            )
        # Before `writable`, which would drop it as a NOT NULL column's sentinel:
        # a null here is somebody asking for a third state that no longer
        # exists - it used to be the pair that went null for "off" - and they are
        # owed the sentence rather than a silent no-op.
        if cleared(data, "transcribe_voice_notes"):
            raise refused_field(
                "transcribe_voice_notes",
                "Say true or false - a null pair is what inherits now",
            )
        self._check_whatsapp_update(bot, data)
        update_data = writable(data, over=ChannelBot)
        if "ack_reaction" in update_data:
            self._check_imessage_reaction(bot.platform, update_data["ack_reaction"])
        if bot.platform == "imessage" and update_data.get("webhook_mode") is False:
            raise refused_field("webhook_mode", "iMessage arrives only through its bridge webhook")
        if bot.platform == "google_chat":
            if update_data.get("webhook_mode") is False:
                raise refused_field("webhook_mode", "Google Chat requires its HTTPS endpoint")
            if update_data.get("webhook_secret") is not None:
                raise refused_field(
                    "webhook_secret", "Google Chat events use Google's signed token"
                )
            if update_data.get("webhook_url") is not None:
                raise refused_field("webhook_url", "Use the endpoint displayed in the bot settings")
        if bot.platform == "feishu":
            self._feishu_update(bot, update_data)
        elif "feishu_verification_token" in update_data:
            raise refused_field(
                "feishu_verification_token", "A Verification Token is for a Feishu bot"
            )
        if bot.platform == "imessage" and "webhook_secret" in update_data:
            raise refused_field(
                "webhook_secret", "The iMessage callback credential is generated by AgenticOS"
            )
        if bot.platform == "zalo" and (
            update_data.get("webhook_mode") is False
            or update_data.get("webhook_url") is not None
            or "webhook_secret" in update_data
        ):
            raise refused_field(
                "webhook_mode", "A Zalo bot's webhook address and secret are set by AgenticOS"
            )
        connection_fields = (
            "api_base_url",
            "teams_app_id",
            "teams_tenant_id",
            "whatsapp_account_id",
            "whatsapp_phone_number_id",
        )
        if (
            update_data.get("token") is not None
            or (bot.platform == "whatsapp" and data.webhook_secret is not None)
            or (
                bot.platform == "feishu"
                and (data.webhook_secret is not None or data.feishu_verification_token is not None)
            )
            or any(
                field in update_data and update_data[field] != getattr(bot, field)
                for field in connection_fields
            )
        ):
            update_data["authorization_generation"] = uuid4()
            if bot.platform in {"imessage", "zalo"}:
                # The old Mac, or the bot the old token belonged to, knows the callback
                # credential. Replacing the connection must revoke that caller too,
                # before the new hook is registered.
                update_data["webhook_secret_encrypted"] = self._seal_at(
                    secrets.token_urlsafe(32), key_version=bot.secret_key_version
                )

        if bot.platform in STREAM_ONLY and (
            update_data.get("webhook_mode") or update_data.get("webhook_secret") is not None
        ):
            raise refused_field(
                "webhook_mode",
                f"A {bot.platform} bot connects over its own Gateway connection and takes no webhook",
            )
        if "api_base_url" in update_data:
            self._check_server_url(bot.platform, update_data["api_base_url"])
            self._refuse_token_left_behind(bot, update_data["api_base_url"], data.token)
        await self._check_transcription(bot, update_data)
        if "whatsapp_late_template" in update_data:
            update_data["whatsapp_late_template"] = chosen
        if "slack_signing_secret" in update_data or "slack_app_token" in update_data:
            self._check_slack_fields(
                bot.platform,
                update_data.get("slack_signing_secret"),
                update_data.get("slack_app_token"),
            )
        if "slack_signing_secret" in update_data:
            update_data["slack_signing_secret_encrypted"] = self._seal_at(
                update_data.pop("slack_signing_secret"), key_version=bot.secret_key_version
            )
        if "command_token" in update_data:
            self._check_command_token(bot.platform, update_data["command_token"])
            update_data["command_token_encrypted"] = self._seal_at(
                update_data.pop("command_token"), key_version=bot.secret_key_version
            )
        if "whatsapp_verify_token" in update_data:
            update_data["whatsapp_verify_token_encrypted"] = self._seal_at(
                update_data.pop("whatsapp_verify_token"), key_version=bot.secret_key_version
            )
        if "slack_app_token" in update_data:
            update_data["slack_app_token_encrypted"] = self._seal_at(
                update_data.pop("slack_app_token"), key_version=bot.secret_key_version
            )
        if update_data.get("token") is not None:
            # Feishu has already checked the App Secret before combining it with the Verification Token.
            if bot.platform != "feishu":
                update_data["token"] = self._checked_token(bot.platform, update_data["token"])
            self._check_sms_token(bot.platform, update_data["token"])
            self._check_email_token(bot.platform, update_data["token"])

            await self._refuse_unless_mappings_removable(bot, ctx)
            # Sealed at the row's existing version, beside its other envelopes, and
            # the version column is left alone. Re-sealing the token afresh (at the
            # default v1) and resetting `secret_key_version` to match left the
            # column disagreeing with any sibling envelope sealed at a rotated
            # version - latent until a master-key rotation runs, then unreadable
            # (#552). One version per row, and an update never resets it.
            update_data["token_encrypted"] = self._seal_at(
                update_data.pop("token"), key_version=bot.secret_key_version
            )
        else:
            # A null token is "leave it", not "blank it". `token_encrypted` is NOT
            # NULL, and `writable` cannot drop the null for us because the schema
            # field (`token`) and the column (`token_encrypted`) have different
            # names - so a `{"token": null}` would otherwise seal to None and fail
            # the insert. Dropping it keeps a PATCH that sends null as "unchanged".
            update_data.pop("token", None)
        if "webhook_secret" in update_data:
            update_data["webhook_secret_encrypted"] = self._seal_at(
                update_data.pop("webhook_secret"), key_version=bot.secret_key_version
            )
        # A bot that enters webhook mode here used to get no secret: one was
        # minted at create time and only when `webhook_mode` was already true,
        # which is not the schema's default. So every bot switched over
        # afterwards had a null secret, and the receiver treated that as "skip
        # verification" - an open endpoint reached by anyone who guessed a bot
        # id (#4). Minted at the row's existing key version, beside its other
        # envelopes, and only where we are the side that hands the secret over.
        if (
            update_data.get("webhook_mode")
            and bot.webhook_secret_encrypted is None
            and "webhook_secret_encrypted" not in update_data
            and bot.platform in SECRET_MINTED_BY_US
        ):
            update_data["webhook_secret_encrypted"] = self._seal_at(
                secrets.token_urlsafe(32), key_version=bot.secret_key_version
            )
        # Both policies are stored as JSON, so a submitted model has to become a
        # dict either way - and a `None` means "leave it alone", not "clear it":
        # clearing `access_policy` would silently return a bot to the default
        # rather than to nothing.
        for field in ("access_policy",):
            value = update_data.get(field)
            if value is not None and hasattr(value, "model_dump"):
                update_data[field] = value.model_dump()
        updated = await channel_bot_repo.update(self.db, db_bot=bot, update_data=update_data)
        if answers_now != answered_before:
            await self._audit_public_line(updated, answers=answers_now, actor_user_id=actor_user_id)
        if answered_before and not answers_now:
            # Imported here: that module reaches the agent registry, which reaches this one.
            from app.services.channel_binding_requests import void_for_closed_line

            await void_for_closed_line(self.db, organization_id=self._org_id, channel_bot_id=bot.id)
        self._reopen_stream(updated)
        return updated

    async def delete(self, bot_id: UUID, ctx: AuthContext) -> None:
        """Delete a channel bot, and close the connection it was reached over.

        Raises:
            AuthorizationError: The bot holds Discord role mappings the caller
                could not delete one by one (#2569): they cascade with it, and
                the next sync takes back everything they gave, so deleting the
                bot takes `members:manage` and, for a mapping that admits with
                a role, the ceiling `DiscordRoleMappingService.delete` applies.
        """
        # Locked before its mappings are read: they cascade with the bot, and
        # one committed between this check and the delete would go unchecked.
        bot = await self.get(bot_id)
        if bot.platform == "sms":
            from app.db.locks import LockScope, hold_subject
            from app.repositories import telephony as phone_repo

            await hold_subject(self.db, LockScope.PHONE_CALLS_PER_ORG, self._org_id)
            if await phone_repo.bot_has_unfinished_calls(
                self.db, organization_id=self._org_id, bot_id=bot_id
            ):
                raise ConflictError(message="End all telephone calls before deleting this SMS bot")
        bot = await self.get(bot_id, for_update=True)
        await self._refuse_unless_mappings_removable(bot, ctx)
        platform = bot.platform
        await channel_bot_repo.delete(self.db, bot_id, organization_id=self._org_id)
        # After the commit, and read out first: the row is gone by then, so the
        # platform has to be a string this coroutine already holds.
        spawn_after_commit(
            self.db,
            close_inbound_stream(bot_id=str(bot_id), platform=platform),
            name=f"close_channel_stream:{bot_id}",
        )

    async def _refuse_unless_mappings_removable(self, bot: ChannelBot, ctx: AuthContext) -> None:
        """Refuse a change that undoes the bot's Discord role mappings to one who could not delete them.

        `members:manage` for any mapping, and for one that admits with a role
        `roles:manage` and a role the caller's own strictly outranks - what
        `DiscordRoleMappingService.delete` asks of each mapping (#2569).
        """
        if bot.platform != "discord":
            return
        for mapping in await discord_role_mapping_repo.list_for_bot(self.db, channel_bot_id=bot.id):
            if not PrincipalService.holds(ctx, Perm.MEMBERS_MANAGE) or (
                mapping.role is not None
                and (
                    not PrincipalService.holds(ctx, Perm.ROLES_MANAGE)
                    or not may_assign(
                        ctx_role_perms(ctx), choice_of(mapping.role, mapping.custom_role)
                    )
                )
            ):
                raise AuthorizationError(
                    message=(
                        "This bot's Discord role mappings place people you could not remove "
                        "yourself; someone who may remove those mappings has to delete them first"
                    ),
                    details={"bot_id": bot.id, "role": mapping.role},
                )

    async def activate(self, bot_id: UUID) -> ChannelBot:
        """Set is_active = True, and open the stream it is reached over.

        A line that answers people with no account needs its spending ceiling again
        on the way back: the agent's budget or the organization's cap may have gone
        while it was off.
        """
        bot = await self.get(bot_id)
        if bot_answers_unlinked_direct(bot):
            await refuse_without_ceiling(
                self.db,
                organization_id=self._org_id,
                spec=await bot_served_spec(self.db, bot.id),
                channel_bot_id=bot.id,
            )
        activated = await channel_bot_repo.update(
            self.db, db_bot=bot, update_data={"is_active": True}
        )
        self._reopen_stream(activated)
        return activated

    async def deactivate(self, bot_id: UUID) -> ChannelBot:
        """Set is_active = False, and close the stream, so it stops now.

        The mirror of `activate`, and the worse of the two to get wrong: a bot
        switched off went on answering until somebody restarted the API, so
        "stop it" needed a deploy.
        """
        bot = await self.get(bot_id)
        if bot.platform == "sms":
            from app.db.locks import LockScope, hold_subject
            from app.repositories import telephony as phone_repo

            await hold_subject(self.db, LockScope.PHONE_CALLS_PER_ORG, self._org_id)
            if await phone_repo.bot_has_unfinished_calls(
                self.db, organization_id=self._org_id, bot_id=bot_id
            ):
                raise ConflictError(
                    message="End all telephone calls before deactivating this SMS bot"
                )
        bot = await self.get(bot_id, for_update=True)
        deactivated = await channel_bot_repo.update(
            self.db, db_bot=bot, update_data={"is_active": False}
        )
        self._reopen_stream(deactivated)
        return deactivated

    def get_decrypted_token(self, bot: ChannelBot) -> str:
        """Return the bot's token in the clear, for an immediate platform call."""
        return unseal_bot_token(bot)

    async def get_active_polling_bots(self, platform: str) -> list[ChannelBot]:
        """Return active polling (non-webhook) bots for the given platform.

        Deployment-wide, not org-scoped - the poller serves every tenant. Each
        bot returned carries its own `organization_id`.
        """
        return await channel_bot_repo.get_active_polling_bots(self.db, platform)

    async def list_sessions(
        self, bot_id: UUID, *, skip: int = 0, limit: int = 50
    ) -> tuple[list, int]:
        """List this organization's bot's sessions; another organization's bot reads as missing."""
        bot = await self.get(bot_id)
        items = await channel_session_repo.list_by_bot(self.db, bot.id, skip=skip, limit=limit)
        total = await channel_session_repo.count_by_bot(self.db, bot.id)
        return items, total

    async def register_webhook(self, bot_id: UUID) -> dict[str, Any]:
        """Register a webhook URL with the bot's platform.

        Looks up the bot, picks the adapter for its platform, builds the platform-specific
        webhook URL from settings, and asks the adapter to register it.
        """
        bot = await self.get(bot_id)
        if bot.platform not in INBOUND_PATHS:
            raise BadRequestError(
                message=f"A {bot.platform} bot has no webhook to register",
                details={"platform": bot.platform},
            )
        await prepare_adapter(bot.platform)
        adapter = get_adapter(bot.platform)
        token = self.get_decrypted_token(bot)
        webhook_url = inbound_webhook_url(bot.platform, bot_id)
        success = await adapter.register_webhook(
            token, url=webhook_url, secret=unseal_webhook_secret(bot)
        )
        return {"success": success, "webhook_url": webhook_url}

    async def delete_webhook(self, bot_id: UUID) -> dict[str, Any]:
        """Remove the webhook from the bot's platform (switches to polling mode)."""
        bot = await self.get(bot_id)
        await prepare_adapter(bot.platform)
        adapter = get_adapter(bot.platform)
        token = self.get_decrypted_token(bot)
        success = await adapter.delete_webhook(token)
        return {"success": success}
