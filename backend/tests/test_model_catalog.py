"""Which models a provider offers, and what happens when it will not say.

The field this fills is free text and always will be - providers ship models
faster than any list here is refreshed. So the only thing worth guarding is that
the suggestions are *right when they exist* and *absent rather than wrong when
they do not*: a dropdown of ids the provider does not serve is worse than an
empty one, because each is a run that fails with an authentication-shaped error.
"""

import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import httpx2
import pytest

from app.agents.model_resolver import PROVIDERS
from app.clients.github_copilot import CopilotAccountClient
from app.core.secret_kinds import SecretKind
from app.services import model_catalog
from app.services.image_models import CATALOG as IMAGE_CATALOG
from app.services.model_catalog import CURATED, LISTINGS, curated_models, models_for

MODULE = "app.services.model_catalog"


@pytest.fixture(autouse=True)
def _empty_cache():
    model_catalog._cache.clear()
    model_catalog._listing_client = None
    model_catalog._listing_loop = None
    yield
    model_catalog._cache.clear()
    model_catalog._listing_client = None
    model_catalog._listing_loop = None


def _responds(payload: object) -> MagicMock:
    """An `httpx.AsyncClient` whose one GET answers with this body."""
    response = MagicMock(json=MagicMock(return_value=payload), raise_for_status=MagicMock())
    client = MagicMock(get=AsyncMock(return_value=response))
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


class TestReadingAListing:
    @pytest.mark.anyio
    async def test_openrouter_is_read_without_a_key(self):
        """Its listing is public, which is why it is the one provider a
        deployment can offer suggestions for before anybody has stored anything."""
        payload = {
            "data": [
                {
                    "id": "anthropic/claude-opus-5",
                    "name": "Claude Opus 5",
                    "context_length": 1000000,
                }
            ]
        }
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds(payload)):
            models, source = await models_for("openrouter")

        assert source == "live"
        assert models[0].id == "anthropic/claude-opus-5"
        assert models[0].context_length == 1000000

    @pytest.mark.anyio
    async def test_a_prefix_the_provider_adds_is_stripped(self):
        """Gemini answers `models/gemini-3.6-flash` and expects the bare id back;
        sending what it listed is a 404 from the model endpoint."""
        payload = {"models": [{"name": "models/gemini-3.6-flash", "displayName": "Flash"}]}
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds(payload)):
            models, _ = await models_for("google", api_key="k")

        assert models[0].id == "gemini-3.6-flash"

    @pytest.mark.anyio
    async def test_a_listing_that_is_a_bare_array_is_read(self):
        """Together answers with the array itself rather than wrapping it."""
        payload = [{"id": "moonshotai/Kimi-K3", "display_name": "Kimi K3"}]
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds(payload)):
            models, source = await models_for("together", api_key="k")

        assert source == "live"
        assert models[0].name == "Kimi K3"

    @pytest.mark.anyio
    async def test_a_row_with_no_id_is_skipped_rather_than_failing_the_list(self):
        """One malformed row must not cost the other three hundred."""
        payload = {"data": [{"name": "no id here"}, {"id": "openai/gpt-5.6-sol"}]}
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds(payload)):
            models, _ = await models_for("openrouter")

        assert [entry.id for entry in models] == ["openai/gpt-5.6-sol"]

    @pytest.mark.anyio
    async def test_a_model_with_no_display_name_shows_its_id(self):
        """OpenAI's listing is `id` and nothing else."""
        payload = {"data": [{"id": "gpt-5.6-sol"}]}
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds(payload)):
            models, _ = await models_for("openai", api_key="k")

        assert models[0].name == "gpt-5.6-sol"


class TestWhenTheProviderWillNotSay:
    @pytest.mark.anyio
    async def test_no_key_means_the_curated_list_rather_than_a_call(self):
        """Every listing but OpenRouter's needs one, and an organization that has
        not stored a key yet is exactly who is looking at this form."""
        with patch(f"{MODULE}.httpx.AsyncClient") as client:
            models, source = await models_for("anthropic")

        assert source == "curated"
        assert client.call_count == 0
        assert any(entry.id == "claude-opus-5" for entry in models)

    @pytest.mark.anyio
    async def test_a_failed_call_falls_back_instead_of_raising(self):
        """This fills a dropdown. A 502 in a dropdown is the worst of the three
        possible outcomes - worse than stale, and worse than empty."""
        client = _responds({})
        client.get = AsyncMock(side_effect=httpx.ConnectError("no route"))
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=client):
            models, source = await models_for("openrouter")

        assert source == "curated"
        assert models == list(curated_models("openrouter"))

    @pytest.mark.anyio
    async def test_an_empty_listing_is_treated_as_no_answer(self):
        """A provider answering `[]` leaves the field with nothing to suggest,
        and the curated list is a better nothing."""
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds({"data": []})):
            models, source = await models_for("openrouter")

        assert source == "curated"
        assert models

    @pytest.mark.anyio
    async def test_a_failed_call_with_nothing_curated_is_unlisted_too(self):
        """Four paths reach the fallback - no listing, no key, a failed call, an
        empty answer - and they have to agree. `mistral` publishes a listing and
        has no curated entry, so a transient failure used to answer `curated`
        about a shortlist that does not exist (#923)."""
        client = _responds({})
        client.get = AsyncMock(side_effect=httpx.ConnectError("no route"))
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=client):
            models, source = await models_for("mistral", api_key="k")

        assert (models, source) == ([], "unlisted")

    @pytest.mark.anyio
    async def test_an_empty_answer_with_nothing_curated_is_unlisted_as_well(self):
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=_responds({"data": []})):
            models, source = await models_for("mistral", api_key="k")

        assert (models, source) == ([], "unlisted")

    @pytest.mark.anyio
    async def test_a_provider_with_no_listing_and_no_curation_says_it_is_unlisted(self):
        """Not an error: the field is free text, and a self-hosted endpoint
        nobody has a list for is the case it was built for.

        `unlisted` rather than `curated`, because seven providers land here and
        `curated` about an empty list claims a shortlist that does not exist
        (#923). It is the difference between "the provider could not be asked"
        and "this platform cannot enumerate this one at all"."""
        models, source = await models_for("some-self-hosted-thing")

        assert (models, source) == ([], "unlisted")


class TestCaching:
    @pytest.mark.anyio
    async def test_a_second_ask_does_not_call_the_provider_again(self):
        """These lists move on the order of weeks; a call per form open is a
        call per keystroke away from being a call per keystroke."""
        client = _responds({"data": [{"id": "openai/gpt-5.6-sol"}]})
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=client):
            await models_for("openrouter")
            await models_for("openrouter")

        assert client.get.await_count == 1

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_authenticated_catalogs_are_isolated_without_caching_plaintext_keys(self):
        client = _responds({"data": [{"id": "gpt-5.6-sol"}]})
        with patch(f"{MODULE}.httpx.AsyncClient", return_value=client):
            await models_for("openai", api_key="first-secret-token")
            await models_for("openai", api_key="second-secret-token")
            await models_for("openai", api_key="first-secret-token")

        assert client.get.await_count == 2
        assert len(model_catalog._cache) == 2
        assert all("secret-token" not in key for key in model_catalog._cache)
        # A leaked partition key must not be a stable verifier for guessed keys.
        import hashlib

        assert all(
            hashlib.sha256(secret.encode()).hexdigest() not in key
            for secret in ("first-secret-token", "second-secret-token")
            for key in model_catalog._cache
        )


class TestTheCuratedList:
    def test_every_curated_provider_is_one_this_platform_can_run(self):
        """A curated id for a provider the resolver cannot build is a suggestion
        that cannot be acted on."""
        from app.agents.model_resolver import PROVIDERS

        assert set(CURATED) <= set(PROVIDERS)

    def test_every_listed_provider_is_one_this_platform_can_run(self):
        from app.agents.model_resolver import PROVIDERS

        assert set(LISTINGS) <= set(PROVIDERS)

    def test_openrouter_ids_are_namespaced_and_the_others_are_not(self):
        """The one rule this platform enforces on a model id, kept true of the
        suggestions it makes - otherwise the form refuses its own dropdown."""
        assert all("/" in entry.id for entry in CURATED["openrouter"])
        assert all("/" not in entry.id for entry in CURATED["anthropic"])


class TestCuratedFallbacksAreData:
    """The suggestions are a catalog file, and the numbers are the library's.

    Both halves were a Python literal with hand-typed context lengths, and both
    rotted the way hand-typed data does: `gemini-3.6-flash` was written as
    1,048,576 here and 1,000,000 by `genai-prices`, and the same model appeared
    twice under two providers with two different figures.
    """

    def test_every_curated_id_is_one_the_price_snapshot_knows(self):
        # This is what the library is for here. A typo or a model the provider has
        # retired fails the build, rather than shipping a dropdown whose value the
        # provider answers 404 to.
        from app.services.model_catalog import CURATED, priced_model

        unknown = [
            f"{provider}:{entry.id}"
            for provider, models in CURATED.items()
            for entry in models
            if priced_model(provider, entry.id) is None
        ]

        # Verified through the Codex app-server model list. Subscription access
        # can precede the public pricing snapshot, so these show no context size.
        verified_codex_models = {"openai_codex:gpt-6.2-sol", "openai_codex:gpt-6.2-astra"}
        assert set(unknown) <= verified_codex_models

    def test_a_model_the_snapshot_knows_without_a_window_is_not_a_failure(self):
        # Two of the curated ids are exactly this today - `gemini-3.1-pro-preview`
        # and `llama-3.3-70b-versatile`. "Known but unpriced" is not "unknown", and
        # a null window is what the capability resolves for itself.
        from app.services.model_catalog import context_window, priced_model

        assert priced_model("google", "gemini-3.1-pro-preview") is not None
        assert context_window("google", "gemini-3.1-pro-preview") is None

    def test_a_window_comes_from_the_snapshot_rather_than_from_this_repo(self):
        from app.services.model_catalog import curated_models

        windows = {model.id: model.context_length for model in curated_models("anthropic")}

        assert windows["claude-opus-5"] == 1_000_000
        assert windows["claude-haiku-4-5"] == 200_000

    def test_an_openrouter_id_takes_its_window_from_the_provider_it_names(self):
        # An OpenRouter id is `<provider>/<model>`, and the snapshot prices those
        # rows under the provider rather than under the namespaced spelling.
        from app.services.model_catalog import context_window

        assert context_window("openrouter", "anthropic/claude-opus-5") == 1_000_000

    def test_a_provider_the_snapshot_spells_differently_still_resolves(self):
        # It writes `x-ai`; the platform writes `xai`.
        from app.services.model_catalog import context_window

        assert context_window("xai", "grok-4.5") == 500_000

    def test_a_model_nothing_prices_reads_as_not_recorded(self):
        from app.services.model_catalog import context_window

        assert context_window("anthropic", "claude-imaginary-9") is None
        assert context_window("not-a-provider", "whatever") is None

    def test_the_fallback_carries_no_numbers_of_its_own(self):
        # A `FallbackModel` is an id and a name. Adding a context length back would
        # be adding the field that went stale.
        from app.services.model_catalog import FallbackModel

        assert set(FallbackModel.__dataclass_fields__) == {"id", "name"}

    def test_every_keyed_listing_says_how_to_authenticate(self):
        from app.services.model_catalog import LISTINGS

        for name, spec in LISTINGS.items():
            if spec.auth_header is not None:
                assert "{key}" in spec.auth_template, name

    def test_the_listing_whose_body_is_the_array_survived_the_move_to_json(self):
        # Together answers with the array as the whole body, which `array_path: ""`
        # says - and an empty string is exactly what a generator writing this file
        # is tempted to drop.
        from app.services.model_catalog import LISTINGS

        assert LISTINGS["together"].array_path == ""


def _documented_ids() -> list[str]:
    """Every id in the three `| Provider | id | ...` tables, in page order.

    Read off the second cell of every row under one of those headers, so a row
    added or removed is the thing being compared - and prose elsewhere on the
    page is not.

    A **list**, not a set: a provider documented twice is a row somebody added
    without noticing the one already there, and the tables' own claim is one row
    each. Collapsing to a set answers "is it mentioned" and lets the duplicate
    through every comparison below.
    """
    page = (Path(__file__).resolve().parents[2] / "docs" / "models.md").read_text()
    ids: list[str] = []
    in_table = False
    for line in page.splitlines():
        if line.startswith("| Provider | id |"):
            in_table = True
            continue
        if in_table and not line.startswith("|"):
            in_table = False
        if not in_table or line.startswith("|---"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) > 1 and cells[1].startswith("`"):
            ids.append(cells[1].strip("`"))
    return ids


def _takes_an_endpoint(cell: str) -> bool:
    """A Custom URL cell offers the field: ✓ where it is optional, "required" where
    the provider cannot be reached without it (Ollama, a LiteLLM proxy)."""
    return "✓" in cell or cell.startswith("required")


def _documented_rows() -> dict[str, dict[str, str]]:
    """The four-column provider rows, by id.

    The hosted and self-hosted tables. The third one - the providers whose
    credential is genuinely not an API key - has three columns and describes its
    credential in prose, so there is nothing there to compare a *field* against;
    which table it is in is the assertion instead, in
    :func:`_providers_documented_as_not_api_key`.
    """
    page = (Path(__file__).resolve().parents[2] / "docs" / "models.md").read_text()
    rows: dict[str, dict[str, str]] = {}
    in_table = False
    for line in page.splitlines():
        if line.startswith("| Provider | id | Credential | Custom URL |"):
            in_table = True
            continue
        if in_table and not line.startswith("|"):
            in_table = False
        if not in_table or line.startswith("|---"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 4 and cells[1].startswith("`"):
            rows[cells[1].strip("`")] = {"credential": cells[2], "custom_url": cells[3]}
    return rows


def _providers_documented_as_not_api_key() -> set[str]:
    """The ids under "When the credential is not an API key".

    Which of the three tables a provider sits in is itself a claim about its
    credential shape - the heading says so - and it is the only claim those
    three rows make that a field can be compared against. Before this they were
    the three providers with the most involved credentials and the three outside
    the guard entirely (#1252).
    """
    page = (Path(__file__).resolve().parents[2] / "docs" / "models.md").read_text()
    section = page.split("### When the credential is not an API key", 1)
    if len(section) == 1:
        return set()
    ids: set[str] = set()
    for line in section[1].splitlines():
        if not line.startswith("|"):
            if ids:
                break
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 3 and cells[1].startswith("`"):
            ids.add(cells[1].strip("`"))
    return ids


class TestOneAnswerPerQuestion:
    """Which list answers what, and that the derived copies still agree (#923).

    "What models and providers exist" is answered in six places. `PROVIDERS` is
    the one the platform runs on - it holds the part `infer_provider_class`
    cannot know, the credential shape - and every other list is derived from it:
    the listings, the curated shortlist, the image catalog, and the tables in
    `docs/models.md`. A derived copy that drifts fails nothing at run time; it
    shows a picker for a provider that does not exist, or leaves out one that
    does, which is how the tool catalog rendered two tools as raw JSON for five
    weeks (#144).
    """

    def test_every_listing_names_a_provider_the_platform_has(self):
        assert [provider for provider in LISTINGS if provider not in PROVIDERS] == []

    def test_every_curated_entry_names_a_provider_the_platform_has(self):
        assert [provider for provider in CURATED if provider not in PROVIDERS] == []

    def test_every_image_provider_names_one_too(self):
        # A third vocabulary - `image_models.json` carries its own `provider` and
        # `prefix` pair - and the crossing is a lookup that answers `None` for a
        # provider spelled differently.
        assert [entry.provider for entry in IMAGE_CATALOG if entry.provider not in PROVIDERS] == []

    def test_every_image_prefix_belongs_to_the_provider_it_is_paired_with(self):
        """The pair, not each half.

        The prefix is deliberately not always the provider's own - the image
        path wants OpenAI's Responses API where the chat path wants Chat
        Completions - so it cannot simply be compared. What must hold is that it
        is *rooted* in the provider: `google` paired with `openai-responses`
        passes an id check and a `draws_images` check, and then builds an OpenAI
        model while the capability hands it Google's credential.
        """
        mismatched = [
            (entry.provider, entry.prefix)
            for entry in IMAGE_CATALOG
            if entry.prefix.split("-")[0] != entry.provider
            and entry.prefix != PROVIDERS[entry.provider].prefix
        ]

        assert mismatched == []

    def test_the_documented_provider_table_is_the_provider_table(self):
        """`docs/models.md` is a hand-written copy of `PROVIDERS`, and the repo's
        rule is one copy on purpose. Until it is generated, this is what makes
        adding the twenty-eighth provider a change that fails until the page
        knows about it.

        The **id column of the tables**, not a search of the page for the token:
        a search passes on a removed provider whose row is still there, and on
        an id the prose happens to mention for another reason - the page names
        one it deliberately does not support. Two directions, one comparison -
        and sorted sequences rather than sets, so a provider documented twice
        fails here too.
        """
        assert sorted(_documented_ids()) == sorted(PROVIDERS)

    def test_the_page_says_which_providers_take_an_endpoint(self):
        """`PROVIDERS` is authoritative for the *credential shape*, and the two
        four-column tables copy it - so a `base_url_param` added or removed
        without touching the row leaves somebody looking for an Endpoint field
        that is not there, or not looking for one that is."""
        wrong = [
            provider
            for provider, row in _documented_rows().items()
            if _takes_an_endpoint(row["custom_url"]) is not PROVIDERS[provider].supports_base_url
        ]

        assert wrong == []

    def test_the_page_names_the_endpoint_parameter_the_sdk_wants(self):
        """Only where it differs from `base_url`, which is what the rows do:
        xAI calls it `api_host` and LiteLLM `api_base`, and a profile carrying
        the wrong one is a setting somebody spends an afternoon on."""
        wrong = [
            provider
            for provider, row in _documented_rows().items()
            if "`" in row["custom_url"]
            and row["custom_url"].split("`")[1] != PROVIDERS[provider].base_url_param
        ]

        assert wrong == []

    def test_the_three_tables_partition_the_providers(self):
        """Each provider is documented once, and the guard reaches all of them.

        `_documented_rows` covers the two four-column tables; without this the
        Azure, Bedrock and Vertex rows were in no assertion but the id one -
        the three most involved credential shapes, outside the check (#1252).
        """
        four_column = _documented_rows()
        three_column = _providers_documented_as_not_api_key()

        assert set(four_column) & three_column == set()
        assert set(four_column) | three_column == set(PROVIDERS)
        # Both helpers key on the id, so a row duplicated inside one table
        # collapses and the two comparisons above still pass. The count is what
        # notices; `sorted(_documented_ids())` above is what names it.
        assert len(four_column) + len(three_column) == len(_documented_ids())

    def test_which_table_a_provider_is_in_matches_its_credential(self):
        """The heading is the claim: a provider under "When the credential is not
        an API key" must not take one, and one in the other two must. Moving a row
        between tables without changing `secret_kind` - or the reverse - is the
        drift this catches."""
        misfiled = [
            provider
            for provider in PROVIDERS
            if (PROVIDERS[provider].secret_kind is SecretKind.API_KEY)
            is (provider in _providers_documented_as_not_api_key())
        ]

        assert misfiled == []

    def test_the_page_says_which_providers_need_no_key(self):
        """`keyless` decides whether the key field may be left empty, and the
        Credential cell is where a reader learns that."""
        wrong = [
            provider
            for provider, row in _documented_rows().items()
            if ("none" in row["credential"]) is not PROVIDERS[provider].keyless
        ]

        assert wrong == []


class TestTheSharedClientAndTheLoopItBelongsTo:
    """One process, several event loops, one client (#1263).

    An `AsyncClient` holds connections bound to the loop that opened them, so
    one built by a request and reused by a flow - or closed at shutdown from a
    different loop - raises `RuntimeError: Event loop is closed` instead of
    answering. It surfaced as the lifespan's drain failing after an unrelated
    test had warmed the client on its own loop; in production it is a listing
    that stops working for as long as the process lives.
    """

    def test_a_second_loop_gets_a_client_of_its_own(self):
        first: list[object] = []

        async def warm() -> None:
            first.append(model_catalog._client())

        asyncio.run(warm())
        second: list[object] = []

        async def warm_again() -> None:
            second.append(model_catalog._client())

        asyncio.run(warm_again())

        assert first[0] is not second[0]

    def test_one_loop_keeps_the_client_it_built(self):
        """The pool is the point: rebuilding per call is what #1263 removed."""

        async def twice() -> tuple[object, object]:
            return model_catalog._client(), model_catalog._client()

        one, two = asyncio.run(twice())

        assert one is two

    def test_closing_from_another_loop_drops_it_rather_than_raising(self):
        """The client's loop is gone, so there is nothing left to release -
        and raising here would take the application's shutdown with it."""

        async def warm() -> None:
            model_catalog._client()

        asyncio.run(warm())

        asyncio.run(model_catalog.close_listing_client())

        assert model_catalog._listing_client is None


@pytest.mark.anyio
async def test_openrouter_custom_catalog_is_isolated_and_never_falls_back_to_global():
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "regional.example":
            raise httpx.ConnectError("regional unavailable")
        model = "vendor/eu" if request.url.host == "eu.openrouter.ai" else "vendor/global"
        return httpx.Response(200, json={"data": [{"id": model}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            global_models, _ = await models_for("openrouter")
            eu_models, source = await models_for(
                "openrouter", base_url="https://eu.openrouter.ai/api/v1/"
            )
            assert [model.id for model in eu_models] == ["vendor/eu"]
            assert source == "live"
            assert str(requests[-1].url) == "https://eu.openrouter.ai/api/v1/models"
            assert "Authorization" not in requests[-1].headers
            cached, _ = await models_for("openrouter")
            assert cached == global_models
            failed, source = await models_for(
                "openrouter", base_url="https://regional.example/api/v1"
            )
            assert failed == [] and source == "unlisted"


@pytest.mark.anyio
async def test_a_stav_catalog_is_read_at_its_endpoint_with_the_key():
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "mistralai/mistral-small-4",
                        "name": "Mistral Small 4",
                        "context_length": 128000,
                        "architecture": {"output_modalities": ["text"]},
                        "stav_surfaces": ["chat", "messages", "responses"],
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for(
                "stav", api_key="sk_stav_test", base_url="https://staging-api.stav.ai/v1/"
            )
    assert source == "live"
    assert str(requests[-1].url) == "https://staging-api.stav.ai/v1/models"
    assert requests[-1].headers["Authorization"] == "Bearer sk_stav_test"
    assert [(m.id, m.name, m.context_length) for m in models] == [
        ("mistralai/mistral-small-4", "Mistral Small 4", 128000)
    ]
    assert models[0].surfaces == ("chat", "messages", "responses")


@pytest.mark.anyio
async def test_a_stav_listing_is_narrowed_to_the_profiles_region():
    """The listing asks with the header the runs send, so an EU only profile is
    offered only the models a run there may use - not one refused with 403."""
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        region = request.headers.get("X-Stav-Runs-In")
        model = f"vendor/{region}" if region else "vendor/everywhere"
        return httpx.Response(200, json={"data": [{"id": model}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            eu, source = await models_for("stav", api_key="sk_stav_test", region="eu")
            assert source == "live"
            assert requests[-1].headers["X-Stav-Runs-In"] == "eu"
            everywhere, _ = await models_for("stav", api_key="sk_stav_test", region="global")
            assert "X-Stav-Runs-In" not in requests[-1].headers
            eea, _ = await models_for("stav", api_key="sk_stav_test", region="eea")
            # Each region is cached apart: asking again reads the cache, not the other list.
            cached_eu, _ = await models_for("stav", api_key="sk_stav_test", region="eu")
    assert [m.id for m in eu] == ["vendor/eu"] == [m.id for m in cached_eu]
    assert [m.id for m in eea] == ["vendor/eea"]
    assert [m.id for m in everywhere] == ["vendor/everywhere"]
    assert len(requests) == 3


@pytest.mark.anyio
async def test_a_regional_stav_listing_never_falls_back_to_the_global_curated_list():
    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with (
            patch(f"{MODULE}._client", return_value=client),
            patch(f"{MODULE}.curated_models", return_value=(MagicMock(id="vendor/us-only"),)),
        ):
            models, source = await models_for("stav", api_key="sk_stav_test", region="eu")
    assert models == [] and source == "unlisted"


UNTRUSTED_CERTIFICATE = (
    "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
    "unable to get local issuer certificate"
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "ask",
    [
        pytest.param(
            lambda: models_for(
                "openai_compatible",
                api_key="sk-listing-secret",
                base_url="https://llm.internal.example/v1",
            ),
            id="models",
        ),
        pytest.param(lambda: models_for("openrouter", api="decisions"), id="decision-models"),
        pytest.param(
            lambda: model_catalog.embedding_models_at("https://llm.internal.example/api/v1"),
            id="embedding-models",
        ),
        pytest.param(
            lambda: models_for("github_copilot", api_key="sk-listing-secret"), id="copilot-models"
        ),
    ],
)
async def test_a_listing_that_cannot_be_fetched_logs_why(ask, caplog):
    """The picker falls back quietly, so the log is the only place the reason can be read.

    A model server whose certificate comes from a company CA this deployment does
    not trust fails every listing at the handshake. The warning named the provider
    and dropped the exception, so the one thing an operator could act on - the
    certificate - was in no log at all, and the Builder just offered no models.
    """

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(UNTRUSTED_CERTIFICATE, request=request)

    def refuse_copilot(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(UNTRUSTED_CERTIFICATE, request=request)

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as listing,
        httpx2.AsyncClient(transport=httpx2.MockTransport(refuse_copilot)) as copilot,
    ):
        with (
            patch(f"{MODULE}._client", return_value=listing),
            patch(
                "app.clients.github_copilot.CopilotAccountClient",
                return_value=CopilotAccountClient(copilot),
            ),
            caplog.at_level(logging.WARNING, logger=MODULE),
        ):
            await ask()

    [warning] = [record for record in caplog.records if record.name == MODULE]
    assert warning.levelno == logging.WARNING
    assert warning.exc_info is not None
    assert UNTRUSTED_CERTIFICATE in caplog.text
    assert "sk-listing-secret" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "key",
    [
        "sk-listing-0123456789\n",
        " sk-listing-0123456789",
        "sk-listing-01234\t56789",
        "sk-listing-0123456789\x7f",
        "sk-listing-ü-0123456789",
    ],
    ids=["trailing-newline", "leading-space", "tab", "delete", "non-ascii"],
)
async def test_a_key_a_header_cannot_carry_is_refused_before_listing_and_never_logged(key, caplog):
    """The HTTP library's own refusal quotes the whole header value, key and all,
    and a failed listing logs its traceback, so a stored key with a stray newline
    reached the log in clear. It is refused before any request, without being
    repeated."""
    sent: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"data": [{"id": "vendor/model"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with (
            patch(f"{MODULE}._client", return_value=client),
            caplog.at_level(logging.WARNING, logger=MODULE),
        ):
            answer = await models_for(
                "anthropic_compatible", api_key=key, base_url="https://llm.internal.example"
            )

    assert answer == ([], "unlisted")
    assert sent == []
    assert "an HTTP header cannot carry" in caplog.text
    assert "sk-listing" not in caplog.text


@pytest.mark.anyio
async def test_custom_catalog_rejects_an_unsupported_provider():
    with pytest.raises(ValueError, match=r"supported only for .*openrouter"):
        await models_for("openai", base_url="https://custom.example/v1")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "kind", ["entries", "id", "name", "modality", "modalities", "encoding", "invalid_json"]
)
async def test_custom_catalog_bounds_are_refused_without_caching(kind, monkeypatch):
    monkeypatch.setattr(model_catalog, "MAX_CATALOG_MODELS", 2)
    row = {"id": "vendor/model", "name": "Model"}
    payload = {"data": [row]}
    headers = {}
    if kind == "entries":
        payload["data"] = [row, row, row]
    elif kind == "id":
        row["id"] = "x" * 257
    elif kind == "name":
        row["name"] = "x" * 257
    elif kind == "modality":
        row["architecture"] = {"output_modalities": ["x" * 33]}
    elif kind == "modalities":
        row["architecture"] = {"output_modalities": ["text"] * 17}
    elif kind == "encoding":
        headers["content-encoding"] = "unexpected"
    content = b"not json" if kind == "invalid_json" else json.dumps(payload).encode()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=content, headers=headers)
        )
    ) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for("openrouter", base_url="https://custom.example/v1")
    assert models == [] and source == "unlisted"
    assert not model_catalog._cache


@pytest.mark.anyio
async def test_custom_catalog_stops_reading_at_byte_limit_and_closes_stream(monkeypatch):
    class Chunks(httpx.AsyncByteStream):
        def __init__(self):
            self.read = 0
            self.closed = False

        async def __aiter__(self):
            for _ in range(10):
                self.read += 1
                yield b"x" * 65536

        async def aclose(self):
            self.closed = True

    stream = Chunks()
    monkeypatch.setattr(model_catalog, "MAX_LISTING_BYTES", 65536)

    def respond(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"content-length": "1"}, stream=stream)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("openrouter", base_url="https://custom.example/v1") == (
                [],
                "unlisted",
            )
    assert stream.read == 2 and stream.closed
    assert not model_catalog._cache


@pytest.mark.anyio
async def test_endpoint_cache_evicts_the_least_recently_used_catalog(monkeypatch):
    monkeypatch.setattr(model_catalog, "MAX_CACHED_CATALOGS", 2)
    fetched = AsyncMock(return_value=[model_catalog.CatalogModel(id="vendor/model", name="Model")])
    with patch(f"{MODULE}._fetch", fetched):
        await models_for("openrouter", base_url="https://one.example/v1")
        await models_for("openrouter", base_url="https://two.example/v1")
        await models_for("openrouter", base_url="https://one.example/v1")
        await models_for("openrouter", base_url="https://three.example/v1")
    assert len(model_catalog._cache) == 2
    assert "openrouter:https://two.example/v1" not in model_catalog._cache
    assert fetched.await_count == 3


@pytest.mark.anyio
async def test_an_endpoints_embedding_models_are_asked_for_by_modality_and_cached_apart():
    """`/models` leaves embedding models out unless asked for them, and the chat
    catalog of the same endpoint must not answer for its embedding catalog."""
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        embeddings = request.url.params.get("output_modalities") == "embeddings"
        model = "mistralai/mistral-embed-2312" if embeddings else "vendor/chat"
        return httpx.Response(200, json={"data": [{"id": model}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            chat, _ = await models_for("openrouter", base_url="https://eu.openrouter.ai/api/v1")
            listed = await model_catalog.embedding_models_at("https://eu.openrouter.ai/api/v1/")
            again = await model_catalog.embedding_models_at("https://eu.openrouter.ai/api/v1")

    assert [model.id for model in chat] == ["vendor/chat"]
    assert listed is not None
    assert [model.id for model in listed] == ["mistralai/mistral-embed-2312"]
    assert again == listed
    assert len(requests) == 2
    assert str(requests[-1].url) == (
        "https://eu.openrouter.ai/api/v1/models?output_modalities=embeddings"
    )
    assert "Authorization" not in requests[-1].headers


@pytest.mark.anyio
async def test_an_endpoint_that_cannot_be_asked_is_none_and_one_listing_nothing_is_empty():
    """None is no answer; an empty tuple is the answer "serves no embedding model",
    and neither is cached, so the next form asks again."""
    iterator = iter([httpx.ConnectError("down"), httpx.Response(200, json={"data": []})])

    def respond(request: httpx.Request) -> httpx.Response:
        answer = next(iterator)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await model_catalog.embedding_models_at("https://x.example/v1") is None
            assert await model_catalog.embedding_models_at("https://x.example/v1") == ()

    assert model_catalog._cache == {}


class TestTheOrderAPickerShows:
    def test_a_variant_sits_beside_its_model_rather_than_after_every_version(self):
        """`:` sorts after `.` as a character, which scattered OpenRouter's
        `:batch` variants to the end of their family."""
        ids = [
            "openai/gpt-5.6-terra",
            "openai/gpt-5:batch",
            "openai/gpt-5.1",
            "openai/gpt-5",
            "anthropic/claude-opus-5.5:batch",
            "anthropic/claude-opus-5:batch",
            "anthropic/claude-opus-5.5",
            "anthropic/claude-opus-5",
        ]

        assert sorted(ids, key=model_catalog.listing_order) == [
            "anthropic/claude-opus-5",
            "anthropic/claude-opus-5:batch",
            "anthropic/claude-opus-5.5",
            "anthropic/claude-opus-5.5:batch",
            "openai/gpt-5",
            "openai/gpt-5:batch",
            "openai/gpt-5.1",
            "openai/gpt-5.6-terra",
        ]

    def test_versions_compare_as_numbers(self):
        ids = [
            "gpt-5.10",
            "gpt-5.9",
            "gpt-5.2-mini",
            "gpt-5.2",
            "deepseek-v4-1017",
            "deepseek-v4-0731",
        ]

        assert sorted(ids, key=model_catalog.listing_order) == [
            "deepseek-v4-0731",
            "deepseek-v4-1017",
            "gpt-5.2",
            "gpt-5.2-mini",
            "gpt-5.9",
            "gpt-5.10",
        ]

    @pytest.mark.anyio
    async def test_a_listing_arrives_in_that_order(self):
        rows = [{"id": "openai/gpt-5:batch"}, {"id": "openai/gpt-5.1"}, {"id": "openai/gpt-5"}]
        with patch(f"{MODULE}._client", return_value=_responds({"data": rows})):
            models, _ = await models_for("openrouter")

        assert [model.id for model in models] == [
            "openai/gpt-5",
            "openai/gpt-5:batch",
            "openai/gpt-5.1",
        ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "body",
    [{"data": {"not": "a list"}}, [{"id": "a/b"}], "not json at all"],
    ids=["no-list", "bare-array", "not-json"],
)
async def test_an_endpoint_answering_something_that_is_not_a_catalog_is_no_answer(body):
    def respond(request: httpx.Request) -> httpx.Response:
        if isinstance(body, str):
            return httpx.Response(200, content=body.encode())
        return httpx.Response(200, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await model_catalog.embedding_models_at("https://x.example/v1") is None


@pytest.mark.anyio
async def test_a_defect_while_listing_embedding_models_is_not_read_as_unconfirmed():
    """Swallowed, it would let `require_served_at` wave every model through."""
    with (
        patch(f"{MODULE}._fetch", AsyncMock(side_effect=AttributeError("a bug"))),
        pytest.raises(AttributeError),
    ):
        await model_catalog.embedding_models_at("https://x.example/v1")


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    "provider",
    [
        "stav",
        "otari",
        "zai",
        "straitly",
        "bf16",
        "cheaper_inference",
        "worldrouter",
        "hopscotch",
        "voight",
        "xindu",
        "aiapi_network",
        "quicksilverpro",
    ],
)
async def test_custom_catalogs_do_not_leak_between_credentials(provider: str) -> None:
    received: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        auth = request.headers["Authorization"]
        received.append(auth)
        model = "account/a" if auth == "Bearer token-a" else "account/b"
        row = {
            "id": model,
            "type": "text",
            "supported_endpoints": ["/v1/chat/completions"],
            "supported_apis": ["chat.completions"],
            "uniblock": {"endpoint_families": ["chat_completions"]},
        }
        return httpx.Response(200, json={"data": [row]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            for token, expected in [
                ("token-a", "account/a"),
                ("token-b", "account/b"),
                ("token-a", "account/a"),
            ]:
                models, source = await models_for(
                    provider, api_key=token, base_url="https://stav.example/v1"
                )
                assert source == "live"
                assert [model.id for model in models] == [expected]
    assert received == ["Bearer token-a", "Bearer token-b"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "endpoint",
    ["https://api.otari.ai/api/v1", "https://eu.api.otari.ai/api/v1", "http://otari.test/api/v1"],
)
async def test_otari_lists_the_configured_gateways_models(endpoint: str | None) -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "anthropic:claude-sonnet-4-6",
                        "name": "Claude",
                        "context_window": 200000,
                        "architecture": {"output_modalities": ["text"]},
                    },
                    {"id": "support-agent"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for("otari", api_key="selected-key", base_url=endpoint)
    assert source == "live"
    assert [m.id for m in models] == ["anthropic:claude-sonnet-4-6", "support-agent"]
    assert models[0].name == "Claude"
    assert models[0].context_length == 200000
    assert models[0].output_modalities == ("text",)
    assert str(received[0].url) == (endpoint or "https://api.otari.ai/api/v1") + "/models"
    assert received[0].headers["Authorization"] == "Bearer selected-key"


@pytest.mark.anyio
async def test_otari_without_a_key_or_with_a_failed_gateway_stays_unlisted() -> None:
    with patch(f"{MODULE}._client") as factory:
        assert await models_for("otari") == ([], "unlisted")
        factory.assert_not_called()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(503))
    ) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for(
                "otari", api_key="selected-key", base_url="https://offline.test/api/v1"
            ) == ([], "unlisted")


@pytest.mark.anyio
async def test_otari_discovery_never_defaults_a_key_to_the_hosted_gateway() -> None:
    with patch(f"{MODULE}._client") as factory:
        assert await models_for("otari", api_key="self-hosted-key") == ([], "unlisted")
    factory.assert_not_called()


@pytest.mark.anyio
async def test_a_custom_provider_without_an_endpoint_has_no_listing() -> None:
    """It exists only at an endpoint the caller names, so there is nothing to ask
    before one is named."""
    for provider in ("openai_compatible", "anthropic_compatible"):
        with patch(f"{MODULE}._client") as factory:
            assert await models_for(provider, api_key="k") == ([], "unlisted")
        factory.assert_not_called()


@pytest.mark.anyio
async def test_a_custom_endpoint_is_listed_where_the_sdk_reaches_it() -> None:
    """The path the SDK itself uses, not the one a vendor's API answers on.

    Anthropic's SDK posts to `<endpoint>/v1/messages`, so its models are listed
    at `<endpoint>/v1/models` - while an OpenAI-compatible endpoint already is
    the `/v1` root and lists at `<endpoint>/models`.
    """
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, json={"data": [{"id": "llama3.3"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for(
                "anthropic_compatible", api_key="k", base_url="https://models.example"
            )
    assert source == "live"
    assert [model.id for model in models] == ["llama3.3"]
    assert str(received[0].url) == "https://models.example/v1/models"
    assert received[0].headers["x-api-key"] == "k"

    received.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for(
                "openai_compatible", api_key="k", base_url="https://models.example/v1"
            )
    assert source == "live"
    assert [model.id for model in models] == ["llama3.3"]
    assert str(received[0].url) == "https://models.example/v1/models"
    assert received[0].headers["Authorization"] == "Bearer k"


def test_otari_catalog_prices_direct_selectors_but_not_routing_aliases() -> None:
    from app.services.model_catalog import priced_model

    assert priced_model("otari", "anthropic:claude-sonnet-4-6") == priced_model(
        "anthropic", "claude-sonnet-4-6"
    )
    assert priced_model("otari", "gpt-4.1") is None


@pytest.mark.anyio
async def test_native_catalogs_never_reuse_text_suggestions_or_custom_fallbacks():
    native = {"data": [{"id": "typesafe/jev-1.14", "name": "Jev"}]}
    client = _responds(native)
    with patch(f"{MODULE}.httpx.AsyncClient", return_value=client):
        models, source = await models_for("openrouter", api="decisions")
    assert source == "live"
    assert [model.id for model in models] == ["typesafe/jev-1.14"]
    assert client.get.call_args.args[0].endswith("/models?output_modalities=decisions")
    client = _responds({"data": [{"id": "text-only"}]})
    with patch(f"{MODULE}.httpx.AsyncClient", return_value=client):
        text, _ = await models_for("openrouter", api="chat")
    assert [model.id for model in text] == ["text-only"]
    for provider in ("openai", "google", "typesafe"):
        models, source = await models_for(provider, api="decisions")
        assert source == "curated" and models
        assert all(model.output_modalities == ("decisions",) for model in models)
        custom, source = await models_for(provider, api="decisions", base_url="http://local.test")
        assert source == "unlisted" and not custom
    models, source = await models_for("system-one", api="decisions", base_url="http://local.test")
    assert source == "unlisted" and not models
    with patch(f"{MODULE}._listed", new=AsyncMock(side_effect=httpx.ConnectError("offline"))):
        public, source = await models_for("openrouter", api="decisions", base_url=None)
        assert source == "curated" and public
        custom, source = await models_for(
            "openrouter", api="decisions", base_url="http://local.test"
        )
        assert source == "unlisted" and not custom


@pytest.mark.anyio
async def test_zai_coding_plan_catalog_never_sends_its_key_to_the_general_api() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "glm-5"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for(
                "zai", api_key="coding-plan-key", base_url="https://api.z.ai/api/coding/paas/v4"
            )
    assert source == "live"
    assert [model.id for model in models] == ["glm-5"]
    assert len(requests) == 1
    assert str(requests[0].url) == "https://api.z.ai/api/coding/paas/v4/models"
    assert requests[0].headers["Authorization"] == "Bearer coding-plan-key"


@pytest.mark.anyio
async def test_zai_coding_plan_catalog_does_not_substitute_the_general_api_on_failure() -> None:
    requests: list[httpx.Request] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for(
                "zai", api_key="coding-plan-key", base_url="https://api.z.ai/api/coding/paas/v4"
            )
    assert (models, source) == ([], "unlisted")
    assert len(requests) == 1
    assert requests[0].url.path == "/api/coding/paas/v4/models"


@pytest.mark.anyio
async def test_cheaper_inference_only_lists_chat_models_for_the_selected_key() -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "gpt-5.4-mini",
                        "context_length": 400000,
                        "supported_endpoints": ["/v1/responses", "/v1/chat/completions"],
                    },
                    {"id": "responses-only", "supported_endpoints": ["/v1/responses"]},
                    {"id": "unknown"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("cheaper_inference") == ([], "unlisted")
            models, source = await models_for("cheaper_inference", api_key="test-key")
    assert source == "live"
    assert [m.id for m in models] == ["gpt-5.4-mini"]
    assert models[0].context_length == 400000
    assert len(received) == 1
    assert str(received[0].url) == "https://api.cheaperinference.com/v1/models?type=text"
    assert received[0].headers["Authorization"] == "Bearer test-key"


@pytest.mark.anyio
async def test_worldrouter_listing_preserves_ids_without_inventing_metadata() -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={"data": [{"id": "deepseek-v4-flash"}, {"id": "sonnet-4-6:value-lite"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("worldrouter") == ([], "unlisted")
            models, source = await models_for("worldrouter", api_key="test-key")
    assert source == "live"
    assert [m.id for m in models] == ["deepseek-v4-flash", "sonnet-4-6:value-lite"]
    assert all(m.context_length is None for m in models)
    assert len(received) == 1
    assert str(received[0].url) == "https://inference-api.worldrouter.ai/v1/models"
    assert received[0].headers["Authorization"] == "Bearer test-key"


@pytest.mark.anyio
async def test_xindu_lists_only_with_a_key_and_keeps_the_returned_ids() -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, json={"data": [{"id": "gpt-6.3-astra"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("xindu") == ([], "unlisted")
            assert await models_for("xindu", api_key="") == ([], "unlisted")
            assert await models_for("xindu", api_key="   ") == ([], "unlisted")
            models, source = await models_for("xindu", api_key="selected-key")
    assert source == "live"
    assert models == [model_catalog.CatalogModel(id="gpt-6.3-astra", name="gpt-6.3-astra")]
    assert len(received) == 1
    assert received[0].method == "GET"
    assert str(received[0].url) == "https://xindu.xyz/v1/models"
    assert received[0].headers["Authorization"] == "Bearer selected-key"


@pytest.mark.anyio
async def test_hopscotch_lists_only_chat_models_for_the_selected_key() -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "z-ai/glm-5.3", "uniblock": {"endpoint_families": ["chat_completions"]}},
                    {
                        "id": "cohere/embed-english-v3.0",
                        "uniblock": {"endpoint_families": ["embeddings"]},
                    },
                    {"id": "unknown"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("hopscotch") == ([], "unlisted")
            models, source = await models_for("hopscotch", api_key="test-key")
    assert source == "live"
    assert [m.id for m in models] == ["z-ai/glm-5.3"]
    assert len(received) == 1
    assert str(received[0].url) == "https://api.hopscotchlabs.ai/v1/models"
    assert received[0].headers["Authorization"] == "Bearer test-key"


@pytest.mark.anyio
async def test_voight_listing_reads_names_context_and_output_modalities() -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "z-ai/glm-5.4",
                        "name": "GLM-5.4",
                        "context_length": 1000000,
                        "architecture": {"output_modalities": ["text"]},
                    },
                    {
                        "id": "qwen/qwen3.8-27b",
                        "name": "Qwen 3.8 27B",
                        "context_length": 131072,
                        "architecture": {"output_modalities": ["text"]},
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for("voight", api_key="voight-test-key")
    assert source == "live"
    assert [m.id for m in models] == ["qwen/qwen3.8-27b", "z-ai/glm-5.4"]
    assert models[0].name == "Qwen 3.8 27B"
    assert models[0].context_length == 131072
    assert models[0].output_modalities == ("text",)
    assert str(received[0].url) == "https://gateway.voight.xyz/v1/models"
    assert received[0].headers["Authorization"] == "Bearer voight-test-key"


@pytest.mark.anyio
async def test_bf16_listing_reads_names_context_and_output_modalities() -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "deepseek/deepseek-v4.1-flash-uncensored",
                        "name": "DeepSeek V4.1 Flash 1214 (Uncensored)",
                        "context_length": 1048576,
                        "output_modalities": ["text"],
                    },
                    {
                        "id": "bf16/auto:coding",
                        "name": "Smart Router (Highest tool & code adherence)",
                        "context_length": 1048576,
                        "output_modalities": ["text"],
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for("bf16", api_key="bf16-test-key")
    assert source == "live"
    assert [m.id for m in models] == ["bf16/auto:coding", "deepseek/deepseek-v4.1-flash-uncensored"]
    assert models[0].name == "Smart Router (Highest tool & code adherence)"
    assert models[0].context_length == 1048576
    assert models[0].output_modalities == ("text",)
    assert models[1].name == "DeepSeek V4.1 Flash 1214 (Uncensored)"
    assert models[1].context_length == 1048576
    assert models[1].output_modalities == ("text",)
    assert str(received[0].url) == "https://api.bf16.ai/v1/models"
    assert received[0].headers["Authorization"] == "Bearer bf16-test-key"


@pytest.mark.anyio
@pytest.mark.parametrize("base_url", [None, "https://nodecode.example/v1/"])
async def test_nodecode_public_catalog_only_offers_cyber_for_chat(base_url: str | None) -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "nodecode-cyber-v1",
                        "kind": "chat",
                        "name": "Cyber v1 (security model)",
                        "context_length": 1048576,
                    },
                    # The classifier is also marked as chat, but is not a general agent model.
                    {"id": "nodecode-decide-v1", "kind": "chat"},
                    {"id": "nodecode-image-v1", "kind": "image"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for("nodecode", api_key="run-only", base_url=base_url)
    assert source == "live"
    assert models == [
        model_catalog.CatalogModel(
            id="nodecode-cyber-v1", name="Cyber v1 (security model)", context_length=1048576
        )
    ]
    (request,) = received
    endpoint = (base_url or "https://api.nodecode.ai/v1").rstrip("/")
    assert str(request.url) == f"{endpoint}/models"
    assert "Authorization" not in request.headers


@pytest.mark.anyio
@pytest.mark.parametrize("base_url", [None, "https://aiapi.example/v1/"])
async def test_aiapi_network_lists_only_text_models_for_the_selected_key(
    base_url: str | None,
) -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "deepseek-v4.1-flash",
                        "name": "DeepSeek V4.1 Flash",
                        "type": "text",
                        "context_length": 1048576,
                    },
                    {"id": "an-image-model", "type": "image"},
                    {"id": "text-embedding-3-small", "type": "embeddings"},
                    {"id": "a-list-is-not-a-kind", "type": ["text"]},
                    {"id": "unknown"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("aiapi_network", base_url=base_url) == ([], "unlisted")
            models, source = await models_for(
                "aiapi_network", api_key="test-key", base_url=base_url
            )
    assert source == "live"
    assert models == [
        model_catalog.CatalogModel(
            id="deepseek-v4.1-flash",
            name="DeepSeek V4.1 Flash",
            context_length=1048576,
        )
    ]
    endpoint = (base_url or "https://api.aiapi.network/v1").rstrip("/")
    (request,) = received
    assert str(request.url) == f"{endpoint}/models"
    assert request.headers["Authorization"] == "Bearer test-key"


@pytest.mark.anyio
@pytest.mark.parametrize("base_url", [None, "https://quicksilverpro.example/v1/"])
async def test_quicksilverpro_lists_only_chat_models_for_the_selected_key(
    base_url: str | None,
) -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "deepseek-v4.1-flash-1214",
                        "supported_apis": ["chat.completions", "responses"],
                        "context_length": 1048576,
                    },
                    {"id": "jev-1.13", "supported_apis": ["systemone"], "context_length": 32000},
                    {"id": "flux.2-pro", "supported_apis": ["images.generations"]},
                    {"id": "whisper-large-v3-turbo", "supported_apis": ["audio.transcriptions"]},
                    {"id": "unknown", "context_length": 1048576},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            assert await models_for("quicksilverpro", base_url=base_url) == ([], "unlisted")
            models, source = await models_for(
                "quicksilverpro", api_key="test-key", base_url=base_url
            )
    assert source == "live"
    assert models == [
        model_catalog.CatalogModel(
            id="deepseek-v4.1-flash-1214",
            name="deepseek-v4.1-flash-1214",
            context_length=1048576,
        )
    ]
    endpoint = (base_url or "https://api.quicksilverpro.io/v1").rstrip("/")
    (request,) = received
    assert str(request.url) == f"{endpoint}/models"
    assert request.headers["Authorization"] == "Bearer test-key"


@pytest.mark.anyio
@pytest.mark.parametrize("base_url", [None, "https://trustedrouter.example/v1/"])
async def test_trustedrouter_lists_its_public_text_models_without_the_key(
    base_url: str | None,
) -> None:
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "deepseek/deepseek-v4-flash",
                        "name": "DeepSeek: DeepSeek V4 Flash",
                        "context_length": 1048576,
                        "architecture": {"output_modalities": ["text"]},
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            models, source = await models_for(
                "trustedrouter", api_key="trustedrouter-test-key", base_url=base_url
            )
    assert source == "live"
    assert models == [
        model_catalog.CatalogModel(
            id="deepseek/deepseek-v4-flash",
            name="DeepSeek: DeepSeek V4 Flash",
            context_length=1048576,
            output_modalities=("text",),
        )
    ]
    endpoint = (
        "https://trustedrouter.example/v1" if base_url else "https://api.trustedrouter.com/v1"
    )
    (request,) = received
    assert str(request.url) == f"{endpoint}/models?output_modalities=text"
    assert "Authorization" not in request.headers


@pytest.mark.anyio
async def test_explicit_refresh_bypasses_only_the_requested_catalog_cache() -> None:
    old = [model_catalog.CatalogModel(id="vendor/old", name="Old")]
    new = [model_catalog.CatalogModel(id="vendor/new", name="New")]
    with patch(f"{MODULE}._fetch", new=AsyncMock(return_value=old)) as fetch:
        assert (await models_for("openrouter"))[0] == old
        fetch.return_value = new
        assert (await models_for("openrouter"))[0] == old
        assert fetch.await_count == 1
        assert (await models_for("openrouter", refresh=True))[0] == new
        assert fetch.await_count == 2
        assert (await models_for("openrouter"))[0] == new
        assert (await models_for("openrouter", api="decisions", refresh=True))[0] == new
        assert fetch.await_count == 3


@pytest.mark.anyio
async def test_empty_refresh_forgets_the_old_listing_only_for_that_key() -> None:
    rows = iter([["old"], ["other"], [], ["new"]])

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": model} for model in next(rows)]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            old, _ = await models_for("worldrouter", api_key="a")
            other, _ = await models_for("worldrouter", api_key="b")
            assert [m.id for m in old] == ["old"]
            assert [m.id for m in other] == ["other"]
            assert await models_for("worldrouter", api_key="a", refresh=True) == ([], "unlisted")
            assert await models_for("worldrouter", api_key="b") == (other, "live")
            current, source = await models_for("worldrouter", api_key="a")
    assert source == "live"
    assert [m.id for m in current] == ["new"]


@pytest.mark.anyio
async def test_a_late_empty_refresh_keeps_a_newer_listing() -> None:
    rows = iter(["old", None, "new"])
    newer = [model_catalog.CatalogModel(id="new", name="new")]

    async def respond(request: httpx.Request) -> httpx.Response:
        model = next(rows)
        if model is None:
            # Another refresh completes before this empty answer arrives.
            await models_for("worldrouter", api_key="a", refresh=True)
            return httpx.Response(200, json={"data": []})
        return httpx.Response(200, json={"data": [{"id": model}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with patch(f"{MODULE}._client", return_value=client):
            await models_for("worldrouter", api_key="a")
            assert await models_for("worldrouter", api_key="a", refresh=True) == ([], "unlisted")
            assert await models_for("worldrouter", api_key="a") == (newer, "live")
