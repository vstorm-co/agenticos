"""Which providers are offered for transcription, and which are dropped.

The catalog is a file, and a file can be wrong. Every test here is about an entry
that must *not* reach a picker: a picker entry that fails when somebody sends a
voice note is worse than one that is absent, because the person who chose it is
not the person waiting for an answer.
"""

from dataclasses import replace

import pytest

from app.core import secret_purposes
from app.core.secret_kinds import SecretKind
from app.services import speech_to_text


class TestWhatTheCatalogOffers:
    def test_every_offered_provider_is_one_the_platform_knows(self):
        for entry in speech_to_text.providers():
            assert secret_purposes.get(entry.provider) is not None

    def test_every_offered_provider_takes_a_plain_api_key(self):
        """The client sends one `Authorization: Bearer`, so a provider wanting a
        service account or an AWS pair would fail on its first call."""
        for entry in speech_to_text.providers():
            purpose = secret_purposes.get(entry.provider)
            assert purpose is not None and purpose.kind is SecretKind.API_KEY

    def test_every_offered_vendor_has_an_address_and_a_model(self):
        for entry in speech_to_text.providers():
            if entry.via_connection:
                continue
            assert entry.base_url is not None and entry.base_url.startswith("https://")
            assert entry.models

    def test_model_ids_are_unique_within_a_provider(self):
        for entry in speech_to_text.providers():
            ids = [model.id for model in entry.models]
            assert len(ids) == len(set(ids))

    def test_each_model_says_when_to_reach_for_it(self):
        """The description is what a picker renders under the name; an empty one
        makes the entry a name somebody has to guess about."""
        for entry in speech_to_text.providers():
            for model in entry.models:
                assert model.name
                assert len(model.description) > 20


class TestWhatIsDropped:
    def test_an_entry_naming_an_unknown_provider(self, monkeypatch):
        unknown = replace(speech_to_text.CATALOG[0], provider="not-a-provider")
        monkeypatch.setattr(speech_to_text, "CATALOG", (unknown,))

        assert speech_to_text.providers() == ()

    def test_an_entry_with_no_models(self, monkeypatch):
        empty = replace(speech_to_text.CATALOG[0], models=())
        monkeypatch.setattr(speech_to_text, "CATALOG", (empty,))

        assert speech_to_text.providers() == ()

    def test_an_entry_whose_api_shape_has_no_client(self, monkeypatch):
        """The field is what says how to call it, so an unimplemented shape is a
        dropped entry rather than a call nobody wrote."""
        future = replace(speech_to_text.CATALOG[0], api="realtime")
        monkeypatch.setattr(speech_to_text, "CATALOG", (future,))

        assert speech_to_text.providers() == ()

    def test_an_entry_whose_credential_is_not_a_key(self, monkeypatch):
        """Bedrock and Vertex can be model providers here and cannot be reached
        with a bearer token."""
        needs_more = replace(speech_to_text.CATALOG[0], provider="bedrock")
        monkeypatch.setattr(speech_to_text, "CATALOG", (needs_more,))

        assert speech_to_text.providers() == ()


class TestChoosingOne:
    def test_a_catalogued_model_is_offered(self):
        provider = speech_to_text.providers()[0]

        assert speech_to_text.is_offered(provider.provider, provider.models[0].id)

    def test_a_model_the_catalog_does_not_list_is_not(self):
        """Refused at the form rather than when somebody sends a voice note."""
        provider = speech_to_text.providers()[0]

        assert not speech_to_text.is_offered(provider.provider, "whisper-tiny-imaginary")

    def test_a_provider_that_cannot_transcribe_is_not(self):
        assert not speech_to_text.is_offered("anthropic", "whisper-1")

    def test_the_default_follows_the_catalog_rather_than_a_constant(self):
        """So moving the file's first entry moves the default, instead of leaving
        an id repeated in two places that have to change together."""
        first = speech_to_text.providers()[0]

        assert speech_to_text.default_choice() == (first.provider, first.models[0].id)

    def test_there_is_no_default_when_nothing_is_offered(self, monkeypatch):
        """Not an error and not a guess: a build whose providers all want service
        accounts offers no transcription, and the caller has to say so."""
        monkeypatch.setattr(speech_to_text, "CATALOG", ())

        assert speech_to_text.default_choice() is None

    def test_by_provider_answers_none_rather_than_raising(self):
        assert speech_to_text.by_provider("anthropic") is None


@pytest.mark.parametrize("provider", ["openai", "groq", "mistral", "elevenlabs"])
def test_the_providers_this_shipped_with_stay_offered(provider: str):
    """A regression guard on the file, not a restatement of it: these three are
    what the feature was built and documented against, so losing one to a typo or
    a provider rename should fail here rather than in somebody's chat."""
    assert speech_to_text.by_provider(provider) is not None


class TestDictationSettings:
    def test_the_language_list_is_two_letter_codes_and_includes_the_console_locales(self):
        """Every code is what a provider's `language` field takes, and the
        console's own languages are among them."""
        assert all(
            len(code) == 2 and code.isalpha() and code.islower()
            for code in speech_to_text.LANGUAGES
        )
        assert {"en", "pl", "de", "es"} <= set(speech_to_text.LANGUAGES)


class TestTheCatalogRoute:
    @pytest.mark.anyio
    async def test_the_catalog_route_lists_the_languages_a_recording_may_be_pinned_to(self):
        """The Voice card's language select reads this rather than a copy of it."""
        from app.api.routes.v1.model_providers import list_speech_to_text_models

        result = await list_speech_to_text_models()

        assert result.languages == list(speech_to_text.LANGUAGES)
        assert "pl" in result.languages

    @pytest.mark.anyio
    async def test_the_catalog_says_nothing_about_keys(self):
        """Which keys a provider has is the key picker's to say, from the vault
        keys the person choosing may name - never a guess made here (#1797)."""
        from app.api.routes.v1.model_providers import list_speech_to_text_models

        result = await list_speech_to_text_models()

        assert all("credentialed" not in item.model_dump() for item in result.items)


@pytest.mark.parametrize(
    ("provider", "recorded_as"),
    [("mistral", "wav"), ("openai", "webm"), ("groq", "webm"), (None, "webm"), ("nobody", "webm")],
)
def test_the_recording_format_is_the_catalogs_to_say(provider: str | None, recorded_as: str):
    """One answer for the composer, the hosted page and the widget alike (#1797):
    Mistral documents WAV and never WebM or Opus. A provider that does not resolve
    gets a format a browser can make - its recording is refused anyway."""
    assert speech_to_text.recording_format(provider) == recorded_as


def test_elevenlabs_is_a_voice_service_without_becoming_a_chat_provider():
    from app.agents.model_resolver import PROVIDERS

    offered = speech_to_text.by_provider("elevenlabs")
    assert offered is not None
    assert offered.api == "elevenlabs"
    assert {model.id for model in offered.models} == {"scribe_v3", "scribe_v2", "scribe_v2_medical"}
    assert "elevenlabs" not in PROVIDERS


class TestAServerReachedThroughAConnection:
    """`openai_compatible`: a self-hosted server behind OpenAI's transcription route.

    It has no address and no models of its own - the `speech` service connection
    holds the address, and the model is whatever the server answers to - so every
    rule that reads the catalog has to treat it as what it is rather than as a
    vendor with an empty list.
    """

    def test_it_is_offered_with_no_address_and_no_models(self):
        entry = speech_to_text.by_provider("openai_compatible")

        assert entry is not None
        assert entry.via_connection
        assert entry.base_url is None
        assert entry.models == ()
        assert speech_to_text.via_connection("openai_compatible")

    def test_any_model_name_the_server_knows_is_offered(self):
        assert speech_to_text.is_offered("openai_compatible", "Systran/faster-whisper-large-v3")

    def test_a_blank_model_name_is_not(self):
        assert not speech_to_text.is_offered("openai_compatible", "  ")

    @pytest.mark.parametrize("provider", ["openai", "anthropic", None])
    def test_a_vendor_or_nothing_is_not_reached_through_a_connection(self, provider):
        assert not speech_to_text.via_connection(provider)

    def test_it_is_never_the_default(self, monkeypatch):
        """It has no model to start on and no server until one is chosen."""
        server = speech_to_text.CATALOG[-1]
        assert server.via_connection
        monkeypatch.setattr(speech_to_text, "CATALOG", (server,))

        assert speech_to_text.default_choice() is None

    def test_a_server_entry_with_an_address_is_dropped(self, monkeypatch):
        """An address in the file would compete with the connection's; the data is wrong."""
        wrong = replace(speech_to_text.CATALOG[-1], base_url="https://example.com/v1")
        monkeypatch.setattr(speech_to_text, "CATALOG", (wrong,))

        assert speech_to_text.providers() == ()

    def test_a_vendor_entry_without_an_address_is_dropped(self, monkeypatch):
        nowhere = replace(speech_to_text.CATALOG[0], base_url=None)
        monkeypatch.setattr(speech_to_text, "CATALOG", (nowhere,))

        assert speech_to_text.providers() == ()

    @pytest.mark.anyio
    async def test_the_vendor_route_leaves_it_out(self):
        """The picker of vendors and keys has nothing to show for it: its servers are
        service connections, named by id."""
        from app.api.routes.v1.model_providers import list_speech_to_text_models

        result = await list_speech_to_text_models()

        assert "openai_compatible" not in {item.provider for item in result.items}
        assert result.total == len(result.items)


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("w" * 256, id="longer-than-its-column"),
        pytest.param("whisper\x00large", id="nul"),
        pytest.param("whisper\nlarge", id="control-character"),
    ],
)
def test_a_server_model_name_that_is_not_plain_short_text_is_not_offered(name: str):
    """Nothing catalogued bounds it, and it lands on every usage row."""
    assert not speech_to_text.is_offered("openai_compatible", name)


def test_a_server_model_name_at_the_column_width_is_offered():
    assert speech_to_text.is_offered("openai_compatible", "w" * 255)
