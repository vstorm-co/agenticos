"""Schemas for agent embeds - the public surfaces one agent is published on.

Three of them, and the *kind* is what tells them apart: a widget pasted into
somebody else's site, a raw socket somebody writes their own client against, and
a page we serve ourselves at a link. They share a public key, a rate bucket, a
budget and a pause switch, and they differ in what there is to configure - which
is why `config` is one discriminated union rather than three columns with two of
them inert on every row.
"""

import logging
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field, HttpUrl, StringConstraints, field_validator, model_validator

from app.schemas.base import BaseSchema, TimestampSchema
from app.services.realtime_models import Transport
from app.services.speech_to_text import RecordingFormat

logger = logging.getLogger(__name__)

AuthMode = Literal["public", "jwt"]

EmbedKind = Literal["widget", "socket", "page"]
"""Which surface an embed is.

Fixed at creation and never changed afterwards, for the reason the agent is not
changeable either: every tag already pasted, every client already written and
every link already sent names this row, and turning a widget into a page would
change what all three do without touching any of them.
"""


DictationMode = Literal["off", "browser", "server"]
"""How a visitor's microphone turns speech into text on a public surface (#1797).

`off` offers no microphone. `browser` uses the browser's own speech recognition,
which hands the audio to the browser's vendor and never to this deployment.
`server` records in the page and sends the audio to the organization's own
speech-to-text provider - the agent's override or the organization's - which is
billed to the organization and counted against nothing a model run is.
"""

_DICTATION_DESCRIPTION = (
    "How a visitor dictates: `off`, `browser` (the browser's own speech recognition - "
    "the audio goes to the browser's vendor, and nothing reaches this deployment) or "
    "`server` (recorded in the page and transcribed by the organization's own "
    "speech-to-text provider, on the organization's bill). `server` is refused when it "
    "is switched on while no provider and credential resolve for the agent; a page or "
    "widget whose provider goes away later offers no microphone rather than a broken one."
)


_VOICE_CONVERSATION_DESCRIPTION = (
    "Offer visitors a voice call with the agent (#54). Off by default and separate from "
    "dictation. Saving it on is refused while the agent has no published voice it can call "
    "with. Visitors cannot approve anything, so tools "
    "that need approval are left out of their calls."
)


class WidgetConfig(BaseSchema):
    """What the bubble in the corner of somebody else's page looks like.

    A fixed set of fields rather than a stylesheet: this markup runs on somebody
    else's page, and free-form CSS in a JSONB column is a stylesheet nobody
    reviews shipped to a third party's browser.
    """

    kind: Literal["widget"] = "widget"
    title: str = Field(default="Ask us anything", max_length=80)
    subtitle: str = Field(default="", max_length=120)
    greeting: str = Field(default="Hi - what can I help you with?", max_length=400)
    placeholder: str = Field(default="Type your message…", max_length=80)
    accent: str = Field(default="#4f46e5", pattern=r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
    position: Literal["left", "right"] = "right"
    launcher_label: str = Field(default="Chat", max_length=24)
    dictation: DictationMode = Field(default="off", description=_DICTATION_DESCRIPTION)
    voice_conversation: bool = Field(default=False, description=_VOICE_CONVERSATION_DESCRIPTION)
    quick_replies: list[Annotated[str, StringConstraints(min_length=1, max_length=60)]] = Field(
        default_factory=list,
        max_length=4,
        description=(
            "Suggested first messages offered under the greeting. A click sends one "
            "as the visitor; they disappear once the conversation starts."
        ),
    )
    show_sources: bool = Field(
        default=False,
        description=(
            "Name the documents an answer drew on, under the answer. Only the names - "
            "never the passages - and off by default, because a file name can say "
            "more than the page it answers on was meant to."
        ),
    )


class SocketConfig(BaseSchema):
    """A client of one's own, and so nothing here to style.

    Empty on purpose rather than absent. Whoever connects to the socket renders
    the conversation themselves - a mobile app, a kiosk, a component in their own
    design system - so a colour or a launcher label would be a field we store and
    nobody reads. What this kind *does* carry is the shared configuration every
    embed has: the origin allow-list its handshake is checked against, its auth
    mode, its context and its rate limit.
    """

    kind: Literal["socket"] = "socket"


HostedLogo = Literal["agent", "organization", "custom", "none"]


class PageConfig(BaseSchema):
    """What a page we serve ourselves is branded with.

    A fixed set of fields, for the same reason `WidgetConfig` is one: this
    renders to the public internet, and free-form styling in a JSONB column is a
    stylesheet nobody reviews.

    Its own model rather than more fields on `WidgetConfig`, because the two
    surfaces do not describe the same thing: a launcher label and a corner to sit
    in mean nothing on a full page, and a page needs a browser-tab title a bubble
    has no use for.
    """

    kind: Literal["page"] = "page"
    title: str = Field(
        default="",
        max_length=80,
        description="The page and browser-tab title. Empty falls back to the agent's name.",
    )
    welcome: str = Field(
        default="",
        max_length=600,
        description=(
            "Shown above the composer before the first question. It is rendered "
            "to the visitor and never sent to the model - a greeting in the "
            "model's history is a turn the agent thinks it took."
        ),
    )
    accent: str = Field(default="#4f46e5", pattern=r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
    dictation: DictationMode = Field(default="off", description=_DICTATION_DESCRIPTION)
    voice_conversation: bool = Field(default=False, description=_VOICE_CONVERSATION_DESCRIPTION)
    allow_new_conversation: bool = Field(
        default=True,
        description=(
            "Whether the visitor may start a fresh thread. It mints a new "
            "continuity key, so the old thread is not deleted - it is simply no "
            "longer the one this browser resumes."
        ),
    )
    allow_files: bool = Field(
        default=False,
        description=(
            "Whether a visitor may attach a file. Off by default, and it is the "
            "only setting here that lets a stranger *store* something: the bytes "
            "go through the same allowlist, parser and storage a member's upload "
            "does, under a cap of their own and a per-visitor limit. Where the "
            "file then goes is the runner's decision and not this surface's - a "
            "workspace where the agent has one, the prompt where it does not."
        ),
    )
    show_thinking: bool = Field(
        default=False,
        description=(
            "Whether the visitor sees the agent's reasoning as it arrives. Off by "
            "default, and it is a filter on *emission*: the frame is never sent "
            "rather than hidden, because reasoning hidden in CSS is an agent's "
            "reasoning sitting in a stranger's devtools."
        ),
    )
    show_tool_steps: bool = Field(
        default=True,
        description=(
            "Whether the visitor sees what the agent is doing while it works - "
            "*Searched the knowledge base*, *Ran a query*. On by default because "
            "the alternative is a page that goes quiet for thirty seconds, which "
            "reads as broken."
        ),
    )
    show_tool_results: bool = Field(
        default=False,
        description=(
            "Whether a step opens into what it was called with and what came "
            "back. Off by default: an argument list and a tool's raw output are "
            "written for the model, and on a public surface they are the most "
            "likely thing to carry something internal - an address, a row from a "
            "system, a knowledge-base passage nobody meant to publish. It has no "
            "effect while `show_tool_steps` is off, because there is no step to "
            "open."
        ),
    )
    logo: HostedLogo = Field(
        default="agent",
        description=(
            "Which image the page shows: the agent's avatar, the organization's, "
            "one uploaded for this page, or none. `custom` names the file in "
            "`agent_embeds.logo_path`, which is written by the upload route and "
            "never by this field - a path accepted from a request body is a "
            "caller naming any file the process can open. There is deliberately "
            "no field for a URL of your own: a page we serve fetching an "
            "operator-supplied image is one more thing to make safe."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _allow_voice_withdrawn(cls, data: Any) -> Any:
        """Read a stored `allow_voice` as the `dictation` it meant (#1797).

        `allow_voice: true` was the browser's own speech recognition, so it is
        `browser`; `false` is `off`. A row that already names `dictation` keeps it
        and the old key is dropped, which makes this idempotent. Without it a page
        published before the change would silently lose its microphone - the
        schema does not forbid extra keys - and the next re-dump of its config
        (a logo upload rewrites it) would erase the setting for good.
        `0153_embed_dictation` rewrites the stored rows; this covers anything
        that reaches the model without passing through that, a YAML or an API
        client written against the old field included.
        """
        if not isinstance(data, dict) or "allow_voice" not in data:
            return data
        migrated = {key: value for key, value in data.items() if key != "allow_voice"}
        if "dictation" not in migrated:
            migrated["dictation"] = "browser" if data["allow_voice"] is True else "off"
            logger.warning(
                "embed_allow_voice_withdrawn",
                extra={"dictation": migrated["dictation"]},
            )
        return migrated


EmbedConfig = Annotated[WidgetConfig | SocketConfig | PageConfig, Field(discriminator="kind")]
"""The half of an embed that depends on which surface it is.

Tagged by `kind` inside the object rather than beside it, so there is one place
a client says which surface it means and one place the server reads it back. The
`agent_embeds.kind` column is that tag projected out, because a `CHECK` cannot
usefully read a JSONB key and neither can an index.
"""


class EmbedVariable(BaseSchema):
    """One thing the integration must tell this embed about the visitor.

    A name and a promise, and nothing about *where* the value comes from - the
    widget reads `window.AgenticOSContext`, a page reads its own URL, and a
    declaration that also named a source would be a second place for those to
    disagree.
    """

    name: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
        description=(
            "The key the page supplies, e.g. `plan`. Lower case, digits and "
            "underscores - it is written into a prompt and read back by a "
            "person, not evaluated."
        ),
    )
    required: bool = Field(
        default=False,
        description=(
            "Whether the agent is expected to have it. A missing required value "
            "omits its line and is logged rather than refusing the turn: a "
            "visitor must not lose an answer because an integrator forgot a key."
        ),
    )
    description: str = Field(
        default="",
        max_length=200,
        description="What it is for, shown to whoever writes the integration",
    )
    url_safe: bool = Field(
        default=False,
        description=(
            "Whether a page may take this value from `?var_<name>=` in its own "
            "URL. Off by default and deliberately per variable: a query "
            "parameter is visitor-controlled input, so `user_tier=premium` typed "
            "into the address bar has to be impossible unless somebody decided "
            "otherwise for that one variable. It has no meaning on a widget or a "
            "socket, where the value arrives from an integration the operator "
            "controls."
        ),
    )


class EmbedCreate(BaseSchema):
    """Publish one agent on one public surface."""

    agent_id: UUID
    name: str = Field(min_length=1, max_length=128)
    config: EmbedConfig = Field(
        description=(
            "Which surface this is, and what it looks like. The `kind` inside it "
            "is fixed at creation - see `EmbedKind`."
        )
    )
    auth_mode: AuthMode = "public"
    # Required in `jwt` mode and refused in `public` mode; the service enforces
    # both, because a secret stored where nothing reads it is a secret somebody
    # believes is protecting them.
    jwt_secret: str | None = Field(default=None, min_length=16, max_length=512)
    allowed_origins: list[HttpUrl] = Field(
        default_factory=list,
        max_length=20,
        description=(
            "Sites a widget may be opened from, or a socket handshake may report. "
            "Required for both and refused on a page, which is served from this "
            "deployment's own origin and nowhere else."
        ),
    )
    context: str | None = Field(default=None, max_length=2000)
    context_variables: list[EmbedVariable] = Field(
        default_factory=list,
        max_length=20,
        description=(
            "What the integration must tell this embed about the visitor in front "
            "of it. Appended to the agent's instructions as a marked block of "
            "data - values arrive from a browser, so they are never instructions."
        ),
    )
    rate_limit_per_minute: int = Field(default=10, ge=1, le=120)


class EmbedUpdate(BaseSchema):
    """Everything an embed may change after it exists.

    Two things are not here on purpose. The agent, because repointing a live
    surface at a different one silently changes what a customer's visitors are
    talking to. And the *kind*, because a tag, a client and a link already exist
    naming this key - `config` may be edited, but a config of a different kind is
    refused rather than migrating the row underneath them. Delete it and publish
    a new one, which leaves a trail.
    """

    name: str | None = Field(default=None, min_length=1, max_length=128)
    config: EmbedConfig | None = None
    auth_mode: AuthMode | None = None
    jwt_secret: str | None = Field(default=None, min_length=16, max_length=512)
    allowed_origins: list[HttpUrl] | None = Field(default=None, max_length=20)
    context: str | None = Field(default=None, max_length=2000)
    context_variables: list[EmbedVariable] | None = Field(default=None, max_length=20)
    is_active: bool | None = None
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=120)


class EmbedRead(BaseSchema, TimestampSchema):
    """One published surface, as its owner sees it.

    `jwt_secret` is absent by construction: it is written once and never read
    back, like every other credential this platform stores.

    The three integration strings are `None` on the kinds they do not belong to,
    rather than assembled for every row and filtered by whoever renders them: a
    script tag for a socket integration is a line somebody would paste.
    """

    id: UUID
    agent_id: UUID
    name: str
    kind: EmbedKind
    config: EmbedConfig
    public_key: str
    auth_mode: AuthMode
    has_jwt_secret: bool
    allowed_origins: list[str]
    context: str | None
    context_variables: list[EmbedVariable] = []
    is_active: bool
    rate_limit_per_minute: int
    # Whether an uploaded logo is actually there, so the Builder can offer to
    # replace one rather than to upload a second. The path itself stays here:
    # it is an internal address, and the route that streams it is what decides
    # a page may hand that one image out without a session.
    has_custom_logo: bool
    # Ready to paste, on a widget. Assembled server-side so the one place that
    # knows the public URL is the deployment's own configuration.
    snippet: str | None
    # The socket, on a widget and on a socket integration: the widget speaks this
    # protocol, so its own row publishing the URL is what makes "write your own
    # client instead" a step rather than a rewrite. Carries no token - see
    # `socket_url_for`.
    socket_url: str | None
    # The link, on a page. Off the frontend's base URL, because the page is
    # served by the frontend.
    page_url: str | None


class EmbedSummary(BaseSchema):
    """Publication status for readers without access to agent configuration."""

    kind: EmbedKind
    is_active: bool


class EmbedList(BaseSchema):
    items: list[EmbedRead | EmbedSummary]
    total: int


class PublicEmbedConfig(BaseSchema):
    """What the widget itself is told, before anybody has authenticated.

    Deliberately thin. It is served to any origin on the allow-list and is
    therefore public: a name, a look, and whether a token will be demanded. No
    agent id, no organization, no counts.
    """

    title: str
    subtitle: str
    greeting: str
    placeholder: str
    accent: str
    position: Literal["left", "right"]
    launcher_label: str
    quick_replies: list[str]
    requires_token: bool
    agent_name: str
    avatar_url: str = Field(
        description=(
            "The agent's face: its uploaded picture on this API, or the face drawn "
            "from its handle on the console. An image URL either way"
        )
    )
    avatar_thinking_url: str | None = Field(
        description=(
            "The drawn face mid-thought, shown while a turn runs. Null for an "
            "uploaded picture, which has no second expression"
        )
    )
    dictation: DictationMode = Field(
        default="off",
        description=(
            "What the widget's microphone does. `server` is sent only while a provider "
            "and credential resolve, and `off` otherwise - a visitor gets no microphone "
            "rather than a broken one, and no account of the operator's setup."
        ),
    )
    dictation_max_seconds: int = Field(
        default=300, description="The organization's longest dictation; the recording stops there"
    )
    dictation_format: RecordingFormat = Field(
        default="wav",
        description=(
            "What to record in for `server`: `wav` (16 kHz mono 16-bit PCM), or `webm` "
            "from MediaRecorder where the deployment accepts compressed audio"
        ),
    )
    voice_conversation: bool = Field(
        default=False,
        description=(
            "Whether the visitor is offered a voice call. Sent true only while a call would "
            "start - the agent's published voice resolving - "
            "and false otherwise, with nothing about why."
        ),
    )
    voice_transport: Transport | None = Field(
        default=None,
        description="How a call carries audio, `webrtc` or `relay`; null while no call is offered",
    )

    @field_validator("agent_name")
    @classmethod
    def _no_empty_name(cls, value: str) -> str:
        return value or "Assistant"


class PublicPageConfig(BaseSchema):
    """What a hosted page renders itself from, before anybody says anything.

    Thin for the same reason `PublicEmbedConfig` is: served to whoever has the
    link, so a name, a look and what the page may ask for - no agent id, no
    organization, no counts.

    `variables` is the declared set a visitor's URL may fill, and only the ones
    marked URL-safe reach it. The page needs the list to know which `?var_…`
    parameters to forward; the server drops anything else regardless, so this is
    a convenience rather than the enforcement.
    """

    title: str
    welcome: str
    accent: str
    logo_url: str | None
    agent_name: str
    variables: list[str] = []
    # What the page may offer, decided by the operator and sent rather than
    # inferred. A capability the page decided for itself would be one the
    # operator cannot turn off.
    dictation: DictationMode = Field(
        default="off",
        description=(
            "What the page's microphone does. `server` is sent only while a provider "
            "and credential resolve, and `off` otherwise - see `PublicEmbedConfig`."
        ),
    )
    dictation_max_seconds: int = 300
    dictation_format: RecordingFormat = "wav"
    voice_conversation: bool = Field(
        default=False,
        description=(
            "Whether the visitor is offered a voice call. Sent true only while a call would "
            "start - the agent's published voice resolving - "
            "and false otherwise, with nothing about why."
        ),
    )
    voice_transport: Transport | None = Field(
        default=None,
        description="How a call carries audio, `webrtc` or `relay`; null while no call is offered",
    )
    allow_new_conversation: bool = True
    allow_files: bool = False


class PublicUpload(BaseSchema):
    """What a visitor is told about a file they just sent.

    The id, so the next message can name it, and the filename, so the composer
    can draw the card they are looking at. Nothing else: the parse, the size and
    the storage path belong to whoever reads the transcript.
    """

    id: UUID
    filename: str
