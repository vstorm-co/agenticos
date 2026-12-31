"""Channel bot, identity, and session schemas."""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import UUID

from pydantic import Field, SecretStr, computed_field, field_validator, model_validator

from app.schemas.base import BaseSchema
from app.schemas.urls import ServiceAddress
from app.services.channels.identity_scope import canonical_matrix_server
from app.services.channels.webhooks import (
    CODE_CONFIRMED_PLATFORMS,
    STREAM_ONLY,
    inbound_command_url,
    inbound_webhook_url,
)
from app.services.channels.whatsapp_templates import stored_template, to_stored
from app.services.speech_to_text import is_offered

if TYPE_CHECKING:
    from app.db.models.channel_link_request import ChannelLinkRequest


class AccessPolicy(BaseSchema):
    """Bot access control policy."""

    mode: Literal["open", "whitelist", "jwt_linked", "group_only"] = "open"
    whitelist: list[str] = []
    allowed_groups: list[str] = []
    discord_guild_ids: list[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]] = Field(
        default_factory=list,
        max_length=2500,
        description="Discord server IDs explicitly approved by the operator. Empty permits DMs only.",
    )
    require_link: bool = False
    answer_unlinked_direct: bool = Field(
        default=False,
        description=(
            "Answer a private chat from somebody with no linked account, as the agent itself. "
            "WhatsApp only, and a mode of jwt_linked or require_link still asks for a link."
        ),
    )
    accept_customer_files: bool = Field(
        default=False,
        description=(
            "Take files from a customer with no linked account on a line that answers them. "
            "WhatsApp only."
        ),
    )
    respond_to_broadcasts: bool = Field(
        default=False,
        description="Respond to channel-wide mentions as well as direct mentions. The platform must deliver the message to this bot.",
    )
    rate_limit_rpm: int = 10
    denied_message: str = "You are not authorised to use this bot."


class UsageReporting(BaseSchema):
    """When an agent says what a turn cost, and when it only records it.

    Lives on the binding rather than on the bot - see
    :class:`app.db.models.agent_exposure.AgentExposure` - so it is declared here
    beside `AccessPolicy` only because both are shapes stored as JSON on the
    channel side. They answer different questions and belong to different people:
    that one decides who may talk to the bot and is the operator's, this one
    decides how talkative the agent is about spending and is its author's.
    """

    mode: Literal["off", "always", "near_limit", "every_n"] = Field(
        default="near_limit",
        description=(
            "off records it and stays quiet; always reports every turn; "
            "near_limit reports once the budget or the workspace passes the "
            "threshold; every_n reports every n-th turn of a chat."
        ),
    )
    near_limit_percent: int = Field(
        default=80,
        ge=1,
        le=100,
        description="What near_limit compares the budget and the workspace against",
    )
    every_n: int = Field(
        default=10,
        ge=1,
        le=1000,
        description="The n in every_n, counted per chat rather than per bot",
    )


ACK_REACTION_PATTERN = r"^[a-z0-9_+\-]{1,64}$"
"""An emoji's name as Slack and Mattermost spell it, without the colons."""


StepDisplay = Literal["timeline", "plan"]
"""How a streamed answer shows its tool calls: one row each, or one plan."""


SELF_HOSTED = frozenset({"mattermost", "matrix", "imessage"})
"""Platforms whose every deployment is somebody's own server, so a bot carries its URL."""

WHATSAPP_ID_PATTERN = r"^\d{5,32}$"
"""A Cloud API phone number or account id: digits only."""
TEAMS_ID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
"""An Entra app id or tenant id: a GUID."""
FEISHU_APP_ID_PATTERN = r"^[A-Za-z0-9_-]{6,64}$"
"""A Feishu or Lark app's App ID (`cli_...`)."""


TOKEN_MAX_LENGTH = 8000
"""The longest token accepted: a Google Chat service account's JSON key.

Every other platform's token is held to 500 characters by the service, which
knows the bot's platform on an update as well as on a create."""


class ChannelBotCreate(BaseSchema):
    """Schema for creating a channel bot."""

    platform: str = Field("telegram", max_length=20)
    name: str = Field(..., max_length=255)
    token: str = Field(
        ...,
        repr=False,
        min_length=10,
        max_length=TOKEN_MAX_LENGTH,
        description=(
            "The bot's credential. At most 500 characters, except a Google Chat bot's, "
            "which is its service account's JSON key."
        ),
    )
    webhook_mode: bool = False
    webhook_url: str | None = None
    api_base_url: ServiceAddress | None = Field(
        default=None,
        max_length=500,
        description=(
            "The bot's own Mattermost, Matrix homeserver or BlueBubbles server URL. "
            "Required for Mattermost/Matrix/iMessage and refused for platforms with one "
            "address for everybody."
        ),
    )
    webhook_secret: str | None = Field(
        repr=False,
        default=None,
        min_length=8,
        max_length=255,
        description=(
            "The shared secret an inbound webhook is authenticated against. Paste "
            "the token Mattermost shows when the outgoing webhook is created; for "
            "Telegram, leave it empty and one is generated and handed over when "
            "the webhook is registered; for WhatsApp, it is the Meta app secret. "
            "Sealed in the vault, never returned."
        ),
    )
    access_policy: AccessPolicy = Field(default_factory=AccessPolicy)
    slack_signing_secret: str | None = Field(
        default=None,
        min_length=8,
        max_length=255,
        description=(
            "This Slack app's signing secret - inbound events are verified "
            "with it. Slack bots only; sealed in the vault, never returned."
        ),
    )
    slack_app_token: str | None = Field(
        default=None,
        min_length=8,
        max_length=500,
        description="This Slack app's xapp- token, for Socket Mode. Slack bots only.",
    )
    command_token: str | None = Field(
        default=None,
        min_length=8,
        max_length=255,
        description=(
            "The token Mattermost shows for the `/agent` slash command, which every "
            "request from it carries. Mattermost bots only; sealed, never returned."
        ),
    )
    teams_app_id: str | None = Field(
        default=None,
        pattern=TEAMS_ID_PATTERN,
        description=(
            "The Microsoft App ID of the Teams bot's Azure Bot registration. Teams "
            "bots only; the token is that app's client secret."
        ),
    )
    teams_tenant_id: str | None = Field(
        default=None,
        pattern=TEAMS_ID_PATTERN,
        description="The Entra tenant the single-tenant Azure Bot is registered in. Teams only.",
    )
    whatsapp_phone_number_id: str | None = Field(
        default=None,
        pattern=WHATSAPP_ID_PATTERN,
        description=(
            "The Cloud API id of the business phone number the bot answers on. "
            "WhatsApp bots only; the token is its System User access token."
        ),
    )
    whatsapp_account_id: str | None = Field(
        default=None,
        pattern=WHATSAPP_ID_PATTERN,
        description="The WhatsApp Business Account that owns the number. WhatsApp only.",
    )
    whatsapp_verify_token: str | None = Field(
        default=None,
        min_length=8,
        max_length=255,
        description=(
            "The verify token entered in Meta's webhook setup, which Meta echoes "
            "back once to subscribe. WhatsApp bots only; sealed, never returned. "
            "The Meta app secret goes in `webhook_secret`."
        ),
    )
    feishu_region: Literal["cn", "intl"] | None = Field(
        default=None,
        description=(
            "Where the Feishu or Lark app was created: `cn` is Feishu (open.feishu.cn), "
            "`intl` is Lark (open.larksuite.com). An app exists in one of them and "
            "this cannot be changed later. Feishu bots only."
        ),
    )
    feishu_app_id: str | None = Field(
        default=None,
        pattern=FEISHU_APP_ID_PATTERN,
        description=(
            "The app's App ID. Feishu bots only; the token is its App Secret and the "
            "webhook secret is its Encrypt Key."
        ),
    )
    feishu_tenant_key: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9_.-]{1,64}$",
        description="The enterprise tenant that owns this self-built app. Immutable.",
    )
    feishu_verification_token: SecretStr | None = Field(
        default=None,
        min_length=8,
        max_length=255,
        description=(
            "The app's Verification Token for HTTPS webhooks. Feishu bots "
            "only; sealed in the vault, never returned."
        ),
    )
    stream_answers: bool = Field(
        default=True,
        description=(
            "Stream answers natively where the platform draws them (Slack), with a "
            "step per tool call; otherwise a message is edited into place."
        ),
    )
    step_display: StepDisplay = Field(
        default="timeline",
        description="Show a streamed answer's tool calls as a `timeline` or as one `plan`.",
    )
    rate_answers: bool = Field(
        default=False, description="Opt in to thumbs under a finished answer to rate it."
    )
    ack_reaction: str | None = Field(
        default=None,
        pattern=ACK_REACTION_PATTERN,
        description=(
            "The emoji the bot reacts to a question with as it arrives, by the "
            "platform's name for it (`eyes`). Defaults to eyes on Slack, Telegram, Mattermost and Matrix, or emphasize on iMessage; explicit null disables it."
        ),
    )
    transcribe_voice_notes: bool = Field(
        default=True,
        description=(
            "Whether voice notes are transcribed at all. On by default, with the "
            "pair below or - with none - the agent's or organization's engine; "
            "off never transcribes, and a pair sent with it is refused."
        ),
    )
    speech_to_text_provider: str | None = Field(
        default=None,
        max_length=32,
        description=(
            "Which provider transcribes voice notes, from the speech-to-text "
            "catalog. Null inherits the agent's or the organization's."
        ),
    )
    speech_to_text_model: str | None = Field(
        default=None,
        max_length=255,
        description="Which of that provider's transcription models to use.",
    )
    speech_to_text_secret_id: UUID | None = Field(
        default=None,
        description=(
            "The vault key the bot's own pair is sent with: an organization-visible "
            "API key whose purpose is the provider. Required with a pair, refused "
            "without one."
        ),
    )

    @model_validator(mode="after")
    def _default_acknowledgement(self) -> ChannelBotCreate:
        """Choose a supported reaction only when creation omitted the setting."""
        if "ack_reaction" not in self.model_fields_set:
            if self.platform in {"slack", "telegram", "mattermost", "matrix"}:
                self.ack_reaction = "eyes"
            elif self.platform == "imessage":
                self.ack_reaction = "emphasize"
        return self

    @model_validator(mode="after")
    def _transcription_is_a_pair_the_catalog_lists(self) -> ChannelBotCreate:
        """Both halves or neither, and the catalog has to list the model.

        A provider with no model has nothing to call and a model with no provider
        has nowhere to send it, so one without the other is a setting that reads as
        configured and does nothing - the state somebody debugs by sending voice
        notes into silence.

        The model is checked against the catalog rather than left free text, unlike
        the chat model field: the endpoint refuses an unknown model with an error
        only the sender waiting for a reply ever sees, so a typo belongs on the
        form. Same bargain `ImageGenerationConfig` makes, and for the same reason.
        """
        provider, model = self.speech_to_text_provider, self.speech_to_text_model
        if (provider is None) != (model is None):
            raise ValueError(
                "Transcription needs a provider and a model together - one without "
                "the other is a setting that cannot run"
            )
        if provider is not None and model is not None and not is_offered(provider, model):
            raise ValueError(
                f"'{model}' is not a transcription model this deployment offers for {provider}"
            )
        if provider is None and self.speech_to_text_secret_id is not None:
            raise ValueError(
                "A transcription key goes with the bot's own provider and model - "
                "an inheriting bot uses the key of the level it inherits from"
            )
        return self

    @model_validator(mode="after")
    def _a_teams_bot_carries_its_registration(self) -> ChannelBotCreate:
        """A Teams bot is saved with its app and tenant, and nothing else is (#1985).

        Without both it can neither sign in to answer nor recognise a token meant
        for it. And it is always a webhook bot: Teams posts every activity to the
        bot's endpoint, and there is nothing to poll.
        """
        teams = self.platform == "teams"
        if teams and (self.teams_app_id is None or self.teams_tenant_id is None):
            raise ValueError("A Teams bot needs its Azure Bot's app ID and tenant ID")
        if not teams and (self.teams_app_id is not None or self.teams_tenant_id is not None):
            raise ValueError(f"An app and tenant ID are for a Teams bot, not a {self.platform} bot")
        if teams:
            self.webhook_mode = True
        return self

    @model_validator(mode="after")
    def _a_whatsapp_bot_carries_its_number(self) -> ChannelBotCreate:
        """A WhatsApp bot is saved with its number, account and both secrets (#2076).

        Without the number it cannot send, without the app secret no webhook can
        be believed and without the verify token Meta cannot subscribe it. And it
        is always a webhook bot: Meta posts every message to the bot's endpoint,
        and there is nothing to poll.
        """
        whatsapp = self.platform == "whatsapp"
        given = (
            self.whatsapp_phone_number_id,
            self.whatsapp_account_id,
            self.whatsapp_verify_token,
        )
        if whatsapp and (None in given or self.webhook_secret is None):
            raise ValueError(
                "A WhatsApp bot needs its phone number ID, account ID, app secret and verify token"
            )
        if not whatsapp and any(value is not None for value in given):
            raise ValueError(
                f"A phone number ID, account ID and verify token are for a WhatsApp bot, "
                f"not a {self.platform} bot"
            )
        if whatsapp:
            self.webhook_mode = True
        return self

    @model_validator(mode="after")
    def _a_google_chat_bot_is_reached_at_its_endpoint(self) -> ChannelBotCreate:
        """Google Chat posts every event to the app's endpoint: there is nothing to poll.

        No webhook secret either - an event is verified by Google's signed token.
        """
        if self.platform == "google_chat":
            if self.webhook_url is not None:
                raise ValueError("Use the Google Chat endpoint displayed in the bot settings")
            if self.webhook_secret is not None:
                raise ValueError(
                    "A Google Chat bot is verified by Google's token and takes no webhook secret"
                )
            self.webhook_mode = True
        return self

    @model_validator(mode="after")
    def _a_zalo_bot_is_reached_at_its_webhook(self) -> ChannelBotCreate:
        """Zalo is told the address and a secret minted here when the webhook is registered."""
        if self.platform == "zalo":
            if self.webhook_url is not None or self.webhook_secret is not None:
                raise ValueError("A Zalo bot's webhook address and secret are set by AgenticOS")
            self.webhook_mode = True
        return self

    @model_validator(mode="after")
    def _a_feishu_bot_carries_its_app(self) -> ChannelBotCreate:
        """Legacy submissions with both webhook credentials remain webhook registrations."""
        identity = (self.feishu_region, self.feishu_app_id, self.feishu_tenant_key)
        verification = self.feishu_verification_token
        if self.platform != "feishu":
            if any(value is not None for value in (*identity, verification)):
                raise ValueError(
                    "Region, App ID, tenant key and Verification Token are for a Feishu bot only"
                )
            return self
        if self.webhook_url is not None:
            raise ValueError("Use the Feishu endpoint displayed in the bot settings")
        has_hook_fields = self.webhook_secret is not None or verification is not None
        if "webhook_mode" not in self.model_fields_set and has_hook_fields:
            self.webhook_mode = True
        if None in identity or (
            self.webhook_mode and (verification is None or not self.webhook_secret)
        ):
            raise ValueError(
                "A Feishu bot needs its region, App ID and tenant key; webhooks also need an Encrypt Key and Verification Token"
            )
        if not self.webhook_mode and has_hook_fields:
            raise ValueError("A Feishu WebSocket bot takes no webhook credentials")
        if verification is not None and len(verification.get_secret_value().strip()) < 8:
            raise ValueError("A Feishu Verification Token must contain at least eight characters")
        return self

    @model_validator(mode="after")
    def _a_gateway_bot_has_no_webhook(self) -> ChannelBotCreate:
        """A Discord or Matrix bot is reached over its own connection, never a webhook (#2079, #2081)."""
        if self.platform in STREAM_ONLY and (self.webhook_mode or self.webhook_secret is not None):
            raise ValueError(
                f"A {self.platform} bot connects over its own connection and takes no webhook"
            )
        return self

    @model_validator(mode="after")
    def _a_self_hosted_bot_carries_its_server(self) -> ChannelBotCreate:
        """A Mattermost bot is saved with its server's URL, or not saved.

        Mattermost is self-hosted: there is no api.mattermost.com, so a bot that
        does not know its own server cannot post a reply, cannot open the event
        stream and cannot fetch a file somebody attached. Refusing here is what
        the adapter's own docstring promises - that a missing server URL is
        reported when the bot is saved, rather than the first time somebody
        messages it - and for a year it promised a check that did not exist:
        the field was on the model and on no schema, so every Mattermost bot
        ever created was registered and deaf.

        The other direction is the same rule as the Slack credentials below it.
        Telegram and Slack have one address for everybody, so a server URL on
        one of those is a value nothing will ever read.
        """
        if self.platform == "matrix" and self.api_base_url is not None:
            canonical_matrix_server(self.api_base_url)
        if self.platform in SELF_HOSTED and self.api_base_url is None:
            raise ValueError(
                "A self-hosted bot needs its server's URL - "
                "there is no default address to fall back to"
            )
        if self.platform not in SELF_HOSTED and self.api_base_url is not None:
            raise ValueError(
                f"A server URL is for a self-hosted platform - a {self.platform} bot "
                "has one address for everybody"
            )
        if self.platform == "imessage":
            from urllib.parse import urlsplit

            endpoint = urlsplit(self.api_base_url or "")
            if endpoint.query or endpoint.fragment:
                raise ValueError("An iMessage bridge endpoint cannot contain query or fragment")
            self.webhook_mode = True
        return self


class WhatsAppTemplateRead(BaseSchema):
    """A WhatsApp message template, as Meta lists it (#2076)."""

    name: str
    language: str
    body: str


class WhatsAppTemplateList(BaseSchema):
    """The templates a bot's account has that can carry a late answer."""

    items: list[WhatsAppTemplateRead]
    total: int


class WhatsAppLateTemplateChoice(BaseSchema):
    """The template a bot sends a late answer in: Meta's own name and language code."""

    name: str = Field(min_length=1, max_length=512)
    language: str = Field(min_length=2, max_length=15)


class ChannelBotUpdate(BaseSchema):
    """Schema for updating a channel bot (all fields optional).

    The Slack credentials distinguish omission from an explicit null: omitted
    leaves the stored value, null clears it. So does the transcription pair -
    null clears it, which since #1797 means "inherit", not "off". Off is
    `transcribe_voice_notes: false`, which refuses an explicit null.
    """

    name: str | None = Field(default=None, max_length=255)
    token: str | None = Field(default=None, min_length=10, max_length=TOKEN_MAX_LENGTH, repr=False)
    webhook_mode: bool | None = None
    webhook_url: str | None = None
    api_base_url: ServiceAddress | None = Field(default=None, max_length=500)
    webhook_secret: str | None = Field(default=None, min_length=8, max_length=255, repr=False)
    access_policy: AccessPolicy | None = None
    is_active: bool | None = None
    slack_signing_secret: str | None = Field(default=None, min_length=8, max_length=255)
    slack_app_token: str | None = Field(default=None, min_length=8, max_length=500)
    transcribe_voice_notes: bool | None = None
    command_token: str | None = Field(default=None, min_length=8, max_length=255)
    whatsapp_phone_number_id: str | None = Field(default=None, pattern=WHATSAPP_ID_PATTERN)
    whatsapp_account_id: str | None = Field(default=None, pattern=WHATSAPP_ID_PATTERN)
    whatsapp_verify_token: str | None = Field(default=None, min_length=8, max_length=255)
    feishu_verification_token: SecretStr | None = Field(default=None, min_length=8, max_length=255)
    ack_reaction: str | None = Field(default=None, pattern=ACK_REACTION_PATTERN)
    stream_answers: bool | None = None
    step_display: StepDisplay | None = None
    rate_answers: bool | None = None
    speech_to_text_provider: str | None = Field(default=None, max_length=32)
    speech_to_text_model: str | None = Field(default=None, max_length=255)
    speech_to_text_secret_id: UUID | None = None
    whatsapp_late_template: WhatsAppLateTemplateChoice | None = None
    """The template a WhatsApp bot sends a late answer in. Omitted leaves it, null clears it."""

    @model_validator(mode="after")
    def _a_named_transcription_model_is_one_that_exists(self) -> ChannelBotUpdate:
        """Checked where both are given, which is how the form sends them.

        A patch may legitimately carry one alone - the pairing is enforced against
        the stored row in the service, which is the only place that knows what the
        other half currently is. What can be decided here is whether a model this
        request names is one the catalog lists.
        """
        provider, model = self.speech_to_text_provider, self.speech_to_text_model
        if provider is not None and model is not None and not is_offered(provider, model):
            raise ValueError(
                f"'{model}' is not a transcription model this deployment offers for {provider}"
            )
        return self


class BotAgent(BaseSchema):
    """An agent bound to one bot, as the channels listing names it.

    `exposure_id` is the binding's own id, which is what unbinding addresses;
    `is_active` is that binding's pause state, so a paused binding is listed
    and the bot is not mistaken for an answering one.
    """

    exposure_id: UUID
    is_active: bool
    id: UUID
    name: str
    slug: str
    has_avatar: bool
    avatar_color: int | None = None


class InheritedSpeechToTextRead(BaseSchema):
    """What a bot's voice notes go to when it inherits rather than names a pair.

    For the hint beside "Inherit" in the bot's form: which provider and model,
    and whether the bot's agent or its organization chose them. The key is
    the inherited level's own and is not named - only whether one is usable,
    so the form can say the level still needs one.
    """

    provider: str
    model: str
    has_key: bool = False
    """Whether the inherited level names a key that is still usable for it."""
    language: str | None = None
    pair_source: Literal["agent", "organization"]
    language_source: Literal["agent", "organization"] | None = None
    agent_name: str | None = None
    """The agent this bot serves, through whose spec the pair may have come."""


class ChannelConnectionRead(BaseSchema):
    """Whether this bot's inbound connection is actually up.

    Absent where nothing is known - no Redis, or no supervisor has touched this
    bot since the entry expired. Unknown is its own answer: claiming healthy is
    the defect this reports on, and claiming broken is the same defect pointing
    the other way.
    """

    state: Literal["up", "down"]
    reason: str | None = None
    """What an operator can do about it, never a vendor exception's text."""


class ChannelBotRead(BaseSchema):
    """Schema for reading a channel bot (token_encrypted is never returned)."""

    id: UUID
    platform: str
    name: str
    is_active: bool
    webhook_mode: bool
    webhook_url: str | None
    # An address, not a credential: the panel has to show which server a bot
    # belongs to, and there is nothing secret about a hostname the operator
    # typed. The secret that goes with it is `has_webhook_secret` below.
    api_base_url: str | None = None
    access_policy: AccessPolicy
    # Booleans, never the values: the panel needs "is this configured", and a
    # response is the way a sealed credential usually escapes.
    has_webhook_secret: bool = False
    has_slack_signing_secret: bool = False
    has_slack_app_token: bool = False
    transcribe_voice_notes: bool = True
    """Whether voice notes are transcribed here at all; off wins over every pair."""
    has_command_token: bool = False
    # Identifiers, not secrets: the console builds the Teams app package from them.
    teams_app_id: str | None = None
    teams_tenant_id: str | None = None
    # The number and its account are identifiers; the verify token is a boolean.
    whatsapp_phone_number_id: str | None = None
    whatsapp_account_id: str | None = None
    has_whatsapp_verify_token: bool = False
    # The edition and the App ID are identifiers; the app's secrets are sealed.
    feishu_region: str | None = None
    feishu_app_id: str | None = None
    feishu_tenant_key: str | None = None
    whatsapp_late_template: WhatsAppTemplateRead | None = None
    """The template a late answer goes out in - not a secret; the operator's own template."""
    ack_reaction: str | None = None
    stream_answers: bool = True
    step_display: StepDisplay = "timeline"
    rate_answers: bool = True

    @field_validator("whatsapp_late_template", mode="before")
    @classmethod
    def _a_malformed_template_reads_as_none(cls, value: object) -> dict[str, str] | None:
        """Read through `stored_template`, so a malformed value never fails the bot list."""
        template = stored_template(value)
        return to_stored(template) if template else None

    @computed_field  # type: ignore[prop-decorator]  # pydantic's documented form
    @property
    def command_url(self) -> str | None:
        """The request URL for a Mattermost bot's `/agent` slash command, to paste there."""
        return inbound_command_url(str(self.id)) if self.platform == "mattermost" else None

    @computed_field  # type: ignore[prop-decorator]  # pydantic's documented form
    @property
    def messaging_endpoint(self) -> str | None:
        """The address a bot receives on, for the platforms that are told it by hand.

        A Teams bot's messaging endpoint goes into its Azure Bot resource (#1985), a Google
        Chat bot's into its Chat app's HTTP endpoint URL and authentication audience, a Feishu
        or Lark bot's into its app's event subscription and card callback; an SMS
        bot's is pasted into the Twilio number's incoming-message setting, an e-mail bot's into
        the mail relay (#2082).
        """
        return (
            inbound_webhook_url(self.platform, self.id)
            if self.platform in ("teams", "google_chat", "sms", "email")
            or (self.platform == "feishu" and self.webhook_mode)
            else None
        )

    @computed_field  # type: ignore[prop-decorator]  # pydantic's documented form
    @property
    def whatsapp_callback_url(self) -> str | None:
        """A WhatsApp bot's webhook callback URL, to paste into Meta's app dashboard (#2076)."""
        return inbound_webhook_url("whatsapp", self.id) if self.platform == "whatsapp" else None

    speech_to_text_provider: str | None = None
    speech_to_text_model: str | None = None
    """Which model transcribes voice notes here, or null to inherit one.

    Read back plainly: a provider id and a model id are choices somebody made,
    not credentials.
    """
    speech_to_text_secret_id: UUID | None = None
    """The vault key the bot's own pair is sent with, by id - never its value.
    Null with a pair means the key was deleted, and voice notes wait for another."""

    inherited_speech_to_text: InheritedSpeechToTextRead | None = None
    """What "inherit" resolves to for this bot, on the single-bot read only.

    Answered whatever the bot is set to now, because the form asks it before
    somebody switches to inherit. Null on the listing - resolving it reads each
    bot's agent version, which a page of bots should not pay for - and null
    where nothing resolves: no agent or organization provider, or no agent
    bound to the bot at all.
    """

    connection: ChannelConnectionRead | None = None
    """The state of the socket this bot receives on, for a polling bot.

    A webhook bot holds no connection and reports none - except a WhatsApp bot,
    whose "down" means Meta refused its access token on a send (#2076). A polling bot whose
    stream never opened used to look identical to a working one: the row showed
    `Polling`, an agent bound and nothing else, while the reason sat in a
    container log (#1351).
    """

    agents: list[BotAgent] = []
    """The agents bound here, paused bindings included and marked `is_active`.

    A bot with none is registered and silent, which is the state somebody is
    trying to explain when they open this page - and the listing said nothing
    about it at all. Not narrowed per agent: this endpoint already demands
    `channels:manage`, and the vault's `used_by` names agents the same way for
    the same reason.
    """

    created_at: datetime
    updated_at: datetime | None = None


class ChannelBotList(BaseSchema):
    """Paginated list of channel bots."""

    items: list[ChannelBotRead]
    total: int


class ChannelLinkRequestRead(BaseSchema):
    """Which chat account a link URL is about.

    Shown on the confirmation page before anything is joined: a page that says
    only "connect your account" asks somebody to trust a URL, and this is a URL
    that arrived in a chat.
    """

    platform: str
    server_url: str | None = None
    """The Matrix homeserver whose identity claim was confirmed."""
    platform_username: str | None = None
    platform_display_name: str | None = None
    expires_at: datetime
    # Two-way confirmation (`CODE_CONFIRMED_PLATFORMS`): the browser step is
    # done and the chat must now send `confirm_code`. The code is set only for
    # the person who confirmed; nobody else can read the request at all.
    awaiting_code: bool = False
    confirm_code: str | None = None
    # False where the platform's display name is the sender's own claim (a
    # WhatsApp profile name) rather than something the platform vouches for.
    display_name_verified: bool = True

    @classmethod
    def for_user(
        cls, request: ChannelLinkRequest, user_id: UUID, *, reveal_code: bool
    ) -> ChannelLinkRequestRead:
        """The page's view of a request; the code goes only to the person who confirmed.

        `reveal_code=False` withholds it even from them, for a session that is
        an administrator acting as that person: the code is what binds a chat to
        the account, and an impersonator must not read it.
        """
        return cls(
            platform=request.platform,
            platform_username=request.platform_username,
            platform_display_name=request.platform_display_name,
            expires_at=request.expires_at,
            awaiting_code=request.confirmed_user_id is not None,
            confirm_code=(
                request.confirm_code
                if reveal_code and request.confirmed_user_id == user_id
                else None
            ),
            display_name_verified=request.platform not in CODE_CONFIRMED_PLATFORMS,
        )


class LinkedAgent(BaseSchema):
    """An agent this chat account can reach, as a person recognises one."""

    id: UUID
    name: str
    slug: str
    has_avatar: bool
    avatar_color: int | None = None


class LinkedPlace(BaseSchema):
    """One bot a chat account has been used with, and what answers there.

    A `ChannelIdentity` is keyed on the platform and the account, never on a
    bot - so "Mattermost" is the whole of what the row could say about itself,
    and on a deployment with two Mattermost servers that is not enough to know
    which company's chat somebody just connected. The sessions hanging off the
    identity are the only record of where it has actually been used, and this is
    that record: which bot, on which host, answering as which agents.
    """

    bot_id: UUID
    bot_name: str
    host: str | None = None
    """The server this bot lives on, for the platforms that have one.

    Mattermost is self-hosted, so the host *is* the identifying fact - the
    hostname alone, never the configured URL: that value is an operator's and
    may carry a path or a port nobody needs to read here. `None` on Slack and
    Telegram, where every bot is on the same SaaS and the bot's name is the
    place.
    """

    agents: list[LinkedAgent] = []
    """What answers on this bot, narrowed to what the reader may see.

    Not simply every active binding: an agent somebody may not read is one they
    should not learn the name of from their own profile page, and a list here
    would be an enumeration endpoint wearing a friendly hat.
    """


class ChannelIdentityRead(BaseSchema):
    """Schema for reading a channel identity."""

    id: UUID
    user_id: UUID | None = None
    platform: str
    server_url: str | None = None
    """The Matrix homeserver whose identity claim was confirmed."""
    platform_user_id: str
    platform_username: str | None = None
    platform_display_name: str | None = None
    is_active: bool
    created_at: datetime
    places: list[LinkedPlace] = []
    """Where this account has been used, empty until it has been used anywhere."""


class ChannelIdentityList(BaseSchema):
    """The chat accounts one person has connected."""

    items: list[ChannelIdentityRead]
    total: int


class ChannelSessionRead(BaseSchema):
    """Schema for reading a channel session."""

    id: UUID
    bot_id: UUID
    identity_id: UUID
    conversation_id: UUID | None = None
    platform_chat_id: str
    chat_type: str
    is_active: bool
    last_message_at: datetime | None = None
    created_at: datetime


class ChannelSessionList(BaseSchema):
    """Paginated list of channel sessions."""

    items: list[ChannelSessionRead]
    total: int


class TeamsConversationRead(BaseSchema):
    """A Teams channel or group chat a bot is in - somewhere a trigger can post (#1985)."""

    id: UUID
    bot_id: UUID
    name: str | None = None
    conversation_type: Literal["channel", "groupChat"]
    last_activity_at: datetime


class TeamsConversationList(BaseSchema):
    items: list[TeamsConversationRead]


class WhatsAppCustomerRead(BaseSchema):
    """One customer of a WhatsApp line, as the people who manage it see them.

    `phone` is the full number, digits only, and is `None` for a customer who linked
    an account or whose number was never kept. It is returned to nobody who lacks
    `channels:manage`.
    """

    id: UUID
    bsuid: str
    phone: str | None = None
    profile_name: str | None = None
    username: str | None = None
    last_message_at: datetime | None = None
    linked: bool


class WhatsAppCustomerList(BaseSchema):
    """A page of a line's customers."""

    items: list[WhatsAppCustomerRead]
    total: int


class WhatsAppCustomerSearch(BaseSchema):
    """A number to find among a line's customers. It travels in the body, never the address."""

    phone: str = Field(pattern=r"^\+?[0-9 ()-]{3,24}$")


class WhatsAppCustomerForget(BaseSchema):
    """The customer to erase, named by the id the customer listing gave."""

    customer_id: UUID


class CustomerErasureRead(BaseSchema):
    """What an erasure removed, as counts: nothing here names the customer."""

    identities: int
    sessions: int
    customers: int
    conversations: int
    workspaces: int
    link_requests: int
    prompts: int
    runs_ended: int
    approvals_ended: int
    approvals_redacted: int
    manifests: int
    notifications: int
    handback_jobs: int
    handback_jobs_running: int
    delivery_jobs: int = 0
    delivery_jobs_running: int = 0


PublicLineKind = Literal[
    "integrations",
    "knowledge",
    "context",
    "skills",
    "tables",
    "web",
    "code",
    "generation",
    "delegates",
    "mcp",
    "files",
]
PublicLineVoice = Literal["off", "refused_no_org_cap", "on"]
PublicLineRefused = Literal[
    "memory",
    "conversation_search",
    "artifacts",
    "workflows",
    "background_tasks",
    "platform_mcp",
]


class PublicLineTableGrant(BaseSchema):
    """What an agent may do in one table."""

    name: str
    operations: list[str]


class PublicLineReach(BaseSchema):
    """One thing a customer with no account can reach through the agent on a public line.

    `detail` is a code the console and the CLI each put in their own words:
    `outside_ledger` means the use is not counted in the spending limit. `grants` and
    `may_create` say what is allowed in the tables of a `tables` reach.
    """

    kind: PublicLineKind
    names: list[str] = Field(default_factory=list)
    detail: Literal["outside_ledger"] | None = None
    grants: list[PublicLineTableGrant] = Field(default_factory=list)
    may_create: bool = False


class PublicLineRead(BaseSchema):
    """What a bot would answer people with no account with, and what bounds it.

    Computed from the agent the bot is bound to, so the warning shown before the
    switch is the spec's, not a hand-kept list.
    """

    answers_unlinked: bool
    agent_name: str | None = None
    agent_version: int | None = None
    agent_monthly_usd: Decimal | None = None
    organization_monthly_usd: Decimal | None = None
    can_turn_on: bool
    accept_customer_files: bool
    voice: PublicLineVoice
    rate_limit_rpm: int
    approval_expiry_hours: int
    recording_max_mb: int
    file_max_mb: int
    reaches: list[PublicLineReach]
    refused: list[PublicLineRefused]


class ChannelDiagnosticCheck(BaseSchema):
    code: Literal["active", "transport", "binding", "published", "identity", "personal_service"]
    status: Literal["ok", "warning", "blocked", "unknown"]
    detail: str | None = None


class ChannelDiagnosticsRead(BaseSchema):
    """Read-only readiness, evaluated for the signed-in caller, never another sender."""

    checks: list[ChannelDiagnosticCheck]
    account_scope: Literal["current_user"] = "current_user"
    credentials_probed: bool = False
