"""Turning a voice note into text, and every way that can fail with a reason.

Almost all of this is about refusals. Every failure raises a domain exception
whose `details.reason` names it - `not_configured`, `not_json`, `too_large`,
`empty`, `provider_error`, `timeout` - so a channel bot can say it could not
listen to *this* message and the composer can say why.

The other half is what must never reach a caller: a provider client puts the
failing request URL in its exception message, and a URL carries a key in its
query string.
"""

import asyncio
import gzip
import json
import traceback
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest

from app.core.exceptions import (
    AppException,
    BadRequestError,
    ConfigurationError,
    ExternalServiceError,
)
from app.core.secret_kinds import ApiKeySecret, SecretKind, seal_secret
from app.core.vault import VaultScope
from app.services import speech_to_text
from app.services.organization_secret import OrganizationSecretService
from app.services.transcription import (
    MAX_BYTES,
    MAX_SERVER_AUDIO_SECONDS,
    RECORDING_EXTENSIONS,
    RECORDING_TYPE_ALIASES,
    Recording,
    TranscriptionService,
    audio_seconds_of,
    recording_type,
)

pytestmark = pytest.mark.anyio

ORG = uuid4()


KEY = uuid4()

_OPENS_THE_KEY = OrganizationSecretService.transcription_key
"""The vault's own reader, for a test that has `vault_key` open a stored row."""


def _vault_row(secret_id: UUID, api_key: str, endpoints: list[str]) -> MagicMock:
    """This organization's API key for a self-hosted server, sealed, stored for `endpoints`."""
    sealed = seal_secret(ApiKeySecret(api_key=api_key), scope=VaultScope.organization(ORG))
    return MagicMock(
        id=secret_id,
        organization_id=ORG,
        kind=SecretKind.API_KEY.value,
        purpose="openai_compatible",
        visibility="private",
        sealed_secret=sealed.ciphertext,
        key_version=sealed.key_version,
        endpoints=endpoints,
    )


@pytest.fixture(autouse=True)
def vault_key(monkeypatch) -> AsyncMock:
    """The named key opens to `sk-test-key`, unless a test says it is not usable."""
    found = AsyncMock(return_value="sk-test-key")
    monkeypatch.setattr(OrganizationSecretService, "transcription_key", found)
    return found


def _recording(content: bytes = b"ogg-bytes") -> Recording:
    return Recording(content=content, filename="voice.ogg", mime_type="audio/ogg")


def _offered() -> tuple[str, str]:
    provider = speech_to_text.providers()[0]
    return provider.provider, provider.models[0].id


def _responds(payload: object, *, status: int = 200) -> MagicMock:
    response = MagicMock()
    response.json = MagicMock(return_value=payload)
    response.raise_for_status = MagicMock(
        side_effect=None
        if status < 400
        else httpx.HTTPStatusError("boom", request=MagicMock(), response=MagicMock())
    )
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


class TestATranscriptionThatWorks:
    async def test_the_words_come_back(self, monkeypatch):
        provider, model = _offered()
        client = _responds({"text": "  co tu widzisz  "})

        with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
            found = await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        assert found.text == "co tu widzisz"

    async def test_it_posts_the_recording_as_multipart_to_the_right_endpoint(self, monkeypatch):
        provider, model = _offered()
        client = _responds({"text": "hello"})

        with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        call = client.post.await_args
        assert call.args[0].endswith("/audio/transcriptions")
        assert call.kwargs["data"]["model"] == model
        assert call.kwargs["files"]["file"][0] == "voice.ogg"
        assert call.kwargs["headers"]["Authorization"] == "Bearer sk-test-key"


class TestEveryFailureIsNamed:
    async def test_a_model_the_catalog_does_not_list(self, monkeypatch):
        provider, _ = _offered()

        with pytest.raises(ConfigurationError) as raised:
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model="whisper-imaginary",
            )

        assert raised.value.details["reason"] == "not_configured"

    async def test_a_provider_that_cannot_transcribe(self):
        with pytest.raises(ConfigurationError) as raised:
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider="anthropic",
                model="whisper-1",
            )

        assert raised.value.details["reason"] == "not_configured"

    async def test_a_recording_over_the_endpoints_limit_is_not_uploaded(self, monkeypatch):
        """Refused before the POST: a 25 MB upload that comes back 413 has spent
        the time twice, and somebody is waiting."""
        provider, model = _offered()
        client = _responds({"text": "never asked"})

        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client),
            pytest.raises(BadRequestError) as raised,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(b"x" * (MAX_BYTES + 1)),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        assert raised.value.details["reason"] == "too_large"
        client.post.assert_not_awaited()

    async def test_a_refusal_from_the_endpoint(self, monkeypatch):
        provider, model = _offered()
        client = _responds({}, status=429)

        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client),
            pytest.raises(ExternalServiceError) as raised,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        assert raised.value.details["reason"] == "provider_error"

    async def test_a_timeout(self, monkeypatch):
        provider, model = _offered()
        client = MagicMock()
        client.post = AsyncMock(side_effect=httpx.ReadTimeout("too slow"))
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)

        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client),
            pytest.raises(ExternalServiceError) as raised,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        assert raised.value.details["reason"] == "timeout"

    @pytest.mark.parametrize("payload", [{}, {"text": ""}, {"text": "   "}, [], "text"])
    async def test_an_answer_with_no_words_in_it(self, monkeypatch, payload: object):
        """Silence transcribed as an empty string must not become an empty user
        message: the caller has to be able to tell that apart from words."""
        provider, model = _offered()
        client = _responds(payload)

        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client),
            pytest.raises(BadRequestError) as raised,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        assert raised.value.details["reason"] == "empty"


class TestTheNamedKey:
    """The key is the one named next to the pair - opened, never looked up (#1797)."""

    async def test_the_named_key_is_sent_to_the_catalogs_address(self, vault_key: AsyncMock):
        provider, model = _offered()
        client = _responds({"text": "hi"})

        with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                provider=provider,
                model=model,
                secret_id=KEY,
                shared_key=True,
            )

        sent = client.post.await_args
        assert sent.kwargs["headers"] == {"Authorization": "Bearer sk-test-key"}
        entry = speech_to_text.by_provider(provider)
        assert entry is not None
        assert sent.args[0] == f"{entry.base_url.rstrip('/')}/audio/transcriptions"
        assert vault_key.await_args.args == (ORG, KEY)
        assert vault_key.await_args.kwargs == {"provider": provider, "shared": True}

    async def test_an_agents_key_is_opened_as_lent_not_shared(self, vault_key: AsyncMock):
        """An agent's key need not be organization-visible: its publisher lent it."""
        provider, model = _offered()

        with patch(
            "app.services.transcription.httpx.AsyncClient", return_value=_responds({"text": "a"})
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                provider=provider,
                model=model,
                secret_id=KEY,
                shared_key=False,
            )

        assert vault_key.await_args.kwargs["shared"] is False

    async def test_no_key_named_is_refused_without_a_lookup_or_a_request(
        self, monkeypatch, vault_key: AsyncMock
    ):
        """And never the deployment's own environment key in its place."""
        provider, model = _offered()
        monkeypatch.setenv("OPENAI_API_KEY", "sk-from-the-environment")
        client = _responds({"text": "never asked"})

        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client),
            pytest.raises(ConfigurationError) as raised,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                provider=provider,
                model=model,
                secret_id=None,
                shared_key=True,
            )

        assert raised.value.details["reason"] == "not_configured"
        vault_key.assert_not_awaited()
        client.post.assert_not_awaited()

    async def test_a_named_key_that_is_not_usable_is_refused(self, vault_key: AsyncMock):
        """Deleted, for another provider, or made private since: the vault says
        none, and nothing else is tried in its place."""
        provider, model = _offered()
        vault_key.return_value = None
        client = _responds({"text": "never asked"})

        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client),
            pytest.raises(ConfigurationError) as raised,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                provider=provider,
                model=model,
                secret_id=KEY,
                shared_key=True,
            )

        assert raised.value.details["reason"] == "not_configured"
        client.post.assert_not_awaited()


class TestWhetherAKeyIsUsable:
    """Existence only: a readiness check asks without a plaintext being opened."""

    async def test_no_key_named_is_not_usable_and_nothing_is_read(self, monkeypatch):
        usable = AsyncMock()
        monkeypatch.setattr(OrganizationSecretService, "usable_transcription_key", usable)

        found = await TranscriptionService(MagicMock()).has_key(
            ORG, provider="openai", secret_id=None, shared_key=True
        )

        assert found is False
        usable.assert_not_awaited()

    @pytest.mark.parametrize(("row", "expected"), [(object(), True), (None, False)])
    async def test_the_vault_decides_without_unsealing(
        self, monkeypatch, vault_key: AsyncMock, row: object, expected: bool
    ):
        usable = AsyncMock(return_value=row)
        monkeypatch.setattr(OrganizationSecretService, "usable_transcription_key", usable)

        found = await TranscriptionService(MagicMock()).has_key(
            ORG, provider="groq", secret_id=KEY, shared_key=False
        )

        assert found is expected
        assert usable.await_args.args == (ORG, KEY)
        assert usable.await_args.kwargs == {"provider": "groq", "shared": False}
        vault_key.assert_not_awaited()


class TestTheLanguage:
    async def test_the_language_is_sent_when_one_is_set(self, monkeypatch):
        provider, model = "openai", "whisper-1"
        client = _responds({"text": "cześć"})

        with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
                language="pl",
            )

        assert client.post.await_args.kwargs["data"] == {"model": model, "language": "pl"}

    async def test_a_model_that_takes_a_list_is_sent_languages_and_not_language(self):
        """`gpt-transcribe` replaces `language` with `languages` and refuses both."""
        client = _responds({"text": "cześć"})

        with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider="openai",
                model="gpt-transcribe",
                language="pl",
            )

        assert client.post.await_args.kwargs["data"] == {
            "model": "gpt-transcribe",
            "languages[]": "pl",
        }

    async def test_no_language_sends_only_the_model(self, monkeypatch):
        """Left out rather than sent empty, so the engine detects the language."""
        provider, model = _offered()
        client = _responds({"text": "hi"})

        with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(),
                organization_id=ORG,
                secret_id=KEY,
                shared_key=True,
                provider=provider,
                model=model,
            )

        assert client.post.await_args.kwargs["data"] == {"model": model}


@pytest.mark.parametrize(
    ("payload", "seconds"),
    [
        ({"text": "a", "usage": {"type": "duration", "seconds": 3}}, 3.0),
        ({"text": "a", "usage": {"type": "tokens", "input_tokens": 40}}, None),
        ({"text": "a", "usage": {"prompt_audio_seconds": 7, "prompt_tokens": 9}}, 7.0),
        ({"text": "a", "duration": 2.48, "x_groq": {"id": "req_1"}}, 2.48),
        ({"text": "a"}, None),
        ({"text": "a", "duration": "12"}, None),
        ({"text": "a", "duration": True}, None),
        ({"text": "a", "duration": 0}, None),
        ({"text": "a", "usage": "duration"}, None),
    ],
    ids=[
        "openai-whisper",
        "openai-gpt-4o-tokens",
        "mistral",
        "groq-verbose",
        "nothing",
        "a-string",
        "a-boolean",
        "zero",
        "usage-not-an-object",
    ],
)
def test_a_providers_length_is_read_in_its_own_shape(
    payload: dict[str, object], seconds: float | None
) -> None:
    """`gpt-4o-transcribe` bills tokens, and a token count is not a length."""
    assert audio_seconds_of(payload) == seconds


async def test_the_length_comes_back_with_the_words(monkeypatch) -> None:
    provider, model = _offered()
    client = _responds({"text": "hi", "usage": {"type": "duration", "seconds": 4}})

    with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
        found = await TranscriptionService(MagicMock()).transcribe(
            _recording(),
            organization_id=ORG,
            secret_id=KEY,
            shared_key=True,
            provider=provider,
            model=model,
        )

    assert (found.text, found.audio_seconds) == ("hi", 4.0)


async def test_groq_is_asked_for_the_verbose_answer_that_carries_a_length(monkeypatch) -> None:
    """Groq states `duration` only in `verbose_json`; its catalog entry says so."""
    entry = speech_to_text.by_provider("groq")
    assert entry is not None
    assert entry.response_format == "verbose_json"
    client = _responds({"text": "hi", "duration": 1.5})

    with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
        found = await TranscriptionService(MagicMock()).transcribe(
            _recording(),
            organization_id=ORG,
            secret_id=KEY,
            shared_key=True,
            provider="groq",
            model=entry.models[0].id,
        )

    assert client.post.await_args.kwargs["data"]["response_format"] == "verbose_json"
    assert found.audio_seconds == 1.5


@pytest.mark.parametrize("provider", ["openai", "mistral"])
def test_providers_whose_plain_answer_has_a_length_are_sent_no_format(provider: str) -> None:
    """OpenAI's `gpt-4o-*` refuse `verbose_json`; plain JSON is what they all accept."""
    entry = speech_to_text.by_provider(provider)
    assert entry is not None
    assert entry.response_format is None


@pytest.mark.parametrize(
    ("setup", "error", "reason", "stage"),
    [
        ("no_key", ConfigurationError, "not_configured", None),
        ("not_offered", ConfigurationError, "not_configured", None),
        ("too_large", BadRequestError, "too_large", None),
        ("http_error", ExternalServiceError, "provider_error", "engine"),
        ("timeout", ExternalServiceError, "timeout", "engine"),
        ("empty", BadRequestError, "empty", "engine"),
    ],
)
async def test_each_failure_raises_with_a_reason_and_no_provider_text(
    vault_key: AsyncMock, setup: str, error: type[AppException], reason: str, stage: str | None
) -> None:
    """The reason is what a caller acts on; the provider's text, which can carry
    the request URL and its key, is what it must never see.

    The engine's own failures say `stage="engine"`, so the ML usage log records
    them against the engine rather than against the caller's input."""
    provider, model = _offered()
    recording = _recording()
    client = _responds({"text": "hi"})
    if setup == "no_key":
        vault_key.return_value = None
    if setup == "not_offered":
        model = "no-such-model"
    if setup == "too_large":
        recording = _recording(b"x" * (MAX_BYTES + 1))
    if setup == "http_error":
        client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "401 for https://api.example/?key=sk-leak",
                request=MagicMock(),
                response=MagicMock(),
            )
        )
    if setup == "timeout":
        client.post = AsyncMock(side_effect=httpx.ReadTimeout("slow at ?key=sk-leak"))
    if setup == "empty":
        client = _responds({"text": "   "})

    with (
        patch("app.services.transcription.httpx.AsyncClient", return_value=client),
        pytest.raises(error) as raised,
    ):
        await TranscriptionService(MagicMock()).transcribe(
            recording,
            organization_id=ORG,
            secret_id=KEY,
            shared_key=True,
            provider=provider,
            model=model,
        )

    assert raised.value.details is not None
    assert raised.value.details["reason"] == reason
    assert raised.value.details.get("stage") == stage
    assert raised.value.details["provider"] == provider
    assert "sk-leak" not in raised.value.message
    assert "sk-leak" not in str(raised.value.details)


class TestWhatARecordingIsCalled:
    """One table for dictation and channel voice notes, so the two agree."""

    @pytest.mark.parametrize(
        ("claimed", "base"),
        [
            ("audio/webm;codecs=opus", "audio/webm"),
            ("Audio/X-WAV", "audio/wav"),
            ("audio/wave", "audio/wav"),
            ("audio/x-m4a", "audio/mp4"),
            ("audio/m4a", "audio/mp4"),
            ("audio/opus", "audio/ogg"),
            ("audio/x-ogg", "audio/ogg"),
            ("audio/mp3", "audio/mpeg"),
            ("audio/flac", "audio/flac"),
        ],
    )
    def test_a_type_is_read_without_parameters_and_by_its_usual_name(self, claimed: str, base: str):
        assert recording_type(claimed) == base

    def test_every_alias_names_a_type_with_an_extension(self):
        """An alias to a type the table has no extension for would rename
        nothing, and the provider would be sent the platform's name again."""
        assert set(RECORDING_TYPE_ALIASES.values()) <= set(RECORDING_EXTENSIONS)


@pytest.mark.parametrize("language", [None, "pl"])
async def test_elevenlabs_scribe_uses_its_header_endpoint_and_multipart_fields(language):
    client = _responds({"text": "Cześć", "words": [{"end": 2.3}]})
    with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
        found = await TranscriptionService(MagicMock()).transcribe(
            _recording(),
            organization_id=ORG,
            secret_id=KEY,
            shared_key=True,
            provider="elevenlabs",
            model="scribe_v3",
            language=language,
        )
    args = client.post.call_args
    assert args.args == ("https://api.elevenlabs.io/v1/speech-to-text",)
    assert args.kwargs["headers"] == {"xi-api-key": "sk-test-key"}
    expected = {"model_id": "scribe_v3"}
    if language is not None:
        expected["language_code"] = language
    assert args.kwargs["data"] == expected
    assert args.kwargs["files"]["file"] == ("voice.ogg", b"ogg-bytes", "audio/ogg")
    assert found.text == "Cześć"
    # A final word timestamp excludes trailing silence and is not recording duration.
    assert found.audio_seconds is None


SERVER = uuid4()
_GET_VISIBLE = "app.services.transcription.service_connection_repo.get_visible"
_THE_DEFAULT = "app.services.transcription.service_connection_repo.get_speech_default"
"""Where a server inherited from the organization's default is read, choice and address together."""


def _server(**overrides: object) -> MagicMock:
    """A `speech` connection of this organization: keyless, switched on."""
    row = MagicMock(
        id=SERVER,
        organization_id=ORG,
        kind="speech",
        provider="openai_compatible",
        base_url="http://whisper:8000/v1",
        is_active=True,
        secret_id=None,
        requires_key=False,
        response_format=None,
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _streams(
    payload: object = None,
    *,
    status: int = 200,
    chunks: list[bytes] | None = None,
    headers: dict[str, str] | None = None,
):
    """An httpx client whose `stream` answers `payload` as JSON, or these raw chunks.

    `client.read` counts the chunks the transport was asked for, so a test can
    tell an answer abandoned unread from one read whole and then refused.
    """
    body = chunks if chunks is not None else [json.dumps(payload).encode()]
    read: list[bytes] = []

    async def aiter_raw():
        for chunk in body:
            read.append(chunk)
            yield chunk

    response = MagicMock()
    response.headers = httpx.Headers(headers or {})
    response.aiter_raw = aiter_raw
    response.raise_for_status = MagicMock(
        side_effect=None
        if status < 400
        else httpx.HTTPStatusError("boom", request=MagicMock(), response=MagicMock())
    )
    stream = MagicMock()
    stream.__aenter__ = AsyncMock(return_value=response)
    stream.__aexit__ = AsyncMock(return_value=False)
    client = MagicMock()
    client.stream = MagicMock(return_value=stream)
    client.post = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.read = read
    return client


SERVER_RECORDING = 8_000
"""Bytes in a recording sent to a server."""


async def _transcribe_on_server(
    client: MagicMock,
    *,
    size: int = SERVER_RECORDING,
    seconds: float | None = None,
    **overrides: object,
):
    arguments: dict[str, object] = {
        "organization_id": ORG,
        "secret_id": None,
        "shared_key": True,
        "provider": "openai_compatible",
        "model": "whisper-large-v3",
        "service_id": SERVER,
    }
    arguments.update(overrides)
    with patch("app.services.transcription.httpx.AsyncClient", return_value=client):
        return await TranscriptionService(MagicMock()).transcribe(
            Recording(
                content=b"\0" * size, filename="voice.ogg", mime_type="audio/ogg", seconds=seconds
            ),
            **arguments,
        )


class TestASelfHostedServer:
    """A pair on `openai_compatible` goes to the `speech` connection named for it."""

    async def test_a_keyless_server_is_called_at_its_address_with_no_credential(self, vault_key):
        client = _streams({"text": "dzień dobry", "duration": 2.5})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client)

        call = client.stream.call_args
        assert call.args == ("POST", "http://whisper:8000/v1/audio/transcriptions")
        assert call.kwargs["headers"] == {"Accept-Encoding": "identity"}
        assert call.kwargs["data"]["model"] == "whisper-large-v3"
        assert "response_format" not in call.kwargs["data"]
        assert found.text == "dzień dobry"
        assert found.audio_seconds == 2.5
        vault_key.assert_not_awaited()

    async def test_the_response_format_and_the_language_are_the_servers_to_receive(self):
        client = _streams({"text": "hello"})

        with patch(
            _THE_DEFAULT, new=AsyncMock(return_value=_server(response_format="verbose_json"))
        ):
            await _transcribe_on_server(client, language="pl")

        data = client.stream.call_args.kwargs["data"]
        assert data["response_format"] == "verbose_json"
        assert data["language"] == "pl"

    @pytest.mark.security
    async def test_a_keyed_server_is_sent_the_connections_key_not_the_pairs(
        self, monkeypatch, vault_key
    ):
        """The key named next to a pair is never read for a server: only the
        connection's own, opened as the connection's (not organization-wide) key."""
        stored = MagicMock(endpoints=["http://whisper:8000/v1"])
        usable = AsyncMock(return_value=stored)
        monkeypatch.setattr(OrganizationSecretService, "usable_transcription_key", usable)
        connection_key = uuid4()
        client = _streams({"text": "hello"})

        with patch(
            _THE_DEFAULT,
            new=AsyncMock(return_value=_server(requires_key=True, secret_id=connection_key)),
        ):
            await _transcribe_on_server(client, secret_id=KEY)

        assert client.stream.call_args.kwargs["headers"] == {
            "Accept-Encoding": "identity",
            "Authorization": "Bearer sk-test-key",
        }
        assert vault_key.await_args.args == (ORG, connection_key)
        assert vault_key.await_args.kwargs == {
            "provider": "openai_compatible",
            "shared": False,
            "sent_to": "http://whisper:8000/v1",
        }
        assert usable.await_args.kwargs["shared"] is False
        assert usable.await_args.kwargs["sent_to"] == "http://whisper:8000/v1"

    @pytest.mark.parametrize(
        "server",
        [
            pytest.param(None, id="not-visible"),
            pytest.param(_server(kind="ocr"), id="another-kind"),
            pytest.param(_server(provider="something_else"), id="another-provider"),
            pytest.param(_server(is_active=False), id="turned-off"),
            pytest.param(_server(requires_key=True, secret_id=None), id="key-deleted"),
            pytest.param(
                _server(requires_key=True, secret_id=uuid4(), organization_id=None),
                id="keyed-but-not-this-organizations",
            ),
        ],
    )
    async def test_a_server_that_is_not_usable_is_not_configured(self, server):
        client = _streams({"text": "never"})

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=server)),
            pytest.raises(ConfigurationError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "not_configured"
        client.stream.assert_not_called()

    async def test_no_server_named_is_not_configured(self):
        client = _streams({"text": "never"})

        with pytest.raises(ConfigurationError) as raised:
            await _transcribe_on_server(client, service_id=None)

        assert raised.value.details["reason"] == "not_configured"

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("stored", "purpose"),
        [
            pytest.param(None, "openai_compatible", id="gone"),
            pytest.param(["http://whisper:8000/v1"], "openai", id="wrong-purpose"),
            pytest.param(["http://elsewhere:8000/v1"], "openai_compatible", id="other-address"),
        ],
    )
    async def test_a_key_not_usable_at_the_servers_address_is_never_sent(
        self, monkeypatch, stored, purpose
    ):
        """A key stored for another host is not lent to this one, whoever moved it."""
        monkeypatch.setattr(OrganizationSecretService, "transcription_key", _OPENS_THE_KEY)
        connection_key = uuid4()
        row = None
        if stored is not None:
            row = _vault_row(connection_key, "sk-elsewhere-1234", stored)
            row.purpose = purpose
        client = _streams({"text": "never"})

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                _THE_DEFAULT,
                new=AsyncMock(return_value=_server(requires_key=True, secret_id=connection_key)),
            ),
            patch("app.services.organization_secret.unseal_secret") as unseal,
            pytest.raises(ConfigurationError),
        ):
            await _transcribe_on_server(client)

        unseal.assert_not_called()
        client.stream.assert_not_called()

    async def test_a_key_that_stops_opening_is_not_configured(self, monkeypatch, vault_key):
        monkeypatch.setattr(
            OrganizationSecretService,
            "usable_transcription_key",
            AsyncMock(return_value=MagicMock(endpoints=["http://whisper:8000/v1"])),
        )
        vault_key.return_value = None
        client = _streams({"text": "never"})

        with (
            patch(
                _THE_DEFAULT,
                new=AsyncMock(return_value=_server(requires_key=True, secret_id=uuid4())),
            ),
            pytest.raises(ConfigurationError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "not_configured"
        client.stream.assert_not_called()

    @pytest.mark.security
    async def test_a_key_rotated_to_another_address_after_the_check_is_never_sent(
        self, monkeypatch
    ):
        """The key is checked against the server's address, then rotated - a new value
        stored for another host - before it is opened: the row opened is the row
        checked against the address, so the rotated value is not lent to this one."""
        monkeypatch.setattr(OrganizationSecretService, "transcription_key", _OPENS_THE_KEY)
        connection_key = uuid4()
        checked = _vault_row(connection_key, "sk-checked-1234", ["http://whisper:8000/v1"])
        rotated = _vault_row(connection_key, "sk-rotated-1234", ["http://elsewhere:8000/v1"])
        client = _streams({"text": "never"})

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(side_effect=[checked, rotated]),
            ),
            patch(
                _THE_DEFAULT,
                new=AsyncMock(return_value=_server(requires_key=True, secret_id=connection_key)),
            ),
            pytest.raises(ConfigurationError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "not_configured"
        client.stream.assert_not_called()

    async def test_a_server_failure_keeps_its_text_out_of_the_answer(self):
        client = _streams({}, status=500)

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())),
            pytest.raises(ExternalServiceError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "provider_error"
        assert "whisper:8000" not in raised.value.message

    async def test_a_server_answer_over_the_cap_is_abandoned_unread(self, monkeypatch):
        """An untrusted server cannot make a worker hold an answer of any size."""
        monkeypatch.setattr("app.services.transcription.MAX_SERVER_ANSWER_BYTES", 8)
        client = _streams(chunks=[b'{"text": "past', b" the cap", b' already"}'])

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())),
            pytest.raises(ExternalServiceError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "provider_error"
        assert client.read == [b'{"text": "past']

    @pytest.mark.security
    @pytest.mark.parametrize("encoding", ["gzip", "br", "gzip, gzip", "deflate"])
    async def test_an_encoded_answer_is_refused_before_a_byte_is_read(self, encoding):
        """Decoding is what turns a few kilobytes into gigabytes inside one chunk, past
        any cap counted after it: identity is asked for, and nothing else is read."""
        bomb = gzip.compress(b'{"text": "' + b"a" * 1_000_000 + b'"}')
        client = _streams(chunks=[bomb], headers={"Content-Encoding": encoding})

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())),
            pytest.raises(ExternalServiceError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "provider_error"
        assert client.read == []

    async def test_an_answer_declared_identity_is_read(self):
        client = _streams({"text": "hello"}, headers={"Content-Encoding": "Identity"})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client)

        assert found.text == "hello"

    @pytest.mark.security
    async def test_a_server_is_never_followed_to_another_address(self):
        """A keyed server's key is stored for its own address; a redirect would carry
        the recording, and the key, somewhere else."""
        client = _streams({"text": "hello"})

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())),
            patch("app.services.transcription.httpx.AsyncClient", return_value=client) as made,
        ):
            await TranscriptionService(MagicMock()).transcribe(
                _recording(b"\0" * SERVER_RECORDING),
                organization_id=ORG,
                secret_id=None,
                shared_key=True,
                provider="openai_compatible",
                model="whisper-large-v3",
                service_id=SERVER,
            )

        assert made.call_args.kwargs["follow_redirects"] is False

    @pytest.mark.security
    @pytest.mark.parametrize("stated", [1e12, float("inf"), 2_147_484.0, 10**400])
    async def test_a_length_past_the_measured_one_is_held_to_it(self, stated):
        """The stated length feeds the usage log: an absurd one would overflow its
        column and lose the row, or bill an hour for a second of audio."""
        client = _streams({"text": "hello", "duration": stated})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, seconds=2.0)

        assert found.audio_seconds == 2.0

    @pytest.mark.security
    async def test_a_measured_length_past_a_day_is_still_held_to_a_day(self):
        """An eight-byte WebM timecode measures some 9e15 seconds: held only to that,
        a server's figure would overflow the usage log's column and lose the row."""
        client = _streams({"text": "hello", "duration": 1e12})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, seconds=1e12)

        assert found.audio_seconds == MAX_SERVER_AUDIO_SECONDS

    async def test_a_plausible_length_is_kept(self):
        client = _streams({"text": "hello", "duration": 1.5})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, seconds=2.0)

        assert found.audio_seconds == 1.5

    async def test_a_long_quiet_recording_in_few_bytes_keeps_its_length_and_its_words(self):
        """Opus spends almost nothing on silence: a minute of voice note in 24 kB,
        under the 750 bytes a second of its lowest bitrate. Its length is the
        measured one, not one guessed from its size, so neither the usage log's
        figure nor the transcript is cut short."""
        said = "w" * 1_200
        client = _streams({"text": said, "duration": 59.9})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, size=24_304, seconds=60.0)

        assert found.audio_seconds == 59.9
        assert found.text == said

    @pytest.mark.security
    @pytest.mark.parametrize("measured", [None, 0.0, -1.0, float("nan")])
    async def test_a_length_nobody_measured_is_held_to_a_day(self, measured):
        """With no measured length to hold it to, a server's figure is still not taken
        blind: never more than a day, inside the usage log's column. A measured length
        that is not a positive number is no measurement: held to it, a negative one
        would cut the transcript to nothing and a NaN would fail to round."""
        client = _streams({"text": "hello", "duration": 1e12})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, size=750, seconds=measured)

        assert found.audio_seconds == MAX_SERVER_AUDIO_SECONDS
        assert found.text == "hello"

    async def test_a_length_nobody_measured_keeps_a_plausible_figure(self):
        client = _streams({"text": "hello", "duration": 61.5})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, size=750)

        assert found.audio_seconds == 61.5

    @pytest.mark.security
    async def test_a_transcript_longer_than_the_recording_could_hold_is_cut(self):
        """A second of audio is at most 30 characters of speech, not a context window."""
        client = _streams({"text": "x" * 10_000})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client, size=750, seconds=1.0)

        assert found.text == "x" * 30

    async def test_a_server_that_keeps_sending_past_the_deadline_times_out(self, monkeypatch):
        monkeypatch.setattr("app.services.transcription.TIMEOUT_SECONDS", 0.01)

        async def trickle():
            yield b'{"text": "'
            await asyncio.sleep(1)
            yield b'never"}'

        client = _streams()
        client.stream.return_value.__aenter__.return_value.aiter_raw = trickle

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())),
            pytest.raises(ExternalServiceError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "timeout"

    @pytest.mark.security
    @pytest.mark.parametrize(
        "answer",
        [
            pytest.param(b"secret minutes of the board", id="plain-text"),
            pytest.param(b"<html>secret minutes of the board</html>", id="html"),
            pytest.param(b'"secret minutes of the board"', id="a-json-string"),
            pytest.param(b'["secret minutes of the board"]', id="a-json-list"),
            pytest.param(b"\xffsecret minutes of the board", id="not-utf-8"),
        ],
    )
    async def test_a_server_that_answers_no_json_says_to_ask_for_json(self, answer, caplog):
        """With no `response_format` set, a server whose default is `text` answers the
        transcript as plain text: the refusal names the setting to change, and
        neither it nor the log repeats an answer that may be somebody's words."""
        client = _streams(chunks=[answer])

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())),
            pytest.raises(ConfigurationError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "not_json"
        assert raised.value.details["stage"] == "engine"
        assert raised.value.message == (
            "The transcription server did not answer JSON. If it answers text by default, "
            "set the connection's response_format to json; otherwise check the connection's address."
        )
        assert "secret minutes" not in raised.value.message
        assert "secret minutes" not in str(raised.value.details)
        assert "answered no JSON" in caplog.text
        assert "secret minutes" not in caplog.text
        # A `JSONDecodeError` keeps the whole answer in its `doc`; none is chained.
        refused = raised.value.__cause__
        assert refused is not None and refused.__context__ is None
        assert "secret minutes" not in "".join(traceback.format_exception(raised.value))

    async def test_a_server_that_ignores_its_response_format_is_told_apart(self):
        """Where a format is already asked for, setting it again is not the fix."""
        client = _streams(chunks=[b"hello"])

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=_server(response_format="json"))),
            pytest.raises(ConfigurationError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "not_json"
        assert raised.value.message == (
            "The transcription server did not answer JSON for response_format json. "
            "Check that it supports that format."
        )

    async def test_a_server_transcript_is_cut_at_its_cap(self, monkeypatch):
        monkeypatch.setattr("app.services.transcription.MAX_SERVER_TEXT_CHARS", 5)
        client = _streams({"text": "abcdefghij"})

        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await _transcribe_on_server(client)

        assert found.text == "abcde"


@pytest.mark.parametrize(
    "payload", [{"duration": 10**400}, {"usage": {"type": "duration", "seconds": 10**400}}]
)
def test_a_length_too_large_for_a_float_is_infinite_not_an_overflow(payload):
    """A vendor's answer goes to the usage log unbounded: infinite reads there as unmeasured."""
    assert audio_seconds_of(payload) == float("inf")


class TestWhetherAServerIsUsable:
    async def test_a_usable_server_counts_as_a_key(self):
        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server())):
            found = await TranscriptionService(MagicMock()).has_key(
                ORG,
                provider="openai_compatible",
                secret_id=None,
                shared_key=True,
                service_id=SERVER,
            )

        assert found is True

    async def test_a_server_turned_off_does_not(self):
        with patch(_THE_DEFAULT, new=AsyncMock(return_value=_server(is_active=False))):
            found = await TranscriptionService(MagicMock()).has_key(
                ORG,
                provider="openai_compatible",
                secret_id=KEY,
                shared_key=True,
                service_id=SERVER,
            )

        assert found is False


class TestTheOrganizationsDefaultServer:
    """A server inherited from the default is sent to only while the default names it."""

    @pytest.mark.security
    async def test_a_default_moved_away_before_the_recording_is_sent_is_not_configured(self):
        """The recording resolved to the default before the connection moved: the move
        unnamed it, and the connection at its new address is not sent a byte."""
        moved = _server(base_url="http://elsewhere:8000/v1")
        client = _streams({"text": "never"})

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=None)) as default,
            patch(_GET_VISIBLE, new=AsyncMock(return_value=moved)) as visible,
            pytest.raises(ConfigurationError) as raised,
        ):
            await _transcribe_on_server(client)

        assert raised.value.details["reason"] == "not_configured"
        assert default.await_args.args[1] == SERVER
        assert default.await_args.kwargs == {"organization_id": ORG}
        visible.assert_not_awaited()
        client.stream.assert_not_called()

    async def test_readiness_asks_the_default_too(self):
        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=None)),
            patch(_GET_VISIBLE, new=AsyncMock(return_value=_server())) as visible,
        ):
            found = await TranscriptionService(MagicMock()).has_key(
                ORG,
                provider="openai_compatible",
                secret_id=None,
                shared_key=True,
                service_id=SERVER,
            )

        assert found is False
        visible.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("requires_key", "usable"), [(False, True), (True, False)], ids=["keyless", "keyed"]
    )
    async def test_a_server_named_on_no_authority_over_a_key_is_used_only_keyless(
        self, monkeypatch, requires_key: bool, usable: bool
    ):
        """Named by a caller without `connections:view`: the row read now decides,
        and one that has been given a key is not that caller's to spend."""
        monkeypatch.setattr(
            OrganizationSecretService,
            "usable_transcription_key",
            AsyncMock(return_value=MagicMock(endpoints=["http://whisper:8000/v1"])),
        )
        row = _server(requires_key=requires_key, secret_id=uuid4() if requires_key else None)

        with patch(_GET_VISIBLE, new=AsyncMock(return_value=row)):
            found = await TranscriptionService(MagicMock()).usable_server(
                ORG, SERVER, provider="openai_compatible", named=True, keyless=True
            )

        assert (found is row) is usable

    async def test_a_server_the_caller_named_is_read_as_named_not_as_the_default(self):
        """The ML API's `service_id` is the caller's own choice of a visible connection."""
        client = _streams({"text": "hello"})

        with (
            patch(_THE_DEFAULT, new=AsyncMock(return_value=None)) as default,
            patch(_GET_VISIBLE, new=AsyncMock(return_value=_server())) as visible,
        ):
            found = await _transcribe_on_server(client, server_named=True)

        assert found.text == "hello"
        assert visible.await_args.kwargs == {"organization_id": ORG}
        default.assert_not_awaited()
