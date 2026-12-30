"""Turning a voice note into text, on the key named for it.

A voice message is the one attachment an agent cannot be handed as a file: a
model reads a PDF and looks at a screenshot, and an `audio/ogg` blob is a byte
count. So a bot that receives one has three options - ignore it, tell the sender
it cannot listen, or transcribe it. This is the third.

**Which key, and why it is never chosen here.** The key is named next to the
pair, wherever the pair was chosen - the organization's default, an agent's
override, a channel bot's own - and arrives here as a `secret_id`
(`speech_to_text_settings`). This only opens it: no model profile is scanned
and no vault key is looked up by provider, because with two keys for one
provider either lookup is a guess about who pays. A key that is gone, is for
another provider, or - where the platform spends it for everybody - is no
longer organization-visible, is refused as `not_configured`. The deployment's
own environment key is never used.

**Catalogued API shapes.** OpenAI-compatible transcription and ElevenLabs Scribe
both upload multipart audio and return text. Their endpoint, key header, model
and language fields differ; the catalog selects the transport.

**A self-hosted server is named, too.** The catalog's `openai_compatible` entry
has no address: the pair is sent to the `speech` service connection named in
place of a key (`service_id`), which holds the server's address, the
`response_format` it is asked for and - only when the server wants one - its key.
A keyless connection is called with no `Authorization` header at all. The
connection must still be one the organization may name, switched on, and, when
keyed, carry a key that is in the vault and stored for the connection's address;
one inherited from the organization's default must still be that default when
the recording is sent. Otherwise the pair is `not_configured`, as a missing
vendor key is.

**A failure raises, and says why.** Every refusal is a domain exception carrying
`details.reason` - `not_configured`, `not_json`, `too_large`, `empty`,
`provider_error`, `timeout` - and never the provider's own text. The channel
router turns any of them into its per-recording "could not be transcribed" line,
so a bot still answers without the transcript rather than going silent; the ML
facade records them in the usage log and hands them to the caller, so the
composer can say what went wrong.
"""

import asyncio
import json
import logging
import math
import sys
from dataclasses import dataclass
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConfigurationError, ExternalServiceError
from app.db.models.service_connection import ServiceConnection, ServiceConnectionKind
from app.repositories import service_connection_repo
from app.services import speech_to_text
from app.services.organization_secret import OrganizationSecretService
from app.services.speech_to_text import LanguageField

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 60.0
"""How long one transcription may take.

A voice note is short and the providers here are fast, but a cold model on a busy
endpoint is not - and this sits in front of an answer somebody is waiting for in a
chat window, where the alternative to a slow reply is no reply.
"""

MAX_BYTES = 25 * 1024 * 1024
"""What the endpoint accepts, which is smaller than what a chat platform sends.

Refused before the upload rather than after it: a 25 MB POST that comes back 413
has spent the time twice.
"""


MAX_SERVER_ANSWER_BYTES = 4 * 1024 * 1024
"""The most a self-hosted server's answer may be, as sent.

A server reached through a connection is whatever the organization pointed at,
not a vendor: an answer read whole could be any size. The transcript of the
longest recording accepted here is a small fraction of this. It is asked for
and held to `identity`, so the bytes counted are the bytes parsed: a
compressed answer could expand far past this inside one decoded chunk.
"""

MAX_SERVER_AUDIO_SECONDS = 24 * 60 * 60
"""The longest a self-hosted server may say a recording was, when nothing measured it.

A recording's byte count is no bound on its length: Opus spends almost nothing on
silence, so a quiet minute of voice note can take fewer bytes than its lowest
bitrate, 6 kbit/s, would. Its measured length (`Recording.seconds`) is the
bound; this is the ceiling where nobody measured one, and over a measured one a
file built by hand overstates. A day is longer than anybody's voice note, and
well inside the usage log's integer count of milliseconds.
"""

MAX_SPOKEN_CHARS_PER_SECOND = 30
"""More characters than anyone speaks in a second; fast speech is about 20."""

MAX_SERVER_TEXT_CHARS = 100_000
"""The longest transcript taken from a self-hosted server; the rest is dropped.

A transcript is put into a conversation and an agent's prompt, so a server
must not be able to fill a context window with text nobody said. A recording
whose length was measured is first held to what that length could hold
(`MAX_SPOKEN_CHARS_PER_SECOND`); this caps the longest ones, and every one
measured by nobody, at roughly 25,000 tokens - about two hours of
ordinary speech, which is what the 25 MB a transcription accepts holds at 32 kbit/s.
"""


class _UnreadableServerAnswer(Exception):
    """A self-hosted server's answer passed `MAX_SERVER_ANSWER_BYTES`, or came encoded."""


class _NotJsonServerAnswer(Exception):
    """A self-hosted server's answer, read whole, is not a JSON object."""


RECORDING_EXTENSIONS: dict[str, str] = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
}
"""The extension a provider is sent for each recording type.

OpenAI and Groq read the format from the file name, not from the part's
content type, so the name is chosen from the type rather than passed through:
a Telegram voice note arrives named `audio`, a Slack clip may say `.mp4`, and
`.opus` or `.aac` is a name the endpoint refuses for audio it would have
read. MP4 audio goes as `.m4a`, the name OpenAI, Groq and Mistral all list.
Shared by composer dictation and channel voice notes, so the two cannot
disagree about what a type is called.
"""

RECORDING_TYPE_ALIASES: dict[str, str] = {
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/opus": "audio/ogg",
    "audio/x-ogg": "audio/ogg",
    "audio/mp3": "audio/mpeg",
}
"""Other names clients and platforms use for the same containers."""


def recording_type(mime_type: str) -> str:
    """A recording's type without parameters, in the spelling `RECORDING_EXTENSIONS` uses.

    `audio/webm;codecs=opus` is `audio/webm`, `Audio/X-WAV` is `audio/wav`. A
    type nobody aliased is returned lowercased and otherwise as given.
    """
    base = mime_type.split(";", 1)[0].strip().lower()
    return RECORDING_TYPE_ALIASES.get(base, base)


@dataclass(frozen=True)
class Recording:
    """A voice note, in hand."""

    content: bytes
    filename: str
    mime_type: str
    seconds: float | None = None
    """Its length as the caller measured it - read off the container, counted in
    its samples, or stated by the platform it came from - or `None` where
    nobody could. Only a self-hosted server's answer is held to it."""


@dataclass(frozen=True)
class TranscriptionResult:
    """What was said, and how long the recording was where the provider says."""

    text: str
    audio_seconds: float | None
    """The provider's own figure (`audio_seconds_of`), or `None` where its answer
    carries none - `gpt-4o(-mini)-transcribe` reports tokens, not seconds. A
    caller with a figure of its own (platform metadata, the browser's clock)
    falls back to it; nothing here decodes the audio to measure it."""


def audio_seconds_of(payload: dict[str, object]) -> float | None:
    """The recording's length in an `/audio/transcriptions` answer, if it states one.

    Three shapes, in the order they are trusted:

    - OpenAI bills `whisper-1` by duration and says so: `usage.type ==
      "duration"` with `usage.seconds`. Its `gpt-4o-*` models answer
      `usage.type == "tokens"`, which is not a length and is not read as one.
    - Mistral answers `usage.prompt_audio_seconds`.
    - Groq answers a top-level `duration`, in `verbose_json` only - which is why
      its catalog entry asks for that format (`SpeechToTextEntry.response_format`).

    A value that is not a positive number - absent, a string, a boolean, zero -
    is no figure at all rather than a recording of no length. An integer too
    large for a float (JSON has no bound on one) is infinite, which a caller's
    bound then holds and the usage log records as unmeasured, instead of an
    `OverflowError` escaping a transcription that otherwise worked.
    """
    usage = payload.get("usage")
    candidates: list[object] = []
    if isinstance(usage, dict):
        if usage.get("type") == "duration":
            candidates.append(usage.get("seconds"))
        candidates.append(usage.get("prompt_audio_seconds"))
    candidates.append(payload.get("duration"))
    for value in candidates:
        if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
            return math.inf if value > sys.float_info.max else float(value)
    return None


class TranscriptionService:
    """Transcribes a recording with the model a bot was configured with."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def transcribe(
        self,
        recording: Recording,
        *,
        organization_id: UUID,
        provider: str,
        model: str,
        secret_id: UUID | None,
        shared_key: bool,
        language: str | None = None,
        service_id: UUID | None = None,
        server_named: bool = False,
        server_keyless: bool = False,
    ) -> TranscriptionResult:
        """The words in this recording, and its length where the provider states it.

        `secret_id` is the vault key named next to the pair, and `shared_key`
        whether it is spent on everybody's behalf (`ResolvedSpeechToText.shared_key`),
        which then requires it to be organization-visible. `service_id` is the
        `speech` connection named instead, for a provider reached through one;
        `secret_id` is then not read. It is the organization's default server,
        sent to only while the organization still names it, unless
        `server_named` says the caller named it for this call on an authority of
        its own, and `server_keyless` that this authority covers no key
        (`usable_server`). `language` is an ISO-639-1 code to pin the
        recording to; `None` leaves the engine to detect it.

        Raises:
            ConfigurationError: `reason="not_configured"` - the pair is not offered,
                no key is named, or the named key is not usable for the provider;
                for a provider reached through a connection, no usable connection
                is named (`usable_server`). `reason="not_json"` - the connection's
                server answered something other than a JSON object, as one whose
                default `response_format` is `text` does when none is set.
            BadRequestError: `reason="too_large"` over `MAX_BYTES`, or `reason="empty"`
                when the engine heard nothing.
            ExternalServiceError: `reason="timeout"` or `reason="provider_error"`. The
                provider's own text stays in the log: a provider client puts the
                request URL, key and all, in its message.
        """
        context = {"provider": provider, "model": model}
        entry = speech_to_text.by_provider(provider)
        if entry is None or not speech_to_text.is_offered(provider, model):
            logger.warning(
                "Transcription asked for a model that is not offered: %s/%s", provider, model
            )
            raise ConfigurationError(
                message=f"{provider} does not offer {model} for transcription here.",
                details={"reason": "not_configured", **context},
            )

        if len(recording.content) > MAX_BYTES:
            logger.info(
                "Recording of %d bytes is over the transcription limit", len(recording.content)
            )
            raise BadRequestError(
                message="The recording is larger than transcription accepts.",
                details={"reason": "too_large", "limit_bytes": MAX_BYTES, **context},
            )

        if entry.via_connection:
            server = await self.usable_server(
                organization_id,
                service_id,
                provider=provider,
                named=server_named,
                keyless=server_keyless,
            )
            if server is None:
                logger.warning("No usable %s server is named to transcribe with", provider)
                raise ConfigurationError(
                    message="No usable transcription server is chosen here.",
                    details={"reason": "not_configured", **context},
                )
            return await self._post(
                recording,
                base_url=server.base_url,
                api_key=await self._server_key(server, provider=provider, context=context),
                model=model,
                language=language,
                # A server reached through a connection is listed with no models, so
                # none declares another field: OpenAI's own `language` is the route's.
                language_field="language",
                response_format=server.response_format,
                context=context,
                api=entry.api,
                bounded=True,
            )

        api_key = (
            None
            if secret_id is None
            else await OrganizationSecretService(self.db).transcription_key(
                organization_id, secret_id, provider=provider, shared=shared_key
            )
        )
        if api_key is None:
            logger.warning("No usable %s key is named to transcribe with", provider)
            raise ConfigurationError(
                message=f"No usable {provider} key is chosen for transcription here.",
                details={"reason": "not_configured", **context},
            )
        # `is_offered` above found it, and `providers()` drops a vendor with no address.
        offered = next(candidate for candidate in entry.models if candidate.id == model)
        assert entry.base_url is not None
        return await self._post(
            recording,
            base_url=entry.base_url,
            api_key=api_key,
            model=model,
            language=language,
            language_field=offered.language_field,
            response_format=entry.response_format,
            context=context,
            api=entry.api,
        )

    async def usable_server(
        self,
        organization_id: UUID,
        service_id: UUID | None,
        *,
        provider: str,
        named: bool = False,
        keyless: bool = False,
    ) -> ServiceConnection | None:
        """The `speech` connection a pair on `provider` would be sent to - its key never opened.

        Usable means it is named, is the organization's own or the deployment's,
        is still the organization's default server unless the caller `named` it
        for this one call, is a `speech` connection of this provider, is switched
        on, is keyless where the caller's authority to name it covers no key
        (`keyless`: no `connections:view`, so a key given to it since the caller
        named it is not theirs to spend), and - when it was given a key - still
        holds one that is in the organization's vault, is an API key of the
        connection's purpose, and is stored for the connection's address. The key
        is the connection's, lent by whoever registered it, so it is not also
        required to be organization-visible: that is the rule every other
        connection's key follows.

        The default is read with the address it sends to, in one statement
        (`service_connection_repo.get_speech_default`): a recording resolved to the
        default before the connection moved is refused, not sent to the new
        address, which moving it unnamed and nobody holding `org:settings` chose.
        """
        if service_id is None:
            return None
        row = (
            await service_connection_repo.get_visible(
                self.db, service_id, organization_id=organization_id
            )
            if named
            else await service_connection_repo.get_speech_default(
                self.db, service_id, organization_id=organization_id
            )
        )
        if (
            row is None
            or row.kind != ServiceConnectionKind.SPEECH.value
            or row.provider != provider
            or not row.is_active
        ):
            return None
        if not row.requires_key:
            return row
        if keyless or row.secret_id is None or row.organization_id != organization_id:
            return None
        key = await OrganizationSecretService(self.db).usable_transcription_key(
            organization_id, row.secret_id, provider=provider, shared=False, sent_to=row.base_url
        )
        return None if key is None else row

    async def _server_key(
        self, server: ServiceConnection, *, provider: str, context: dict[str, str]
    ) -> str | None:
        """The key a usable server is sent, or `None` for a keyless one.

        The key is read again here, so whether it may go to the server's address
        is asked again, of the value opened: one rotated since `usable_server`
        to a new value stored for other addresses is not lent to this one.

        Raises:
            ConfigurationError: `reason="not_configured"` - the key stopped being
                usable between `usable_server` and here.
        """
        if not server.requires_key:
            return None
        # `usable_server` checked that a keyed row names a key in its owner's vault.
        assert server.secret_id is not None and server.organization_id is not None
        api_key = await OrganizationSecretService(self.db).transcription_key(
            server.organization_id,
            server.secret_id,
            provider=provider,
            shared=False,
            sent_to=server.base_url,
        )
        if api_key is None:
            logger.warning("The %s server's key is no longer usable", provider)
            raise ConfigurationError(
                message="No usable transcription server is chosen here.",
                details={"reason": "not_configured", **context},
            )
        return api_key

    async def has_key(
        self,
        organization_id: UUID,
        *,
        provider: str,
        secret_id: UUID | None,
        shared_key: bool,
        service_id: UUID | None = None,
    ) -> bool:
        """Whether `transcribe` would find the named key usable - read, never opened.

        So a readiness check can say "choose a key" without a plaintext leaving
        the vault. "Usable", not "works": a key revoked at the provider is still
        found here, and is reported when a recording arrives as `provider_error`.
        For a provider reached through a connection, the connection named in
        place of the key is what has to be usable (`usable_server`).
        """
        if speech_to_text.via_connection(provider):
            return (
                await self.usable_server(organization_id, service_id, provider=provider) is not None
            )
        if secret_id is None:
            return False
        row = await OrganizationSecretService(self.db).usable_transcription_key(
            organization_id, secret_id, provider=provider, shared=shared_key
        )
        return row is not None

    @staticmethod
    async def _post(
        recording: Recording,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        language: str | None,
        language_field: LanguageField,
        response_format: str | None,
        context: dict[str, str],
        api: str = "transcriptions",
        bounded: bool = False,
    ) -> TranscriptionResult:
        """Post multipart audio using the catalogued OpenAI or ElevenLabs shape.

        The provider's own error text is logged and never raised: it reaches a
        chat or a composer as part of an answer, and a provider client puts the
        failing request URL - key in the query string - in its message. A keyless
        server (`api_key` `None`) is sent no credential header.

        `bounded` is for a self-hosted server (`_read_bounded`): its whole answer
        must arrive unencoded within `TIMEOUT_SECONDS` and `MAX_SERVER_ANSWER_BYTES`,
        and its stated length is held to the recording's measured one
        (`Recording.seconds`), and never past `MAX_SERVER_AUDIO_SECONDS`; its
        transcript to what that length could hold, and never past
        `MAX_SERVER_TEXT_CHARS`.
        """
        elevenlabs = api == "elevenlabs"
        # A server's answer is counted as it arrives, so it is asked for as is.
        headers: dict[str, str] = {"Accept-Encoding": "identity"} if bounded else {}
        if api_key is not None:
            headers |= (
                {"xi-api-key": api_key} if elevenlabs else {"Authorization": f"Bearer {api_key}"}
            )
        data = {"model_id" if elevenlabs else "model": model}
        if language is not None:
            # A list field, form-encoded the way OpenAI's own clients send one.
            data["languages[]" if language_field == "languages" else language_field] = language
        if response_format is not None:
            data["response_format"] = response_format
        url = f"{base_url.rstrip('/')}/{'speech-to-text' if elevenlabs else 'audio/transcriptions'}"
        files = {"file": (recording.filename, recording.content, recording.mime_type)}
        try:
            # A redirect is refused, never followed: a server's key goes to its own address.
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
                if bounded:
                    payload = await TranscriptionService._read_bounded(
                        client, url, headers=headers, data=data, files=files
                    )
                else:
                    response = await client.post(url, headers=headers, data=data, files=files)
                    response.raise_for_status()
                    payload = response.json()
        except (httpx.TimeoutException, TimeoutError) as exc:
            logger.warning("Transcription timed out for model %s", model, exc_info=True)
            raise ExternalServiceError(
                message="The transcription provider did not answer in time.",
                details={"reason": "timeout", "stage": "engine", **context},
            ) from exc
        except _NotJsonServerAnswer as exc:
            # The answer may be a transcript: neither logged nor put in the refusal.
            logger.warning("Transcription server answered no JSON for model %s", model)
            raise ConfigurationError(
                message=(
                    "The transcription server did not answer JSON. If it answers text by "
                    "default, set the connection's response_format to json; otherwise check "
                    "the connection's address."
                    if response_format is None
                    else "The transcription server did not answer JSON for response_format "
                    f"{response_format}. Check that it supports that format."
                ),
                details={"reason": "not_json", "stage": "engine", **context},
            ) from exc
        except Exception as exc:
            logger.warning("Transcription request failed for model %s", model, exc_info=True)
            raise ExternalServiceError(
                message="The transcription provider refused or failed the request.",
                details={"reason": "provider_error", "stage": "engine", **context},
            ) from exc

        answer: dict[str, object] = payload if isinstance(payload, dict) else {}
        text = str(answer.get("text") or "").strip()
        seconds = audio_seconds_of(answer)
        if bounded:
            # Nobody says more than the recording can hold, and its length feeds the
            # usage log: a server's own figures are held to the length measured for it.
            longest = float(MAX_SERVER_AUDIO_SECONDS)
            if recording.seconds is not None and recording.seconds > 0:
                longest = min(recording.seconds, longest)
            text = text[
                : min(MAX_SERVER_TEXT_CHARS, math.ceil(longest * MAX_SPOKEN_CHARS_PER_SECOND))
            ]
            seconds = None if seconds is None else min(seconds, longest)
        if not text:
            logger.info("Transcription for model %s came back empty", model)
            raise BadRequestError(
                message="No speech was heard in the recording.",
                details={"reason": "empty", "stage": "engine", **context},
            )
        return TranscriptionResult(text=text, audio_seconds=seconds)

    @staticmethod
    async def _read_bounded(
        client: httpx.AsyncClient,
        url: str,
        *,
        headers: dict[str, str],
        data: dict[str, str],
        files: dict[str, tuple[str, bytes, str]],
    ) -> dict[str, object]:
        """A self-hosted server's JSON answer, read under a deadline and a size cap.

        httpx's timeout bounds each wait, not the answer: a server that keeps
        sending runs past it, so the whole exchange is held to `TIMEOUT_SECONDS`.
        The body is read raw and abandoned past `MAX_SERVER_ANSWER_BYTES`, before
        anything is parsed. An answer that names a `Content-Encoding` other than
        `identity`, which was asked for, is refused before a byte of it is read:
        decoding it is what would let a few kilobytes become gigabytes.

        Raises:
            TimeoutError: The answer did not complete in time.
            httpx.HTTPStatusError: The server answered with an error status.
            _UnreadableServerAnswer: The answer passed the size cap, or came encoded.
            _NotJsonServerAnswer: The answer is not a JSON object - plain text, from a
                server whose default `response_format` is `text`.
        """
        raw = bytearray()
        async with (
            asyncio.timeout(TIMEOUT_SECONDS),
            client.stream("POST", url, headers=headers, data=data, files=files) as response,
        ):
            response.raise_for_status()
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding != "identity":
                raise _UnreadableServerAnswer
            async for chunk in response.aiter_raw():
                raw.extend(chunk)
                if len(raw) > MAX_SERVER_ANSWER_BYTES:
                    raise _UnreadableServerAnswer
        # Refused outside the `except`, so the refusal does not carry the
        # `JSONDecodeError` as its context: that holds the whole answer in `doc`.
        try:
            payload: object = json.loads(raw)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise _NotJsonServerAnswer
        return payload
