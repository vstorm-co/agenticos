"""Creating a model profile over the wire: the API choice reaches the service.

The service tests call `create_profile` directly, so a route that stopped passing
`api` along would leave every console-created profile on its provider's default -
a regional OpenAI endpoint that picked Responses quietly back on Chat Completions.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient

from app.api import deps
from app.api.routes.v1 import model_providers
from app.core.config import settings
from app.core.exceptions import InUseError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.model_profile import ModelProfileRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.model_catalog import CatalogModel

pytestmark = pytest.mark.anyio

_V1 = settings.API_V1_STR


@pytest.fixture(autouse=True)
def no_deployment_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    # These HTTP unit tests replace services and sessions. The middleware's
    # independent read must not depend on a worker's integration database.
    monkeypatch.setattr(
        "app.core.maintenance.deployment_settings_repo.get", AsyncMock(return_value=None)
    )


@pytest.fixture
def created() -> AsyncMock:
    """The service's `create_profile`, answering with a profile on Responses."""
    create = AsyncMock(
        return_value=ModelProfileRead(
            id=uuid.uuid4(),
            label="OpenAI EU · gpt-6-luna",
            provider="openai",
            secret_id=uuid.uuid4(),
            model="gpt-6-luna",
            base_url="https://eu.api.openai.com/v1",
            api="responses",
            created_at=datetime(2026, 10, 8, tzinfo=UTC),
        )
    )
    service = MagicMock(create_profile=create)
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_model_profile_service] = lambda: service
    yield create
    app.dependency_overrides.clear()


def _profile(**overrides: object) -> dict[str, object]:
    return {
        "label": "OpenAI EU · gpt-6-luna",
        "provider": "openai",
        "model": "gpt-6-luna",
        "secret_id": str(uuid.uuid4()),
        "base_url": "https://eu.api.openai.com/v1",
        **overrides,
    }


async def test_the_chosen_api_reaches_the_service(client: AsyncClient, created: AsyncMock):
    response = await client.post(f"{_V1}/providers/model-profiles", json=_profile(api="responses"))

    assert response.status_code == 201
    assert created.await_args.kwargs["api"] == "responses"
    assert response.json()["api"] == "responses"


async def test_an_omitted_api_is_left_for_the_service_to_default(
    client: AsyncClient, created: AsyncMock
):
    await client.post(f"{_V1}/providers/model-profiles", json=_profile())

    assert created.await_args.kwargs["api"] is None


async def test_an_api_the_platform_does_not_know_is_refused(
    client: AsyncClient, created: AsyncMock
):
    response = await client.post(f"{_V1}/providers/model-profiles", json=_profile(api="realtime"))

    assert response.status_code == 422
    created.assert_not_awaited()


@pytest.fixture
def owner() -> Iterator[None]:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    yield
    app.dependency_overrides.clear()


def _stored(model: str) -> MagicMock:
    return MagicMock(
        id=uuid.uuid4(),
        label=f"OpenAI · {model}",
        provider="openai",
        secret_id=uuid.uuid4(),
        model=model,
        base_url=None,
        api="responses",
        region=None,
        params={},
        custom_pricing=None,
        fallback_profile_ids=[],
        context_length=None,
        runs_without_key=False,
        member_assertion=None,
        created_at=datetime(2026, 10, 26, tzinfo=UTC),
        updated_at=None,
    )


async def test_the_listing_keeps_a_speech_model_and_says_an_agent_cannot_run_on_it(
    client: AsyncClient, owner: None
):
    # Every profile is listed - text to speech runs on the speech one - and each
    # says whether an agent can, so pickers filter without a second request (#2487).
    service = MagicMock(
        list_profiles=AsyncMock(return_value=[_stored("gpt-4.1"), _stored("gpt-4o-mini-tts")])
    )
    app.dependency_overrides[deps.get_model_profile_service] = lambda: service

    response = await client.get(f"{_V1}/providers/model-profiles")

    assert response.status_code == 200
    assert [
        (item["model"], item["chat_capable"], item["output_modalities"])
        for item in response.json()["items"]
    ] == [("gpt-4.1", True, []), ("gpt-4o-mini-tts", False, ["audio"])]


async def test_a_providers_models_say_which_an_agent_can_run_on(
    client: AsyncClient, owner: None, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        model_providers,
        "models_for",
        AsyncMock(
            return_value=(
                [
                    CatalogModel(id="gpt-4.1", name="GPT-4.1"),
                    CatalogModel(id="gpt-4o-mini-tts", name="gpt-4o-mini-tts"),
                ],
                "live",
            )
        ),
    )
    app.dependency_overrides[deps.get_secret_service] = lambda: MagicMock(
        listing_key=AsyncMock(return_value="sk-test")
    )

    response = await client.get(f"{_V1}/providers/openai/models")

    assert response.status_code == 200
    assert {item["id"]: item["chat_capable"] for item in response.json()["items"]} == {
        "gpt-4.1": True,
        "gpt-4o-mini-tts": False,
    }


async def test_an_edit_reaches_the_service_with_only_what_was_sent(
    client: AsyncClient, owner: None
):
    stored = _stored("gpt-4.1")
    stored.secret_id = None
    update = AsyncMock(return_value=stored)
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        update_profile=update
    )
    secret_id = uuid.uuid4()

    response = await client.patch(
        f"{_V1}/providers/model-profiles/{stored.id}", json={"secret_id": str(secret_id)}
    )

    assert response.status_code == 200
    _, profile_id, changes = update.await_args.args
    assert profile_id == stored.id
    # What was not sent stays unset, so the service leaves it as it is.
    assert changes.model_fields_set == {"secret_id"}
    assert changes.secret_id == secret_id
    body = response.json()
    assert body["id"] == str(stored.id)
    # A profile on OpenAI's own API with no key cannot run, and says so (#2478).
    assert body["missing_key"] is True


async def test_an_edit_that_sends_an_unknown_api_is_refused(client: AsyncClient, owner: None):
    update = AsyncMock()
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        update_profile=update
    )

    response = await client.patch(
        f"{_V1}/providers/model-profiles/{uuid.uuid4()}", json={"api": "realtime"}
    )

    assert response.status_code == 422
    update.assert_not_awaited()


async def test_a_model_in_use_answers_409_naming_its_agents(client: AsyncClient, owner: None):
    agent_id = uuid.uuid4()
    refusal = InUseError(
        message="Model 'X' is used by 1 agent: Helpdesk.",
        details={"agents": [{"id": agent_id, "name": "Helpdesk"}], "hidden_agents": 0},
    )
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        delete_profile=AsyncMock(side_effect=refusal)
    )

    response = await client.delete(f"{_V1}/providers/model-profiles/{uuid.uuid4()}")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "IN_USE"
    assert error["details"]["agents"] == [{"id": str(agent_id), "name": "Helpdesk"}]


async def test_official_chatgpt_model_listing_never_uses_a_global_or_api_key_catalog(
    client: AsyncClient, owner: None
) -> None:
    service = MagicMock(
        chatgpt_models=AsyncMock(
            return_value=[CatalogModel(id="account-model", name="Account model")]
        )
    )
    app.dependency_overrides[deps.get_secret_service] = lambda: service
    response = await client.get(f"{_V1}/providers/openai_chatgpt/models")
    assert response.status_code == 200 and response.json()["items"] == []
    service.chatgpt_models.assert_not_awaited()
    secret_id = uuid.uuid4()
    response = await client.get(
        f"{_V1}/providers/openai_chatgpt/models", params={"secret_id": str(secret_id)}
    )
    assert response.status_code == 200 and response.json()["source"] == "live"
    assert response.json()["items"][0]["apis"] == ["responses"]
    assert service.chatgpt_models.call_args.args[1] == secret_id
    for params in [{"api": "chat"}, {"base_url": "https://other.example.test"}]:
        response = await client.get(f"{_V1}/providers/openai_chatgpt/models", params=params)
        assert response.status_code == 400


async def test_custom_rates_reach_creation_and_an_explicit_null_restores_automatic(
    client: AsyncClient, created: AsyncMock
):
    response = await client.post(
        f"{_V1}/providers/model-profiles",
        json=_profile(custom_pricing={"input": "0", "output": "2", "cache_read": "0"}),
    )
    assert response.status_code == 201
    rates = created.await_args.kwargs["custom_pricing"]
    assert rates.input == 0 and rates.output == 2 and rates.cache_read == 0
    stored = _stored("gpt-4.1")
    update = AsyncMock(return_value=stored)
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        update_profile=update
    )
    response = await client.patch(
        f"{_V1}/providers/model-profiles/{stored.id}", json={"custom_pricing": None}
    )
    assert response.status_code == 200
    assert update.await_args.args[2].model_fields_set == {"custom_pricing"}
    assert update.await_args.args[2].custom_pricing is None


async def test_invalid_custom_rates_are_refused_before_creation(
    client: AsyncClient, created: AsyncMock
):
    response = await client.post(
        f"{_V1}/providers/model-profiles",
        json=_profile(custom_pricing={"input": "-1", "output": "2"}),
    )
    assert response.status_code == 422
    assert created.await_count == 0


async def test_pricing_form_can_read_the_effective_currency_without_reading_credentials(
    client: AsyncClient, owner: None
):
    from app.schemas.currency import CurrencyContext

    context = CurrencyContext(
        currency="PLN",
        default_currency="USD",
        inherited=False,
        rates={"USD": "1", "PLN": "4", "EUR": "0.9"},
    )
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        currency_context=AsyncMock(return_value=context)
    )
    response = await client.get(f"{_V1}/providers/currencies")
    assert response.status_code == 200
    assert response.json()["currency"] == "PLN"
    assert response.json()["rates"]["EUR"] == "0.9"


async def test_bedrock_models_are_listed_from_bedrock_with_the_selected_key_pair(
    client: AsyncClient, owner: None
) -> None:
    """An AWS key pair is not an API key; the generic listing refused it.

    With a key pair selected the route asks Bedrock through the vault service,
    passes the picker's refresh on, and answers `live`.
    """
    service = MagicMock(
        bedrock_models=AsyncMock(
            return_value=[
                CatalogModel(
                    id="eu.amazon.nova-pro-v1:0", name="EU Nova Pro", output_modalities=("text",)
                )
            ]
        )
    )
    app.dependency_overrides[deps.get_secret_service] = lambda: service
    secret_id = uuid.uuid4()
    response = await client.get(
        f"{_V1}/providers/bedrock/models", params={"secret_id": str(secret_id), "refresh": "true"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "live"
    assert body["total"] == 1
    assert body["items"][0]["id"] == "eu.amazon.nova-pro-v1:0"
    assert body["items"][0]["chat_capable"] is True
    assert service.bedrock_models.call_args.args[1] == secret_id
    assert service.bedrock_models.call_args.kwargs == {"refresh": True}


async def test_bedrock_without_a_selected_key_pair_is_still_unlisted(
    client: AsyncClient, owner: None
) -> None:
    service = MagicMock(bedrock_models=AsyncMock(), listing_key=AsyncMock(return_value=None))
    app.dependency_overrides[deps.get_secret_service] = lambda: service
    response = await client.get(f"{_V1}/providers/bedrock/models")
    assert response.status_code == 200
    assert response.json()["source"] == "unlisted"
    service.bedrock_models.assert_not_awaited()


@pytest.mark.parametrize(
    ("modalities", "chat"),
    [(("embedding",), False), (("image",), False), (("text",), True), ((), True)],
)
async def test_bedrock_distinguishes_declared_nonchat_outputs_from_unknown(
    client: AsyncClient, owner: None, modalities: tuple[str, ...], chat: bool
) -> None:
    service = MagicMock(
        bedrock_models=AsyncMock(
            return_value=[
                CatalogModel(id="eu.vendor.model", name="Model", output_modalities=modalities)
            ]
        )
    )
    app.dependency_overrides[deps.get_secret_service] = lambda: service
    response = await client.get(
        f"{_V1}/providers/bedrock/models", params={"secret_id": str(uuid.uuid4())}
    )
    assert response.status_code == 200
    [choice] = response.json()["items"]
    assert choice["chat_capable"] is chat
    assert choice["output_modalities"] == list(modalities)


async def test_a_member_assertion_reaches_creation_and_its_key_never_comes_back(
    client: AsyncClient, created: AsyncMock
):
    secret_id = uuid.uuid4()
    response = await client.post(
        f"{_V1}/providers/model-profiles",
        json=_profile(
            provider="openai_compatible",
            base_url="https://gateway.example/v1",
            member_assertion={
                "secret_id": str(secret_id),
                "subject": "oidc_subject",
                "include_email": True,
            },
        ),
    )
    assert response.status_code == 201
    assertion = created.await_args.kwargs["member_assertion"]
    assert (assertion.secret_id, assertion.subject) == (secret_id, "oidc_subject")
    assert assertion.include_email is True

    stored = _stored("gpt-4.1")
    stored.member_assertion = assertion.model_dump(mode="json")
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        list_profiles=AsyncMock(return_value=[stored])
    )
    listed = (await client.get(f"{_V1}/providers/model-profiles")).json()["items"][0]
    assert listed["member_assertion"] == {
        "secret_id": str(secret_id),
        "header": "X-AgenticOS-Member-Assertion",
        "issuer": "agenticos",
        "audience": None,
        "subject": "oidc_subject",
        "include_email": True,
        "lifetime_seconds": 120,
        "when_no_member": "omit",
    }


@pytest.mark.parametrize("header", ["Authorization", "Transfer-Encoding", "X Member"])
async def test_a_member_assertion_in_a_header_of_the_requests_own_is_refused(
    client: AsyncClient, created: AsyncMock, header: str
):
    response = await client.post(
        f"{_V1}/providers/model-profiles",
        json=_profile(
            provider="openai_compatible",
            base_url="https://gateway.example/v1",
            member_assertion={"secret_id": str(uuid.uuid4()), "header": header},
        ),
    )
    assert response.status_code == 422
    created.assert_not_awaited()


async def test_an_edit_can_stop_asserting_members(client: AsyncClient, owner: None):
    stored = _stored("gpt-4.1")
    update = AsyncMock(return_value=stored)
    app.dependency_overrides[deps.get_model_profile_service] = lambda: MagicMock(
        update_profile=update
    )
    response = await client.patch(
        f"{_V1}/providers/model-profiles/{stored.id}", json={"member_assertion": None}
    )
    assert response.status_code == 200
    changes = update.await_args.args[2]
    assert changes.model_fields_set == {"member_assertion"}
    assert changes.member_assertion is None
