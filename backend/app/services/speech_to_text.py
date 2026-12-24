"""Which providers can turn speech into text, and which of their models to offer.

Shaped like :mod:`app.services.image_models`, and for the same reason: an id, a
name and a sentence saying when to reach for it is *data*, so it lives in
`app/core/catalog/speech_to_text_models.json` and adding a model released this
morning is one entry with no code. No provider listing answers this question -
`/v1/models` returns chat models, and none of them state which accept audio.

**Two declared API shapes.** OpenAI, Groq and Mistral use OpenAI-compatible
multipart transcription. ElevenLabs Scribe uses `/speech-to-text`, `xi-api-key`
and `model_id`. The catalog chooses the implemented transport; listing a model
does not make an unsupported API callable.

**One entry is not a vendor.** `openai_compatible` is the OpenAI transcription
route served by whatever the organization runs - a Whisper on its own network -
and is reached through a `speech` service connection, which holds the address
and, when the server wants one, the key (`via_connection`). It lists no models:
the server serves whatever it serves, so the model is the name the server knows
it by, and any non-empty name is offered.

The key works the way `image_models`' does: the pair is a pick from this
catalog and the key is a vault secret named beside it, whose purpose is the
provider. Speech to text is configured at three levels rather than on one
binding - the organization, an agent, a channel bot - and each level names its
own key next to its own pair (`speech_to_text_settings`). Model profiles are not
read: they are what a text run uses.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import TypeAdapter

from app.core import catalog, secret_purposes
from app.core.secret_kinds import SecretKind

RecordingFormat = Literal["webm", "wav"]
"""What a browser records a dictation in for one provider.

`webm` is whatever `MediaRecorder` makes - WebM or Ogg Opus, or MP4 on Safari.
`wav` is 16 kHz mono 16-bit PCM the page builds itself, for a provider that
documents neither WebM nor Opus.
"""

LanguageField = Literal["language", "languages", "language_code"]
"""How a model is told which language a recording is in.

`language`, one ISO-639-1 code, is the field OpenAI defined and Groq and
Mistral serve. OpenAI's `gpt-transcribe` replaces it with a `languages` list
and says not to send both. ElevenLabs uses `language_code`; each model declares its field.
"""

ComposerDictation = Literal["browser", "server"]
"""How the `/chat` composer transcribes for one agent: the browser's own speech
recognition, free and always there, or the agent's provider through this
deployment - only when the agent's Dictation switch is on and a pair and key
resolve for it."""

DictationUnavailable = Literal["no_provider", "not_offered", "no_key", "no_server"]
"""Why a recording for an agent would not reach a provider.

`no_provider`: no level names a pair. `not_offered`: the pair named was
withdrawn from the catalog. `no_key`: no usable key is named beside the pair -
it was never chosen, was deleted, or stopped being one that level may use - so
the fix is "choose a key". `no_server`: the same for a provider reached through
a `speech` connection - none is named, or the one named was deleted, moved,
turned off or lost its key - so the fix is "choose a server".
"""


@dataclass(frozen=True)
class SpeechToTextModel:
    """One model that transcribes, as a picker renders it."""

    id: str
    name: str
    description: str
    language_field: LanguageField = "language"
    chat: bool = False
    """Whether the same id may also hold a conversation on the provider's chat API.

    True where that is not ruled out, so the id is not refused as a
    transcription-only model (#2487). `voxtral-mini-latest` is an alias: an
    earlier Voxtral it pointed to answered on chat completions, and nothing
    states what it points to today - and an unknown model is never refused.
    """


@dataclass(frozen=True)
class SpeechToTextEntry:
    """One provider's transcription models, as the catalog file states them."""

    provider: str
    base_url: str | None
    """Where this provider serves the endpoint, or `None` for one reached through a
    service connection, whose row holds the address.

    In the file because nothing else knows it: `ProviderSpec` carries no address -
    the SDK holds those, and this does not go through the SDK. Every recording
    for a vendor goes here.
    """

    models: tuple[SpeechToTextModel, ...]
    api: str = "transcriptions"
    """How this provider is called: OpenAI-compatible or ElevenLabs multipart.

    A field rather than an assumption, so the day a provider is worth offering
    whose only route to audio is a chat call, the catalog can say so and the
    client can branch on it - instead of the caller growing a name check.
    """

    response_format: str | None = None
    """The `response_format` to ask for, or `None` to send none (plain JSON).

    Only for the length of the recording (#1797). Groq states a recording's
    `duration` in `verbose_json` and nowhere else, while OpenAI's `gpt-4o-*`
    models refuse that format outright - so it is the provider's entry that says,
    and a provider whose plain answer already carries the length (OpenAI's
    `usage`, Mistral's) is sent nothing it might not accept.
    """

    via_connection: bool = False
    """Reached through a `speech` service connection rather than at `base_url`.

    Such an entry has no address and no models: the connection says where the
    server is, and the model is whatever name the server answers to.
    """

    recording_format: RecordingFormat = "webm"
    """What a browser records a dictation in for this provider (#1797).

    In the file rather than in each client, because three clients record - the
    console's composer, the hosted page and the plain-JS widget - and a list of
    WAV-only providers kept in each was three lists to keep in step. Mistral
    documents WAV and MP3 input and never WebM or Opus, so it is `wav`.
    """


CATALOG: tuple[SpeechToTextEntry, ...] = catalog.load(
    "speech_to_text_models.json", TypeAdapter(tuple[SpeechToTextEntry, ...])
)

SUPPORTED_APIS = frozenset({"transcriptions", "elevenlabs"})
"""API shapes there is a client for. An entry naming another one is dropped."""


@dataclass(frozen=True)
class SpeechToTextProvider:
    """One provider that can transcribe, with what may be chosen on it."""

    provider: str
    name: str
    api: str
    base_url: str | None
    models: tuple[SpeechToTextModel, ...]
    response_format: str | None = None
    recording_format: RecordingFormat = "webm"
    via_connection: bool = False


def providers() -> tuple[SpeechToTextProvider, ...]:
    """Every provider that can transcribe, with the models the catalog lists.

    An entry is dropped where the platform does not know the provider, where it
    lists no models (unless it is reached through a connection, which never
    does), where its address disagrees with how it is reached - a vendor needs
    one, a connection holds it - where its API shape has no client, or where its
    credential is not a plain API key. Each implemented transport authenticates with one
    API-key header, so a provider needing a service account or an AWS pair
    would fail on its first call. The file is data and data can be wrong; a picker entry that
    fails when somebody sends a voice note is worse than one that is absent.
    """
    found: list[SpeechToTextProvider] = []
    for entry in CATALOG:
        spec = secret_purposes.get(entry.provider)
        if spec is None or entry.api not in SUPPORTED_APIS:
            continue
        if entry.via_connection != (entry.base_url is None):
            continue
        if not entry.models and not entry.via_connection:
            continue
        if spec.kind is not SecretKind.API_KEY:
            continue
        found.append(
            SpeechToTextProvider(
                provider=spec.id,
                name=spec.label,
                api=entry.api,
                base_url=entry.base_url,
                models=entry.models,
                response_format=entry.response_format,
                recording_format=entry.recording_format,
                via_connection=entry.via_connection,
            )
        )
    return tuple(found)


def by_provider(provider: str) -> SpeechToTextProvider | None:
    """The offering for one provider id, or None where it cannot transcribe."""
    return next((entry for entry in providers() if entry.provider == provider), None)


def recording_format(provider: str | None) -> RecordingFormat:
    """The format a browser records a dictation in for `provider`.

    `webm` where no provider resolves or the catalog no longer offers it: the
    recording is then refused as `not_configured` whatever its format, so the
    answer only has to be one a browser can make.
    """
    entry = by_provider(provider) if provider is not None else None
    return entry.recording_format if entry is not None else "webm"


MAX_SERVER_MODEL_CHARS = 255
"""The longest model name a server reached through a connection may be named with.

The width of every column a pair's model is stored in. Nothing else bounds a name
nobody catalogued, and it is written to every usage row the recording leaves."""


def is_offered(provider: str, model: str) -> bool:
    """Whether this provider can transcribe and the catalog lists this model.

    Both halves, so a value outside the catalog is refused at the form rather than
    when somebody sends a voice note - which is the wrong moment to learn about a
    typo, because the person who made it is not the person waiting. A provider
    reached through a connection offers any model it is named with - only the
    server knows what it serves - as long as the name is printable text no longer
    than `MAX_SERVER_MODEL_CHARS`: no control characters, no NUL.
    """
    entry = by_provider(provider)
    if entry is None:
        return False
    if entry.via_connection:
        return bool(model.strip()) and len(model) <= MAX_SERVER_MODEL_CHARS and model.isprintable()
    return any(candidate.id == model for candidate in entry.models)


SELF_HOSTED_IS_THE_ORGANIZATIONS = (
    "Speech to text: {subject} cannot name a self-hosted transcription server yet - it is "
    "chosen in the organization's speech-to-text settings. Name no provider to inherit it."
)
"""The refusal an agent or a bot gets for an `openai_compatible` pair of its own.

Only the organization names a `speech` connection today; the levels below inherit
it. One sentence for both, so the two refusals cannot drift apart."""


def via_connection(provider: str | None) -> bool:
    """Whether `provider` is reached through a `speech` service connection."""
    entry = by_provider(provider) if provider is not None else None
    return entry is not None and entry.via_connection


def default_choice() -> tuple[str, str] | None:
    """The provider and model a bot starts on, or None if nothing is offered.

    The first model of the first capable provider, so the default follows the
    catalog rather than repeating an id that would then have to change twice.
    `None` is possible and is not an error: a build whose providers all want
    service accounts offers no transcription, and a caller has to say so rather
    than pick something that cannot run. A provider reached through a connection
    is never the default: it has no model to start on and no server until one is
    chosen.
    """
    offered = [entry for entry in providers() if not entry.via_connection]
    if not offered:
        return None
    return offered[0].provider, offered[0].models[0].id


LANGUAGES: tuple[str, ...] = (
    "af",
    "ar",
    "hy",
    "az",
    "be",
    "bs",
    "bg",
    "ca",
    "zh",
    "hr",
    "cs",
    "da",
    "nl",
    "en",
    "et",
    "fi",
    "fr",
    "gl",
    "de",
    "el",
    "he",
    "hi",
    "hu",
    "is",
    "id",
    "it",
    "ja",
    "kn",
    "kk",
    "ko",
    "lv",
    "lt",
    "mk",
    "ms",
    "mr",
    "mi",
    "ne",
    "no",
    "fa",
    "pl",
    "pt",
    "ro",
    "ru",
    "sr",
    "sk",
    "sl",
    "es",
    "sw",
    "sv",
    "tl",
    "ta",
    "th",
    "tr",
    "uk",
    "ur",
    "vi",
    "cy",
)
"""The languages a recording may be pinned to, as ISO-639-1 codes.

Whisper's supported list, in the order of the languages' English names, which
every catalogued provider accepts as the `language` form field. A code outside it
is refused at the organization's PATCH rather than sent to a provider that
answers with its own error text.
"""
