"""Tests for provider credentials and model resolution.

Three things are worth guarding: that every provider a profile may name can
actually be built, that a credential of the wrong shape is refused while a form
is open rather than at the first run, and that resolution refuses quietly-wrong
configurations instead of producing a client that fails later inside someone's
agent run.
"""

import json
import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import ValidationError
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.settings import ModelSettings

from app.agents.model_resolver import (
    PROVIDERS,
    ModelRequestSpec,
    ProfileFallback,
    ProviderSpec,
    ResolvedCredential,
    build_model,
    get_provider,
    lacks_key,
)
from app.agents.openrouter_cost import OpenRouterCostModel
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    InUseError,
    NotFoundError,
)
from app.core.permissions import OrgRoleName, Perm
from app.core.secret_kinds import (
    ApiKeySecret,
    AwsCredentialsSecret,
    AzureOpenAISecret,
    GcpServiceAccountSecret,
    GithubOAuthAppSecret,
    NoSecret,
    OpenAIChatGPTSecret,
    OpenAICodexSecret,
    SecretKind,
    seal_secret,
)
from app.core.vault import VaultScope
from app.schemas.model_profile import ModelProfileRead, ModelProfileUpdate
from app.services.authz import Principal
from app.services.authz.types import Credential, Decision, Execution, Reason
from app.services.chatgpt_plan import VaultChatGPTCredentials
from app.services.model_catalog import CatalogModel
from app.services.model_profile import (
    MAX_FALLBACK_DEPTH,
    ModelProfileService,
    choosable_for_others,
    is_sign_in,
    provider_catalog,
    usable_for_agents,
    validate_endpoint_url,
)
from app.services.openai_codex import VaultCodexCredentials

_LIVE_EVALS = "app.services.model_profile.eval_run_repo.count_live_with_model"


def _ctx(org_id=None) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=org_id or uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def service_account_json(project: str = "demo-project") -> str:
    """A structurally valid service account, with a real key Google can parse.

    Generated rather than pasted: `from_service_account_info` parses the PEM, so
    a placeholder string would make every Vertex test fail for the wrong reason.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return json.dumps(
        {
            "type": "service_account",
            "project_id": project,
            "private_key_id": "abc123",
            "private_key": pem,
            "client_email": "agent@demo-project.iam.gserviceaccount.com",
            "client_id": "1",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    )


def secret_for(spec: ProviderSpec):
    """A credential of whichever shape this provider declares it wants."""
    if spec.secret_kind is SecretKind.API_KEY:
        return ApiKeySecret(api_key="sk-test-abcd1234")
    if spec.secret_kind is SecretKind.AZURE_OPENAI:
        return AzureOpenAISecret(
            api_key="azure-key-1234",
            azure_endpoint="https://demo.openai.azure.com",
            api_version="2024-10-21",
        )
    if spec.secret_kind is SecretKind.AWS_CREDENTIALS:
        return AwsCredentialsSecret(
            aws_access_key_id="AKIAEXAMPLE1234",
            aws_secret_access_key="aws-secret",
            region_name="us-east-1",
        )
    if spec.secret_kind is SecretKind.OPENAI_CHATGPT:
        return OpenAIChatGPTSecret(
            client_id="test-client",
            access_token="test-access-token",
            refresh_token="test-refresh-token",
            scope="chatgpt.tokens.use.direct",
        )
    if spec.secret_kind is SecretKind.OPENAI_CODEX:
        return codex_secret()
    return GcpServiceAccountSecret(service_account_json=service_account_json())


def codex_secret() -> OpenAICodexSecret:
    return OpenAICodexSecret(
        access_token="codex-access-1234",
        refresh_token="codex-refresh-1234",
        account_id="account-1234",
    )


def _credential(ctx, provider="openai", secret=None, is_active=True, base_url=None, endpoints=()):
    value = secret if secret is not None else ApiKeySecret(api_key="sk-test-abcd1234")
    credential = MagicMock()
    credential.endpoints = list(endpoints)
    credential.id = uuid.uuid4()
    credential.authorization_generation = uuid.uuid4()
    credential.organization_id = ctx.organization_id
    credential.provider = provider
    credential.label = f"{provider} key"
    credential.kind = value.kind.value
    credential.created_by_user_id = None
    credential.created_at = datetime(2026, 7, 1, tzinfo=UTC)
    credential.updated_at = None
    credential.base_url = base_url
    credential.is_active = is_active
    if isinstance(value, NoSecret):
        credential.sealed_secret = None
        credential.hint = ""
        credential.key_version = 1
    else:
        sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
        credential.sealed_secret = sealed.ciphertext
        credential.hint = sealed.hint
        credential.key_version = sealed.key_version
    return credential


def _profile(
    ctx,
    secret=None,
    model="gpt-4.1",
    fallbacks=None,
    provider="openai",
    base_url=None,
    api=None,
    region=None,
):
    """A stored model profile, keyed from the vault like every real one.

    `base_url` defaults to None explicitly rather than being left to the mock: a
    `MagicMock` attribute is truthy, so it reaches `httpx.URL()` as a mock and
    raises there instead of meaning "the provider's own API", which is what an
    unset endpoint means. `api` and `region` likewise, which a mock would fail to validate.
    """
    profile = MagicMock()
    profile.id = uuid.uuid4()
    profile.organization_id = ctx.organization_id
    profile.label = "Test profile"
    profile.provider = provider
    profile.model = model
    profile.secret_id = secret.id if secret else uuid.uuid4()
    # A profile's key is stored for the endpoint the profile already uses.
    if secret is not None and base_url is not None and base_url not in secret.endpoints:
        secret.endpoints.append(base_url)
    profile.base_url = base_url
    profile.api = api
    profile.region = region
    profile.custom_pricing = None
    profile.params = {}
    profile.fallback_profile_ids = [str(pid) for pid in (fallbacks or [])]
    profile.runs_without_key = False
    profile.member_assertion = None
    return profile


def _db():
    """A session standing in for an empty database.

    Every label lookup this service does before writing therefore finds
    nothing, which is the state each test below is describing. A bare
    `MagicMock` would answer those lookups with a truthy mock and turn every
    creation into a duplicate.
    """
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


class TestProviderCatalog:
    @pytest.mark.anyio
    async def test_requesty_sends_the_selected_eu_model_to_its_configured_endpoint(self) -> None:
        from pydantic_ai import Agent

        from app.agents.profile_pricing import PriceRequiredModel

        model_id = "openai/gpt-4o@eu"

        def respond(request: httpx2.Request) -> httpx2.Response:
            assert str(request.url) == "https://router.eu.requesty.ai/v1/chat/completions"
            assert request.headers["Authorization"] == "Bearer test-only"
            assert json.loads(request.content)["model"] == model_id
            return httpx2.Response(
                200,
                json={
                    "id": "requesty-test-response",
                    "object": "chat.completion",
                    "created": 1,
                    "model": model_id,
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": "Hello"},
                        }
                    ],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
                },
            )

        model = build_model(
            ResolvedCredential(
                provider="requesty",
                secret=ApiKeySecret(api_key="test-only"),
                base_url="https://router.eu.requesty.ai/v1",
            ),
            model_id,
        )
        assert isinstance(model, PriceRequiredModel)
        chat_model = model.wrapped
        assert isinstance(chat_model, OpenAIChatModel)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
            chat_model._provider._client = chat_model.client.with_options(
                http_client=client, max_retries=0
            )
            result = await Agent(model).run("Say hello")
        assert result.output == "Hello"
        assert result.response.provider_name == "requesty"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("settings", "title"),
        [(None, "AgenticOS"), ({"extra_headers": {"X-Title": "Mine"}}, "Mine")],
    )
    async def test_trustedrouter_is_told_the_application_name(
        self, settings: ModelSettings | None, title: str
    ) -> None:
        from pydantic_ai import Agent

        from app.agents.profile_pricing import PriceRequiredModel

        model_id = "anthropic/claude-sonnet-5.5"
        received: list[httpx2.Request] = []

        def respond(request: httpx2.Request) -> httpx2.Response:
            received.append(request)
            return httpx2.Response(
                200,
                json={
                    "id": "trustedrouter-test-response",
                    "object": "chat.completion",
                    "created": 1,
                    "model": model_id,
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": "Hello"},
                        }
                    ],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
                },
            )

        model = build_model(
            ResolvedCredential(provider="trustedrouter", secret=ApiKeySecret(api_key="test-only")),
            model_id,
        )
        assert isinstance(model, PriceRequiredModel)
        chat_model = model.wrapped
        assert isinstance(chat_model, OpenAIChatModel)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
            chat_model._provider._client = chat_model.client.with_options(
                http_client=client, max_retries=0
            )
            result = await Agent(model, model_settings=settings).run("Say hello")
        assert result.output == "Hello"
        assert result.response.provider_name == "trustedrouter"
        (request,) = received
        assert str(request.url) == "https://api.trustedrouter.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-only"
        assert request.headers["X-Title"] == title
        assert json.loads(request.content)["model"] == model_id

    @pytest.mark.anyio
    async def test_aiapi_network_does_not_send_the_deployments_openai_settings(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.agents.profile_pricing import PriceRequiredModel

        monkeypatch.setenv("OPENAI_ORG_ID", "org-other")
        monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-other")
        monkeypatch.setenv(
            "OPENAI_CUSTOM_HEADERS", "Authorization: Bearer other\nX-Other-Service: other"
        )
        received: list[httpx2.Request] = []

        def respond(request: httpx2.Request) -> httpx2.Response:
            received.append(request)
            return httpx2.Response(200, json={"object": "list", "data": []})

        model = build_model(
            ResolvedCredential(provider="aiapi_network", secret=ApiKeySecret(api_key="test-only")),
            "deepseek-v4.1-flash",
        )
        assert isinstance(model, PriceRequiredModel)
        chat_model = model.wrapped
        assert isinstance(chat_model, OpenAIChatModel)
        monkeypatch.setattr(
            chat_model.client,
            "_client",
            httpx2.AsyncClient(
                transport=httpx2.MockTransport(respond), base_url=chat_model.client.base_url
            ),
        )
        await chat_model.client.models.list()

        (request,) = received
        assert request.headers["Authorization"] == "Bearer test-only"
        for name in ("OpenAI-Organization", "OpenAI-Project", "X-Other-Service"):
            assert name not in request.headers

    def test_minimax_does_not_accept_a_keyless_profile(self) -> None:
        with pytest.raises(BadRequestError, match="MiniMax requires a vault API key"):
            build_model(ResolvedCredential(provider="minimax", secret=NoSecret()), "MiniMax-M3")

    @pytest.mark.anyio
    async def test_minimax_completes_a_tool_round_trip_on_its_compatible_api(self) -> None:
        from pydantic_ai import Agent

        requests: list[httpx2.Request] = []

        def lookup() -> str:
            return "verified lookup result"

        def respond(request: httpx2.Request) -> httpx2.Response:
            requests.append(request)
            message = (
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "lookup", "arguments": "{}"},
                        }
                    ],
                }
                if len(requests) == 1
                else {"role": "assistant", "content": "Lookup completed"}
            )
            return httpx2.Response(
                200,
                json={
                    "id": "minimax-response",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "MiniMax-M3.1-Flash",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls" if len(requests) == 1 else "stop",
                            "message": message,
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                },
            )

        model = build_model(
            ResolvedCredential(provider="minimax", secret=ApiKeySecret(api_key="minimax-plan-key")),
            "MiniMax-M3.1-Flash",
        )
        assert isinstance(model, OpenAIChatModel)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
            model._provider._client = model.client.with_options(http_client=client, max_retries=0)
            result = await Agent(model, tools=[lookup]).run("Look up the result")
        assert result.output == "Lookup completed"
        assert len(requests) == 2
        assert all(str(r.url) == "https://api.minimax.io/v1/chat/completions" for r in requests)
        assert all(r.headers["Authorization"] == "Bearer minimax-plan-key" for r in requests)
        assert b"verified lookup result" in requests[1].content
        assert result.response.provider_name == "minimax"

    @pytest.mark.parametrize(
        ("provider", "default"),
        [
            ("kimi_code", "https://api.kimi.ai/coding/v1/"),
            ("alibaba_coding_plan", "https://coding-intl.dashscope.aliyuncs.com/v1/"),
            ("opencode_go", "https://opencode.ai/inference/go/openai/v1/"),
            ("ollama_cloud", "https://ollama.com/v1/"),
            ("cliproxyapi", "http://cliproxyapi:8317/v1/"),
            ("nous_portal", "https://inference-api.nousresearch.com/v1/"),
            ("inception", "https://api.inceptionlabs.ai/v1/"),
            ("cline", "https://api.cline.bot/api/v1/"),
            ("martllm", "https://api.martllm.com/v1/"),
            ("requesty", "https://router.requesty.ai/v1/"),
            ("atlara", "https://api.atlara.ai/v1/"),
            ("straitly", "https://api.straitly.ai/v1/"),
            ("bf16", "https://api.bf16.ai/v1/"),
            ("worldrouter", "https://inference-api.worldrouter.ai/v1/"),
            ("cheaper_inference", "https://api.cheaperinference.com/v1/"),
            ("hopscotch", "https://api.hopscotchlabs.ai/v1/"),
            ("voight", "https://gateway.voight.xyz/v1/"),
            ("nodecode", "https://api.nodecode.ai/v1/"),
            ("trustedrouter", "https://api.trustedrouter.com/v1/"),
            ("xindu", "https://xindu.xyz/v1/"),
            ("aiapi_network", "https://api.aiapi.network/v1/"),
            ("chutes", "https://llm.chutes.ai/v1/"),
            ("synthetic", "https://api.synthetic.new/openai/v1/"),
        ],
    )
    def test_subscription_plan_keys_reach_their_plans_endpoint_under_their_own_identity(
        self, provider: str, default: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.agents.model_resolver import PROVIDERS
        from app.agents.profile_pricing import PriceRequiredModel
        from app.services.model_catalog import CUSTOM_LISTINGS, LISTINGS

        monkeypatch.setenv("OPENAI_API_KEY", "unrelated-openai-key")
        needs_profile_rates = provider in {
            "martllm",
            "requesty",
            "atlara",
            "straitly",
            "bf16",
            "cheaper_inference",
            "worldrouter",
            "hopscotch",
            "voight",
            "nodecode",
            "trustedrouter",
            "xindu",
            "aiapi_network",
        }
        model = build_model(
            ResolvedCredential(provider=provider, secret=ApiKeySecret(api_key="plan-key")), "m"
        )
        if needs_profile_rates:
            assert isinstance(model, PriceRequiredModel)
            model = model.wrapped
        assert isinstance(model, OpenAIChatModel)
        assert str(model.client.base_url) == default and model.client.api_key == "plan-key"
        assert model.system == provider
        regional = build_model(
            ResolvedCredential(
                provider=provider,
                secret=ApiKeySecret(api_key="plan-key"),
                base_url="https://regional.example/v1",
            ),
            "m",
        )
        if needs_profile_rates:
            assert isinstance(regional, PriceRequiredModel)
            regional = regional.wrapped
        assert isinstance(regional, OpenAIChatModel)
        assert str(regional.client.base_url) == "https://regional.example/v1/"
        # Public catalogs keep the key for runs only.
        public = provider in {"nodecode", "trustedrouter"}
        assert (LISTINGS[provider].auth_header is None) is public
        assert LISTINGS[provider].auth_template == ("{key}" if public else "Bearer {key}")
        assert CUSTOM_LISTINGS[provider] is not public
        with pytest.raises(
            BadRequestError, match=re.escape(f"{PROVIDERS[provider].name} requires a vault")
        ):
            build_model(ResolvedCredential(provider=provider, secret=NoSecret()), "m")

    @pytest.mark.anyio
    async def test_xindu_uses_responses_with_the_selected_key_and_model(self) -> None:
        from pydantic_ai import Agent

        from app.agents.profile_pricing import PriceRequiredModel

        model_id = "gpt-6.3-astra"

        def respond(request: httpx2.Request) -> httpx2.Response:
            assert request.method == "POST"
            assert str(request.url) == "https://xindu.xyz/v1/responses"
            assert request.headers["Authorization"] == "Bearer selected-key"
            body = json.loads(request.content)
            assert body["model"] == model_id
            assert body["store"] is False
            return httpx2.Response(
                200,
                json={
                    "id": "resp_test",
                    "object": "response",
                    "created_at": 1,
                    "model": model_id,
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "id": "msg_test",
                            "role": "assistant",
                            "status": "completed",
                            "content": [
                                {"type": "output_text", "text": "Hello", "annotations": []}
                            ],
                        }
                    ],
                    "usage": {"input_tokens": 2, "output_tokens": 1, "total_tokens": 3},
                },
            )

        credential = ResolvedCredential(
            provider="xindu",
            secret=ApiKeySecret(api_key="selected-key"),
            api=PROVIDERS["xindu"].default_api(None),
        )
        model = build_model(credential, model_id)
        assert isinstance(model, PriceRequiredModel)
        responses = model.wrapped
        assert isinstance(responses, OpenAIResponsesModel)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
            responses._provider._client = responses.client.with_options(
                http_client=client, max_retries=0
            )
            result = await Agent(model).run("Say hello")
        assert result.output == "Hello"
        assert result.response.provider_name == "xindu"

    def test_worldrouter_preserves_the_catalog_routing_suffix_for_inference(self) -> None:
        credential = ResolvedCredential(
            provider="worldrouter", secret=ApiKeySecret(api_key="test-key")
        )
        model_id = "sonnet-4-6:value-lite"
        assert build_model(credential, model_id).model_name == model_id

    def test_plan_usage_is_never_priced_as_metered_api_tokens(self) -> None:
        from pydantic_ai.usage import RequestUsage

        from app.agents.capabilities.budget._capability import price_request

        usage = RequestUsage(input_tokens=1000, output_tokens=1000)
        for provider in (
            "kimi_code",
            "alibaba_coding_plan",
            "opencode_go",
            "ollama_cloud",
            "cliproxyapi",
        ):
            assert price_request(usage, "qwen3-coder-plus", provider) is None

    def test_minimax_uses_its_own_history_identity_and_selected_key(self) -> None:
        credential = ResolvedCredential(
            provider="minimax", secret=ApiKeySecret(api_key="minimax-plan-key")
        )
        model = build_model(credential, "MiniMax-M3.1-Flash")
        assert isinstance(model, OpenAIChatModel)
        assert str(model.client.base_url) == "https://api.minimax.io/v1/"
        assert model.client.api_key == "minimax-plan-key"
        assert model.system == "minimax"
        assert model._provider.canonical_system == "minimax"

    def test_minimax_custom_endpoint_is_used_without_openai_credentials(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "unrelated-openai-key")
        credential = ResolvedCredential(
            provider="minimax",
            secret=ApiKeySecret(api_key="regional-plan-key"),
            base_url="https://api.minimaxi.com/v1",
        )
        model = build_model(credential, "MiniMax-M3.1-Flash")
        assert isinstance(model, OpenAIChatModel)
        assert str(model.client.base_url) == "https://api.minimaxi.com/v1/"
        assert model.client.api_key == "regional-plan-key"

    @pytest.mark.parametrize(
        "endpoint",
        ["https://api.z.ai/api/coding/paas/v4", "https://open.bigmodel.cn/api/coding/paas/v4"],
    )
    def test_zai_coding_plan_keeps_the_selected_endpoint(self, endpoint: str) -> None:
        assert PROVIDERS["zai"].supports_base_url
        credential = ResolvedCredential(
            provider="zai", secret=ApiKeySecret(api_key="coding-plan-key"), base_url=endpoint
        )
        model = build_model(credential, "glm-5")
        assert isinstance(model, OpenAIChatModel)
        assert str(model.client.base_url) == endpoint + "/"

    def test_zai_without_an_endpoint_keeps_pay_per_token_api(self) -> None:
        credential = ResolvedCredential(
            provider="zai", secret=ApiKeySecret(api_key="regular-api-key")
        )
        model = build_model(credential, "glm-5")
        assert isinstance(model, OpenAIChatModel)
        assert str(model.client.base_url) == "https://api.z.ai/api/paas/v4/"

    @pytest.mark.parametrize("provider_id", sorted(PROVIDERS))
    def test_every_selectable_provider_actually_builds_a_model(self, provider_id):
        """The invariant a hand-written registry used to give, kept after inference.

        A provider in the catalog but not constructible is a dead option in the
        Builder's dropdown that only fails once somebody has stored a key for
        it. This constructs each one with a credential of the shape it declares
        - which is also what proves the declaration is right.
        """
        spec = PROVIDERS[provider_id]
        # OpenRouter is the one provider that rejects a bare model id, and does
        # so in the constructor rather than at request time.
        model = "openai/gpt-4.1" if provider_id == "openrouter" else "some-model"
        # A subscription-accounts credential reaches a client only once bound
        # to a person's gateway scope, as a key and an endpoint.
        credential = ResolvedCredential(
            provider=provider_id,
            secret=ApiKeySecret(api_key="gateway-token")
            if spec.personal_gateway
            else secret_for(spec),
            base_url="https://gateway.example.com"
            if spec.supports_base_url or spec.personal_gateway
            else None,
            credential_source=VaultCodexCredentials(
                organization_id=uuid.uuid4(), secret_id=uuid.uuid4()
            ),
            chatgpt_source=VaultChatGPTCredentials(
                organization_id=uuid.uuid4(), secret_id=uuid.uuid4(), generation=uuid.uuid4()
            )
            if provider_id == "openai_chatgpt"
            else None,
        )
        assert build_model(credential, model) is not None

    @pytest.mark.parametrize("provider_id", ["openai", "ollama", "litellm"])
    def test_a_local_endpoint_builds_with_no_credential_at_all(self, provider_id):
        """The point of `keyless`: a model server on your own network has no key."""
        credential = ResolvedCredential(
            provider=provider_id, secret=NoSecret(), base_url="http://localhost:11434/v1"
        )
        assert build_model(credential, "llama3.2") is not None

    def test_the_three_odd_credential_shapes_are_declared_as_such(self):
        """An AWS key pair is not an API key, and the catalog has to say so.

        If these ever collapse back to `api_key`, the credential form asks for
        one string and the resulting credential fails at the first run.
        """
        assert PROVIDERS["azure"].secret_kind is SecretKind.AZURE_OPENAI
        assert PROVIDERS["bedrock"].secret_kind is SecretKind.AWS_CREDENTIALS
        assert PROVIDERS["google_cloud"].secret_kind is SecretKind.GCP_SERVICE_ACCOUNT

    def test_a_chatgpt_sign_in_builds_the_codex_model_on_its_vault_source(self):
        """The Codex backend, reading and rotating its tokens through the vault."""
        from pydantic_ai.models.openai_codex import OpenAICodexModel

        source = VaultCodexCredentials(organization_id=uuid.uuid4(), secret_id=uuid.uuid4())
        credential = ResolvedCredential(
            provider="openai_codex", secret=codex_secret(), credential_source=source
        )
        model = build_model(credential, "gpt-5.6-luna")

        assert isinstance(model, OpenAICodexModel)
        assert model._provider._credential_source is source

    def test_a_chatgpt_sign_in_with_nowhere_to_store_its_rotation_is_refused(self):
        """Built from the pair alone, its first refresh would retire the stored token.

        The next run would then find the vault holding a refresh token the
        authorization server has already spent, so this refuses instead.
        """
        credential = ResolvedCredential(provider="openai_codex", secret=codex_secret())
        with pytest.raises(BadRequestError, match="rotated tokens"):
            build_model(credential, "gpt-5.6-luna")

    @pytest.mark.parametrize(
        ("provider_id", "api", "wrapper"),
        [
            ("openai", "chat", OpenAIChatModel),
            ("openai", "responses", OpenAIResponsesModel),
            ("azure", "chat", OpenAIChatModel),
            ("azure", "responses", OpenAIResponsesModel),
        ],
    )
    def test_the_profile_api_picks_the_wrapper(self, provider_id, api, wrapper):
        """Neither API is right for every endpoint, so the profile's choice decides.

        OpenAI's newest models answer Chat Completions with a 400, and most
        OpenAI-compatible servers implement nothing else.
        """
        credential = ResolvedCredential(
            provider=provider_id, secret=secret_for(PROVIDERS[provider_id]), api=api
        )
        assert type(build_model(credential, "gpt-6-luna")) is wrapper

    def test_no_api_builds_chat_on_a_provider_that_serves_both(self):
        """`None` is what a provider with one API carries; it never infers Responses.

        `infer_model("openai:...")` would, which would make every vLLM / LM Studio
        endpoint without a stored choice fail.
        """
        credential = ResolvedCredential(
            provider="openai", secret=NoSecret(), base_url="http://vllm:8000/v1"
        )
        assert type(build_model(credential, "llama3.2")) is OpenAIChatModel

    @pytest.mark.security
    def test_a_responses_model_does_not_store_responses_with_the_provider(self):
        """Responses stores every response on OpenAI's side by default; Chat does not.

        Moving a profile to Responses must not start keeping its conversations
        with the provider. It is the model's own setting, so a profile's
        `openai_store` still overrides it.
        """
        credential = ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-test-key"), api="responses"
        )
        assert build_model(credential, "gpt-6-luna").settings == {"openai_store": False}

    def test_a_claude_model_through_openrouter_names_no_cache_ttl(self):
        """Bedrock, one of the hosts OpenRouter routes Claude to, refuses `ttl`.

        Sent, the Architect failed with "cache_control.ephemeral.ttl: Extra inputs
        are not permitted" whenever OpenRouter picked Bedrock. The breakpoint
        itself stays: the prompt is still cached, for the default five minutes.
        """
        credential = ResolvedCredential(
            provider="openrouter", secret=ApiKeySecret(api_key="sk-or-test")
        )
        built = build_model(credential, "anthropic/claude-opus-4.1")
        assert isinstance(built, OpenRouterCostModel)
        model = built.wrapped

        assert isinstance(model, OpenRouterModel)
        assert model.profile.get("openrouter_supports_cache_control") is True
        assert model._build_cache_control("5m") == {"type": "ephemeral"}

    def test_openrouter_custom_endpoint_keeps_native_cache_and_transport(self):
        credential = ResolvedCredential(
            provider="openrouter",
            secret=ApiKeySecret(api_key="sk-or-test"),
            base_url="https://eu.openrouter.ai/api/v1",
        )
        built = build_model(credential, "anthropic/claude-opus-4.1")
        assert isinstance(built, OpenRouterCostModel)
        model = built.wrapped
        assert isinstance(model, OpenRouterModel)
        assert str(model.client.base_url) == "https://eu.openrouter.ai/api/v1/"
        assert model.profile.get("openrouter_supports_cache_control") is True
        assert model._build_cache_control("5m") == {"type": "ephemeral"}

    @pytest.mark.parametrize(
        ("provider_id", "base_url", "expected"),
        [
            ("openai", None, "responses"),
            ("openai", "https://eu.api.openai.com/v1", "chat"),
            ("xindu", None, "responses"),
            ("xindu", "https://gateway.example/v1", "chat"),
            ("azure", None, "chat"),
            ("anthropic", None, None),
            ("anthropic", "https://gateway.example.com", None),
        ],
    )
    def test_the_default_api_follows_the_endpoint(self, provider_id, base_url, expected):
        """OpenAI's own endpoint defaults to Responses, a `base_url` to Chat.

        A default only: a regional OpenAI endpoint is a `base_url` that serves
        Responses, which is why the profile stores a choice instead.
        """
        assert PROVIDERS[provider_id].default_api(base_url) == expected

    def test_generation_and_native_decision_apis_are_explicit_choices(self):
        offering = {spec.id: spec.apis for spec in PROVIDERS.values() if spec.apis}
        assert offering == {
            "openai": ("responses", "chat", "decisions"),
            "openai_chatgpt": ("responses",),
            "google": ("chat", "interactions", "decisions"),
            "openrouter": ("chat", "decisions"),
            "typesafe": ("decisions",),
            "system-one": ("decisions",),
            "azure": ("responses", "chat"),
            "stav": ("responses", "chat"),
            "xindu": ("responses", "chat"),
            "openai_compatible": ("chat",),
        }

    def test_only_stav_takes_its_api_from_the_model(self):
        assert [spec.id for spec in PROVIDERS.values() if spec.api_from_model] == ["stav"]

    @pytest.mark.parametrize(
        ("surfaces", "api"),
        [
            (("chat", "messages", "responses"), "chat"),
            (("responses",), "responses"),
            (("messages",), None),
            ((), None),
        ],
    )
    def test_the_model_s_listing_names_the_api(self, surfaces, api):
        from app.agents.model_resolver import api_for_model

        assert api_for_model(surfaces) == api

    def test_only_stav_offers_a_region(self):
        offering = {spec.id: spec.regions for spec in PROVIDERS.values() if spec.regions}
        assert offering == {"stav": ("eu", "eea", "global")}

    def test_the_catalog_is_ordered_for_a_stable_picker(self):
        names = [spec.name for spec in provider_catalog()]
        assert names == sorted(names, key=str.lower)

    def test_unknown_provider_fails_loudly(self):
        credential = ResolvedCredential(
            provider="myprovider", secret=ApiKeySecret(api_key="sk-test-key")
        )
        with pytest.raises(BadRequestError) as exc:
            build_model(credential, "some-model")
        assert exc.value.details is not None
        assert "supported" in exc.value.details

    @pytest.mark.security
    def test_a_secret_that_is_not_a_provider_credential_is_refused(self):
        """A GitHub OAuth App credential cannot authenticate a model provider.

        Its kind is storable but is not any provider's `secret_kind`, so it can
        only reach the resolver through a mis-wired profile - and coercing its
        client secret into an `api_key` argument would fail far from the cause.
        """
        credential = ResolvedCredential(
            provider="openai",
            secret=GithubOAuthAppSecret(
                client_id="Iv1.0123456789abcdef", client_secret="ghs-live-4242"
            ),
        )
        with pytest.raises(BadRequestError, match="cannot authenticate"):
            build_model(credential, "some-model")

    def test_out_of_scope_provider_names_are_not_offered(self):
        """Three names Pydantic AI knows that a model profile cannot point at.

        `gateway` is a routing prefix rather than a provider, and the other two
        are not chat providers. Listing them would put options in the dropdown
        that cannot produce a working agent.
        """
        assert not {"gateway", "bedrock-mantle", "sentence-transformers"} & set(PROVIDERS)


class TestProfileCreation:
    @pytest.mark.anyio
    async def test_bare_openrouter_model_id_is_rejected(self):
        """Caught at configuration time, not as a ValueError mid-run."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="OR",
                provider="openrouter",
                model="gpt-4.1",
                secret_id=uuid.uuid4(),
            )
        assert "namespaced" in exc.value.message

    @pytest.mark.anyio
    async def test_a_bare_model_id_names_the_field_and_is_not_posted_back(self):
        """It used to answer `details={"model": model}`.

        Which is the caller's own submission in a response body and in the log
        line the handler writes beside it, and a shape `fieldProblems` reads
        nowhere - so the form showed a sentence and marked nothing (#898).

        The id refused here is deliberately not the one the message offers as
        an example, so the second assertion is about what was submitted rather
        than about a substring of our own copy."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="OR",
                provider="openrouter",
                model="gpt-5",
                secret_id=uuid.uuid4(),
            )

        assert exc.value.details == {"fields": [{"field": "model", "message": exc.value.message}]}
        assert "gpt-5" not in repr(exc.value.details)

    @pytest.mark.anyio
    async def test_a_provider_with_no_catalog_entry_cannot_become_a_profile(self):
        """A profile the platform cannot construct is a dead option in every picker."""
        with (
            patch(
                "app.services.model_profile.credential_repo.create_profile", new=AsyncMock()
            ) as create,
            pytest.raises(BadRequestError) as refused,
        ):
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="x",
                provider="myprovider",
                model="some-model",
                secret_id=uuid.uuid4(),
            )

        assert refused.value.details == {"supported": sorted(PROVIDERS)}
        assert create.await_count == 0

    @pytest.mark.anyio
    async def test_a_taken_label_is_a_conflict_rather_than_a_crash(self):
        """Same unguarded constraint as on credentials, same 500 it produced.

        A model is chosen by its label in the Builder's dropdown, so this is
        the label collision people actually hit - two keys for one provider,
        both named after the provider.
        """
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile_by_label",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile", new=AsyncMock()
            ) as create,
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="openai default",
                provider="openai",
                model="gpt-4.1",
                secret_id=uuid.uuid4(),
            )

        assert refused.value.status_code == 409
        assert refused.value.details == {"label": "openai default"}
        assert create.await_count == 0
        assert "openai default" in refused.value.message
        assert "name this one for what makes it different" in refused.value.message

    @pytest.mark.anyio
    async def test_a_profile_is_written_with_its_key_and_audited(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        fallback_id = uuid.uuid4()

        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()) as audit,
        ):
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="Prod",
                custom_pricing=None,
                provider="openai",
                model="gpt-4.1",
                secret_id=secret.id,
                params={"temperature": 0.2},
                fallback_profile_ids=[fallback_id],
            )

        written = create.call_args.kwargs
        assert written["organization_id"] == ctx.organization_id
        assert written["secret_id"] == secret.id
        assert written["params"] == {"temperature": 0.2}
        # Stored as strings because the column is JSON, not a foreign key.
        assert written["fallback_profile_ids"] == [str(fallback_id)]
        # A profile that is not the default must not disturb the one that is.
        assert audit.call_args.kwargs["action"] == "model_profile.created"
        assert audit.call_args.kwargs["details"] == {
            "label": "Prod",
            "provider": "openai",
            "model": "gpt-4.1",
        }

    @pytest.mark.anyio
    async def test_deleting_a_profile_from_another_organization_is_not_found(self):
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=None),
            ) as get,
            patch("app.services.model_profile.credential_repo.delete_profile") as delete,
            patch("app.services.model_profile.record_audit", new=AsyncMock()) as audit,
            patch(_LIVE_EVALS, new=AsyncMock(return_value=0)),
            pytest.raises(NotFoundError) as refused,
        ):
            ctx = _ctx()
            await ModelProfileService(_db()).delete_profile(ctx, uuid.uuid4())

        assert get.await_args.kwargs == {"organization_id": ctx.organization_id, "for_update": True}
        delete.assert_not_called()
        assert audit.await_count == 0
        assert "Model profile not found" in refused.value.message

    @pytest.mark.anyio
    async def test_a_deleted_profile_leaves_a_trail(self):
        ctx = _ctx()
        profile = _profile(ctx)

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.agent_repo.naming_model_profile",
                new=AsyncMock(return_value=[]),
            ) as users,
            patch(
                "app.services.model_profile.credential_repo.delete_profile",
                new=AsyncMock(return_value=True),
            ) as delete,
            patch(
                "app.services.model_profile.organization_repo.stop_proactivity_on",
                new=AsyncMock(),
            ) as stop,
            patch("app.services.model_profile.record_audit", new=AsyncMock()) as audit,
            patch(_LIVE_EVALS, new=AsyncMock(return_value=0)),
        ):
            await ModelProfileService(_db()).delete_profile(ctx, profile.id)

        assert users.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "profile_id": profile.id,
        }
        assert delete.call_args.kwargs["organization_id"] == ctx.organization_id
        # Proactivity running on it is switched off with it, not left "on" with no
        # model to run on (Codex on #2324).
        assert stop.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "model_profile_id": profile.id,
        }
        assert audit.call_args.kwargs["action"] == "model_profile.deleted"
        assert audit.call_args.kwargs["target_id"] == str(profile.id)


def _agent(ctx, name: str, *, status: str = "published") -> MagicMock:
    agent = MagicMock()
    agent.id = uuid.uuid4()
    agent.organization_id = ctx.organization_id
    agent.name = name
    agent.status = status
    return agent


class TestAModelInUseIsNotDeleted:
    """Deleting the profile agents run on left each of them without a model (#2478)."""

    async def _delete(self, ctx, profile, users, visible):
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.agent_repo.naming_model_profile",
                new=AsyncMock(return_value=users),
            ),
            patch(
                "app.services.model_profile.AuthorizationService.accessible_ids",
                new=AsyncMock(return_value={agent.id for agent in visible}),
            ),
            patch("app.services.model_profile.credential_repo.delete_profile") as delete,
            patch(
                "app.services.model_profile.organization_repo.stop_proactivity_on",
                new=AsyncMock(),
            ) as stop,
            patch("app.services.model_profile.record_audit", new=AsyncMock()) as audit,
            pytest.raises(InUseError) as refused,
        ):
            await ModelProfileService(_db()).delete_profile(ctx, profile.id)
        # Nothing is touched on a refusal: not the row, not proactivity, not the log.
        delete.assert_not_called()
        stop.assert_not_awaited()
        audit.assert_not_awaited()
        return refused.value

    @pytest.mark.anyio
    async def test_the_refusal_names_every_agent_on_it(self):
        ctx = _ctx()
        profile = _profile(ctx)
        users = [_agent(ctx, "Helpdesk"), _agent(ctx, "Researcher")]

        refusal = await self._delete(ctx, profile, users, visible=users)

        assert refusal.status_code == 409
        assert refusal.code == "IN_USE"
        assert "used by 2 agents: Helpdesk, Researcher" in refusal.message
        assert refusal.details == {
            "profile_id": str(profile.id),
            "agents": [{"id": agent.id, "name": agent.name, "archived": False} for agent in users],
            "hidden_agents": 0,
        }

    @pytest.mark.anyio
    async def test_an_agent_the_caller_cannot_see_is_counted_not_named(self):
        ctx = _ctx()
        profile = _profile(ctx)
        seen, private = _agent(ctx, "Helpdesk"), _agent(ctx, "Private payroll")

        refusal = await self._delete(ctx, profile, [seen, private], visible=[seen])

        assert "Private payroll" not in refusal.message
        assert "used by 2 agents: Helpdesk and 1 you cannot see" in refusal.message
        assert refusal.details["agents"] == [{"id": seen.id, "name": "Helpdesk", "archived": False}]
        assert refusal.details["hidden_agents"] == 1

    @pytest.mark.anyio
    async def test_an_archived_agent_is_marked_with_what_to_do_about_it(self):
        """An archived agent cannot publish, so "move them" alone is advice it
        cannot follow where it is (#2478)."""
        ctx = _ctx()
        profile = _profile(ctx)
        live, old = _agent(ctx, "Helpdesk"), _agent(ctx, "Old helpdesk", status="archived")

        refusal = await self._delete(ctx, profile, [live, old], visible=[live, old])

        assert refusal.message.endswith(
            "1 of them is archived: delete those, or restore and move them."
        )
        assert [agent["archived"] for agent in refusal.details["agents"]] == [False, True]

    @pytest.mark.anyio
    async def test_only_hidden_agents_still_refuse_without_naming_any(self):
        ctx = _ctx()
        profile = _profile(ctx)

        refusal = await self._delete(ctx, profile, [_agent(ctx, "Secret")], visible=[])

        assert refusal.message.startswith("Model 'Test profile' is used by 1 agent. Move")
        assert refusal.details["agents"] == []
        assert refusal.details["hidden_agents"] == 1


_STORED = object()


class TestEditingAProfileInPlace:
    """A key or endpoint change keeps the id every agent names (#2478)."""

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("setting", ["extra_body", "extra_headers"])
    @pytest.mark.parametrize("scoped_key", [False, True])
    async def test_changing_priced_transport_settings_requires_budget_authority(
        self, setting: str, scoped_key: bool
    ) -> None:
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER if scoped_key else OrgRoleName.BUILDER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset({Perm.CONNECTIONS_MANAGE.value}) if scoped_key else None,
            deployment_admin_granted=False,
        )
        profile = _profile(ctx, api="chat")
        profile.custom_pricing = {"input": "0", "output": "0"}
        transport = (
            {"model": "expensive-model"}
            if setting == "extra_body"
            else {"Authorization": "Bearer replacement-test-key"}
        )
        with pytest.raises(AuthorizationError, match="budgets:manage"):
            await self._update(ctx, profile, {"params": {setting: transport}})

        profile.params = {setting: transport}
        with pytest.raises(AuthorizationError, match="budgets:manage"):
            await self._update(ctx, profile, {"params": {}})

        _, update, _, _ = await self._update(
            ctx, profile, {"params": {setting: transport, "temperature": 0.5}}
        )
        assert update.await_args.kwargs["update_data"] == {
            "params": {setting: transport, "temperature": 0.5}
        }

        _, update, _, _ = await self._update(_ctx(ctx.organization_id), profile, {"params": {}})
        assert update.await_args.kwargs["update_data"] == {"params": {}}

    async def _update(self, ctx, profile, changes, *, secret=_STORED, visible=True, taken=None):
        if secret is _STORED:
            # The key the profile already has, visible to the caller unless a test
            # says otherwise - an endpoint change looks it up again.
            secret = _vault_secret(
                ctx,
                purpose=profile.provider,
                endpoints=[url for url in (profile.base_url, changes.get("base_url")) if url],
            )
            secret.id = profile.secret_id
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.credential_repo.get_profile_by_label",
                new=AsyncMock(return_value=taken),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.AuthorizationService.authorize",
                new=AsyncMock(
                    return_value=Decision(Reason.ALLOWED)
                    if visible
                    else Decision(Reason.NOT_ADMITTED)
                ),
            ) as access,
            patch(
                "app.services.model_profile.credential_repo.update_profile",
                new=AsyncMock(side_effect=lambda _db, **kwargs: kwargs["profile"]),
            ) as update,
            patch("app.services.model_profile.record_audit", new=AsyncMock()) as audit,
        ):
            result = await ModelProfileService(_db()).update_profile(
                ctx, profile.id, ModelProfileUpdate.model_validate(changes)
            )
        return result, update, audit, access

    @pytest.mark.anyio
    async def test_a_new_region_is_written_onto_the_same_profile(self):
        ctx = _ctx()
        profile = _profile(ctx, provider="stav", api="chat", region="eu")

        result, update, audit, _ = await self._update(ctx, profile, {"region": "global"})

        assert result is profile
        assert update.await_args.kwargs["update_data"] == {"region": "global"}
        assert audit.await_args.kwargs["details"] == {"fields": ["region"]}

    @pytest.mark.anyio
    async def test_a_cleared_region_is_stored_as_the_default(self):
        ctx = _ctx()
        profile = _profile(ctx, provider="stav", api="chat", region="global")

        _, update, _, _ = await self._update(ctx, profile, {"region": None})

        assert update.await_args.kwargs["update_data"] == {"region": "eu"}

    @pytest.mark.anyio
    async def test_an_edit_that_names_no_region_keeps_the_stored_one(self):
        ctx = _ctx()
        profile = _profile(ctx, provider="stav", api="chat", region="eea")

        _, update, _, _ = await self._update(ctx, profile, {"label": "Stav EEA"})

        assert update.await_args.kwargs["update_data"] == {"label": "Stav EEA"}

    @pytest.mark.anyio
    async def test_a_region_on_a_provider_without_one_is_refused_on_edit(self):
        ctx = _ctx()
        profile = _profile(ctx, api="responses")

        with pytest.raises(BadRequestError):
            await self._update(ctx, profile, {"region": "eu"})

    @pytest.mark.anyio
    async def test_a_new_key_is_written_onto_the_same_profile_and_audited_by_field(self):
        ctx = _ctx()
        profile = _profile(ctx, api="responses")
        secret = _vault_secret(ctx, purpose="openai")

        result, update, audit, access = await self._update(
            ctx, profile, {"secret_id": str(secret.id)}, secret=secret
        )

        assert result is profile
        assert update.await_args.kwargs["update_data"] == {"secret_id": secret.id}
        assert update.await_args.kwargs["organization_id"] == ctx.organization_id
        assert access.await_args.args[2].row is secret
        assert audit.await_args.kwargs["action"] == "model_profile.updated"
        assert audit.await_args.kwargs["target_id"] == str(profile.id)
        # The names of what changed, never the values: an endpoint can carry
        # more than a host, and a key id says which secret moved.
        assert audit.await_args.kwargs["details"] == {"fields": ["secret_id"]}

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("binding", ["key", "endpoint", "keyless"])
    @pytest.mark.parametrize("scoped_key", [False, True])
    async def test_rebinding_a_priced_model_requires_budget_authority(
        self, binding: str, scoped_key: bool
    ) -> None:
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER if scoped_key else OrgRoleName.BUILDER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset({Perm.CONNECTIONS_MANAGE.value}) if scoped_key else None,
            deployment_admin_granted=False,
        )
        profile = _profile(ctx, api="chat", base_url="https://original.example/v1")
        profile.custom_pricing = {"input": "0", "output": "0"}
        secret = _vault_secret(
            ctx,
            purpose="openai",
            endpoints=["https://original.example/v1", "https://other.example/v1"],
        )
        if binding == "keyless":
            profile.secret_id = None
        changes = {
            "key": {"secret_id": secret.id},
            "endpoint": {"base_url": "https://other.example/v1"},
            "keyless": {"secret_id": None},
        }[binding]

        with pytest.raises(AuthorizationError, match="requires budgets:manage"):
            await self._update(ctx, profile, changes, secret=secret)

        _, update, _, _ = await self._update(
            ctx,
            profile,
            {"secret_id": profile.secret_id, "label": "New label"}
            if binding != "keyless"
            else {"label": "New label"},
        )
        assert update.await_args.kwargs["update_data"] == {"label": "New label"}

        _, update, _, _ = await self._update(
            _ctx(ctx.organization_id), profile, changes, secret=secret
        )
        assert "custom_pricing" not in update.await_args.kwargs["update_data"]

    @pytest.mark.anyio
    async def test_a_profile_from_another_organization_is_not_found(self):
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=None),
            ) as get,
            patch("app.services.model_profile.credential_repo.update_profile") as update,
            pytest.raises(NotFoundError),
        ):
            ctx = _ctx()
            await ModelProfileService(_db()).update_profile(
                ctx, uuid.uuid4(), ModelProfileUpdate(label="Mine now")
            )
        assert get.await_args.kwargs == {"organization_id": ctx.organization_id, "for_update": True}
        update.assert_not_called()

    @pytest.mark.anyio
    async def test_a_key_for_another_provider_is_refused(self):
        ctx = _ctx()
        secret = _vault_secret(ctx, purpose="anthropic")
        with pytest.raises(BadRequestError) as refused:
            await self._update(ctx, _profile(ctx), {"secret_id": str(secret.id)}, secret=secret)
        assert "for anthropic, not openai" in refused.value.message

    @pytest.mark.anyio
    @pytest.mark.parametrize("exists", [True, False])
    async def test_a_key_the_caller_cannot_see_reads_like_one_that_does_not_exist(self, exists):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                ctx,
                _profile(ctx),
                {"secret_id": str(secret.id)},
                secret=secret if exists else None,
                visible=False,
            )
        assert refused.value.message == "That key is not in this organization's vault"

    @pytest.mark.anyio
    async def test_removing_the_key_of_a_model_with_nowhere_else_to_go_is_refused(self):
        ctx = _ctx()
        with pytest.raises(BadRequestError) as refused:
            await self._update(ctx, _profile(ctx), {"secret_id": None})
        assert refused.value.details["fields"][0]["field"] == "base_url"

    @pytest.mark.anyio
    async def test_a_keyed_provider_cannot_lose_its_key(self):
        ctx = _ctx()
        profile = _profile(ctx, provider="anthropic", model="claude-opus-5")
        with pytest.raises(BadRequestError) as refused:
            await self._update(ctx, profile, {"secret_id": None})
        assert refused.value.details["fields"][0]["field"] == "secret_id"

    @pytest.mark.anyio
    async def test_a_self_hosted_model_drops_its_key_and_keeps_its_endpoint(self):
        ctx = _ctx()
        profile = _profile(
            ctx, provider="ollama", model="llama4", base_url="http://ollama:11434/v1"
        )

        _, update, _, access = await self._update(ctx, profile, {"secret_id": None})

        # Saved with no key on purpose, so a later look cannot take it for a
        # profile whose key was deleted.
        assert update.await_args.kwargs["update_data"] == {
            "secret_id": None,
            "runs_without_key": True,
        }
        access.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_edit_that_leaves_a_deleted_key_alone_keeps_it_missing(self):
        ctx = _ctx()
        # A gateway profile whose key was deleted: `ON DELETE SET NULL` cleared
        # the key and left the endpoint and `runs_without_key` false.
        profile = _profile(ctx, base_url="https://gateway.example/v1", api="chat")
        profile.secret_id = None

        _, update, _, _ = await self._update(ctx, profile, {"label": "Gateway"}, secret=None)

        # A rename says nothing about the key; marking it keyless would offer the
        # profile again and send every run to the gateway with no key.
        assert update.await_args.kwargs["update_data"] == {"label": "Gateway"}

    @pytest.mark.anyio
    async def test_an_endpoint_is_refused_for_a_provider_that_has_none(self):
        ctx = _ctx()
        profile = _profile(ctx, provider="groq", model="llama-3.3-70b-versatile")
        with pytest.raises(BadRequestError) as refused:
            await self._update(ctx, profile, {"base_url": "https://gateway.example/v1"})
        assert refused.value.details["fields"][0]["field"] == "base_url"

    @pytest.mark.anyio
    async def test_an_endpoint_with_credentials_in_it_is_refused_without_echoing_it(self):
        ctx = _ctx()
        with pytest.raises(BadRequestError) as refused:
            await self._update(ctx, _profile(ctx), {"base_url": "https://u:hunter2@gw.example/v1"})
        assert "hunter2" not in str(refused.value.details)
        assert "hunter2" not in refused.value.message

    @pytest.mark.anyio
    async def test_an_api_choice_is_refused_where_there_is_none(self):
        ctx = _ctx()
        profile = _profile(ctx, provider="anthropic", model="claude-opus-5")
        with pytest.raises(BadRequestError) as refused:
            await self._update(ctx, profile, {"api": "chat"})
        assert refused.value.details["fields"][0]["field"] == "api"

    @pytest.mark.anyio
    async def test_a_new_endpoint_rechecks_the_key_and_moves_a_default_api(self):
        ctx = _ctx()
        profile = _profile(ctx, api="responses")

        _, update, audit, access = await self._update(
            ctx, profile, {"base_url": "https://eu.api.openai.com/v1"}
        )

        # Responses was only the provider's own endpoint's default; an endpoint of
        # the caller's gets Chat Completions unless it says otherwise.
        assert update.await_args.kwargs["update_data"] == {
            "base_url": "https://eu.api.openai.com/v1",
            "api": "chat",
        }
        # The endpoint is where the key goes, so the stored key is looked up again.
        access.assert_awaited_once()
        assert audit.await_args.kwargs["details"] == {"fields": ["api", "base_url"]}

    @pytest.mark.anyio
    async def test_a_new_endpoint_for_a_key_the_caller_cannot_see_is_refused(self):
        """The endpoint is where the key is sent. Moving a model keyed by a
        colleague's private key to the caller's own host would hand them that key
        on the next run, so it is the same refusal as choosing the key."""
        ctx = _ctx()
        profile = _profile(ctx)

        with pytest.raises(BadRequestError) as refused:
            await self._update(
                ctx, profile, {"base_url": "https://attacker.example/v1"}, visible=False
            )

        assert refused.value.message == "That key is not in this organization's vault"

    @pytest.mark.anyio
    async def test_a_label_or_api_change_does_not_look_the_key_up_again(self):
        ctx = _ctx()
        profile = _profile(ctx, api="responses")

        _, update, _, access = await self._update(
            ctx, profile, {"label": "Prod", "api": "chat"}, visible=False
        )

        assert update.await_args.kwargs["update_data"] == {"label": "Prod", "api": "chat"}
        access.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_default_api_follows_a_new_endpoint_and_a_chosen_one_stays(self):
        ctx = _ctx()
        defaulted = _profile(ctx, base_url="https://gw.example/v1", api="chat")
        chosen = _profile(ctx, base_url="https://gw.example/v1", api="responses")

        _, moved, _, _ = await self._update(ctx, defaulted, {"base_url": None})
        _, kept, _, _ = await self._update(ctx, chosen, {"base_url": "https://gw2.example/v1"})

        # Chat Completions was only the gateway's default; OpenAI's own endpoint
        # gets Responses, as on creation.
        assert moved.await_args.kwargs["update_data"] == {"base_url": None, "api": "responses"}
        assert kept.await_args.kwargs["update_data"] == {"base_url": "https://gw2.example/v1"}

    @pytest.mark.anyio
    async def test_a_null_api_stores_the_default_for_the_new_endpoint(self):
        ctx = _ctx()
        profile = _profile(ctx, api="responses")

        _, update, _, _ = await self._update(
            ctx, profile, {"base_url": "http://vllm:8000/v1", "api": None}
        )

        assert update.await_args.kwargs["update_data"] == {
            "base_url": "http://vllm:8000/v1",
            "api": "chat",
        }

    @pytest.mark.anyio
    async def test_clearing_the_endpoint_keeps_an_api_that_is_already_the_native_one(self):
        ctx = _ctx()
        profile = _profile(ctx, base_url="https://gw.example/v1", api="responses")

        _, update, _, _ = await self._update(ctx, profile, {"base_url": None})

        assert update.await_args.kwargs["update_data"] == {"base_url": None}

    @pytest.mark.anyio
    async def test_a_taken_label_is_a_conflict(self):
        ctx = _ctx()
        with pytest.raises(AlreadyExistsError) as refused:
            await self._update(ctx, _profile(ctx), {"label": "Prod"}, taken=MagicMock())
        assert refused.value.details == {"label": "Prod"}

    @pytest.mark.anyio
    async def test_a_new_label_and_params_are_written(self):
        ctx = _ctx()
        profile = _profile(ctx)

        _, update, audit, _ = await self._update(
            ctx, profile, {"label": "Prod", "params": {"temperature": 0.2}}
        )

        assert update.await_args.kwargs["update_data"] == {
            "label": "Prod",
            "params": {"temperature": 0.2},
        }
        assert audit.await_args.kwargs["details"] == {"fields": ["label", "params"]}

    @pytest.mark.anyio
    async def test_an_edit_that_changes_nothing_writes_and_records_nothing(self):
        ctx = _ctx()
        profile = _profile(ctx)

        result, update, audit, _ = await self._update(
            ctx,
            profile,
            {"label": profile.label, "secret_id": str(profile.secret_id), "base_url": None},
        )

        assert result is profile
        update.assert_not_awaited()
        audit.assert_not_awaited()


class TestAProfileWithoutAKey:
    """A key deleted from the vault leaves its profiles behind with nothing to send (#2478)."""

    @pytest.mark.parametrize(
        ("provider", "secret_id", "base_url", "on_purpose", "missing"),
        [
            ("openai", None, None, False, True),
            ("anthropic", None, None, False, True),
            ("ollama", None, "http://ollama:11434/v1", True, False),
            ("openai", None, "http://vllm:8000/v1", True, False),
            # A gateway profile that had a key and lost it keeps its endpoint;
            # only the stored intent tells it from one that never needed one.
            ("openai", None, "http://gw.example/v1", False, True),
            ("anthropic", None, "https://gw.example", True, True),
            ("openai", uuid.uuid4(), None, False, False),
            ("not-a-provider", None, "http://x", True, True),
        ],
    )
    def test_the_listing_says_which_have_nothing_to_authenticate_with(
        self, provider, secret_id, base_url, on_purpose, missing
    ):
        read = ModelProfileRead(
            id=uuid.uuid4(),
            label="x",
            provider=provider,
            model="m",
            secret_id=secret_id,
            base_url=base_url,
            runs_without_key=on_purpose,
            created_at=datetime(2026, 10, 27, tzinfo=UTC),
        )
        assert read.missing_key is missing
        assert (
            lacks_key(provider, secret_id=secret_id, base_url=base_url, runs_without_key=on_purpose)
            is missing
        )

    @pytest.mark.parametrize(
        ("provider", "personal"),
        [
            ("openai_chatgpt", True),
            ("openai_codex", True),
            ("subscription_accounts", True),
            ("openai", False),
            ("ollama", False),
            ("not-a-provider", False),
        ],
    )
    def test_the_listing_says_which_run_on_a_persons_own_subscription(self, provider, personal):
        """The console prepares a starter only on a model that does not (#2535)."""
        read = ModelProfileRead(
            id=uuid.uuid4(),
            label="x",
            provider=provider,
            model="m",
            created_at=datetime(2026, 12, 3, tzinfo=UTC),
        )
        assert read.signs_in is personal
        assert is_sign_in(_profile(_ctx(), provider=provider)) is personal

    @pytest.mark.parametrize(
        ("model", "secret", "usable"),
        [("gpt-4.1", True, True), ("gpt-4.1", False, False), ("gpt-4o-mini-tts", True, False)],
    )
    def test_an_agent_runs_only_on_a_chat_model_with_a_key(self, model, secret, usable):
        ctx = _ctx()
        profile = _profile(ctx, model=model)
        if not secret:
            profile.secret_id = None
        assert usable_for_agents(profile) is usable

    @pytest.mark.anyio
    async def test_a_profile_a_live_eval_runs_on_is_kept(self):
        """Its remaining cases would otherwise answer on another model than the first."""
        ctx = _ctx()
        profile = _profile(ctx)
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.agent_repo.naming_model_profile",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.model_profile.credential_repo.delete_profile", new=AsyncMock()
            ) as delete,
            patch(_LIVE_EVALS, new=AsyncMock(return_value=2)),
            pytest.raises(ConcurrentChangeError, match="2 eval run"),
        ):
            await ModelProfileService(_db()).delete_profile(ctx, profile.id)

        delete.assert_not_awaited()

    @pytest.mark.parametrize(
        ("provider", "model", "secret", "sign_in", "choosable"),
        [
            pytest.param("openai", "gpt-4.1", True, False, True, id="keyed-chat"),
            pytest.param("openai_codex", "gpt-5.4", True, True, False, id="chatgpt-sign-in"),
            pytest.param("openai", "gpt-4.1", False, False, False, id="keyless"),
            pytest.param("openai", "gpt-4o-mini-tts", True, False, False, id="text-to-speech"),
        ],
    )
    def test_the_platform_never_chooses_a_chatgpt_sign_in_for_somebody(
        self, provider, model, secret, sign_in, choosable
    ):
        """One rule for a new agent's only model and the assistant's first publish (#2535)."""
        profile = _profile(_ctx(), model=model, provider=provider)
        if not secret:
            profile.secret_id = None
        assert is_sign_in(profile) is sign_in
        assert choosable_for_others(profile, {profile.id: profile}) is choosable


class TestAChainThatReachesASignIn:
    """A run that can reach one person's ChatGPT subscription is nobody else's to give (#2545)."""

    def test_a_sign_in_is_told_from_a_key(self):
        ctx = _ctx()
        assert is_sign_in(_profile(ctx, provider="openai_codex", model="gpt-5.4"))
        assert not is_sign_in(_profile(ctx))
        assert not is_sign_in(_profile(ctx, provider="not-a-provider"))

    @pytest.mark.parametrize("position", range(MAX_FALLBACK_DEPTH))
    def test_a_sign_in_anywhere_a_run_falls_back_to_counts(self, position):
        ctx = _ctx()
        sign_in = _profile(ctx, provider="openai_codex", model="gpt-5.4")
        keyed = [_profile(ctx) for _ in range(MAX_FALLBACK_DEPTH - 1)]
        chain = [*keyed[:position], sign_in, *keyed[position:]]
        profile = _profile(ctx, fallbacks=[fallback.id for fallback in chain])
        by_id = {p.id: p for p in [profile, *chain]}

        assert not choosable_for_others(profile, by_id)

    def test_one_past_the_depth_a_run_tries_does_not(self):
        """The runner stops at `MAX_FALLBACK_DEPTH`, so a sign-in behind it is never reached."""
        ctx = _ctx()
        keyed = [_profile(ctx) for _ in range(MAX_FALLBACK_DEPTH)]
        sign_in = _profile(ctx, provider="openai_codex", model="gpt-5.4")
        profile = _profile(ctx, fallbacks=[fallback.id for fallback in [*keyed, sign_in]])
        by_id = {p.id: p for p in [profile, *keyed, sign_in]}

        assert choosable_for_others(profile, by_id)

    def test_a_fallback_the_organization_does_not_have_does_not(self):
        """Deleted, or another organization's: a run skips it, so it is not a fallback."""
        ctx = _ctx()
        elsewhere = _profile(ctx, provider="openai_codex", model="gpt-5.4")
        profile = _profile(ctx, fallbacks=[elsewhere.id])

        assert choosable_for_others(profile, {profile.id: profile})

    def test_a_keyed_chain_does_not(self):
        ctx = _ctx()
        keyed = _profile(ctx)
        profile = _profile(ctx, fallbacks=[keyed.id])

        assert choosable_for_others(profile, {profile.id: profile, keyed.id: keyed})


class TestProfileListing:
    @pytest.mark.anyio
    async def test_only_the_callers_own_profiles_are_listed(self):
        ctx = _ctx()
        mine = _profile(ctx)

        with patch(
            "app.services.model_profile.credential_repo.list_profiles",
            new=AsyncMock(return_value=[mine]),
        ) as list_profiles:
            listed = await ModelProfileService(_db()).list_profiles(ctx)

        assert listed == [mine]
        assert list_profiles.call_args.kwargs["organization_id"] == ctx.organization_id


class TestResolution:
    @pytest.mark.anyio
    async def test_named_profile_resolves_with_its_key(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        profile = _profile(ctx, secret)

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert spec.model == "gpt-4.1"
        assert isinstance(spec.credential.secret, ApiKeySecret)
        assert spec.credential.secret.api_key.get_secret_value() == "sk-vault-abcd1234"
        assert spec.build() is not None

    def test_a_resolved_credential_masks_itself_in_a_repr(self):
        """The usual way a key escapes is a dataclass reaching a log line."""
        credential = ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-live-do-not-print")
        )
        assert "sk-live-do-not-print" not in repr(credential)

    @pytest.mark.anyio
    async def test_profile_without_a_key_fails_with_its_label(self):
        ctx = _ctx()
        profile = _profile(ctx)
        profile.secret_id = None

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            pytest.raises(BadRequestError) as exc,
        ):
            await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)
        assert "Test profile" in exc.value.message

    @pytest.mark.anyio
    async def test_a_broken_fallback_degrades_the_chain_not_the_run(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        missing_id = uuid.uuid4()
        profile = _profile(ctx, secret, fallbacks=[missing_id])

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.get_profiles_by_ids",
                new=AsyncMock(return_value={}),
            ),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert spec.fallbacks == []
        assert spec.build() is not None

    @pytest.mark.anyio
    async def test_a_profile_id_from_another_organization_is_not_found(self):
        """The lookup is org-scoped, so a foreign id reads as absent rather than forbidden."""
        profile_id = uuid.uuid4()

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError) as refused,
        ):
            await ModelProfileService(_db()).resolve(_ctx(), profile_id=profile_id)

        assert refused.value.details == {"profile_id": str(profile_id)}

    @pytest.mark.anyio
    async def test_a_usable_fallback_becomes_a_second_model_to_fail_over_to(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        fallback = _profile(ctx, secret, model="gpt-4o-mini")
        fallback.params = {"temperature": 0.9}
        profile = _profile(ctx, secret, fallbacks=[fallback.id])

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.get_profiles_by_ids",
                new=AsyncMock(return_value={fallback.id: fallback}),
            ),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert [(entry.model, entry.params) for entry in spec.fallbacks] == [
            ("gpt-4o-mini", {"temperature": 0.9})
        ]
        assert isinstance(spec.build(), FallbackModel)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "provider,model", [("openai", "gpt-4o-mini-tts"), ("openai_chatgpt", "gpt-account")]
    )
    async def test_an_unsupported_fallback_is_left_out_of_the_chain(
        self, provider: str, model: str
    ):
        """A provider failure must not hand the conversation to a model that
        cannot hold one (#2487). Publish refuses such a fallback; this covers one
        added to the profile afterwards. A custom endpoint is unknown, so kept."""
        ctx = _ctx()
        secret = _vault_secret(ctx)
        speech = _profile(ctx, secret, provider=provider, model=model)
        custom = _profile(ctx, secret, model="whisper-1", base_url="http://vllm:8000/v1")
        profile = _profile(ctx, secret, fallbacks=[speech.id, custom.id])

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.get_profiles_by_ids",
                new=AsyncMock(return_value={speech.id: speech, custom.id: custom}),
            ),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert [entry.model for entry in spec.fallbacks] == ["whisper-1"]

    @pytest.mark.anyio
    async def test_a_fallback_whose_key_is_gone_is_skipped_not_raised(self):
        """A fallback exists to survive an outage; it must not cause one itself."""
        ctx = _ctx()
        secret = _vault_secret(ctx)
        keyless = _profile(ctx)
        keyless.secret_id = None
        profile = _profile(ctx, secret, fallbacks=[keyless.id])

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.get_profiles_by_ids",
                new=AsyncMock(return_value={keyless.id: keyless}),
            ),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert spec.fallbacks == []
        assert spec.model == "gpt-4.1"

    @pytest.mark.anyio
    async def test_a_chain_longer_than_the_limit_is_cut_before_it_is_read(self):
        """Every hop costs a failed request first, so the tail is truncated, not queried."""
        ctx = _ctx()
        secret = _vault_secret(ctx)
        chain = [_profile(ctx, secret, model=f"gpt-{i}") for i in range(MAX_FALLBACK_DEPTH + 2)]
        profile = _profile(ctx, secret, fallbacks=[link.id for link in chain])

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.get_profiles_by_ids",
                new=AsyncMock(return_value={link.id: link for link in chain}),
            ) as fetch,
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert fetch.call_args.args[1] == [link.id for link in chain[:MAX_FALLBACK_DEPTH]]
        assert [entry.model for entry in spec.fallbacks] == ["gpt-0", "gpt-1", "gpt-2"]


class TestASignInIsItsOwnersAlone:
    """A ChatGPT sign-in is one person's subscription: a model shared with the
    organization must not lend everybody that person's plan."""

    @staticmethod
    def _spec(primary: ResolvedCredential, *fallbacks: ResolvedCredential) -> ModelRequestSpec:
        return ModelRequestSpec(
            profile_id=uuid.uuid4(),
            label="ChatGPT",
            provider="openai_codex",
            model="gpt-5.6",
            params={},
            credential=primary,
            secret_id=None,
            fallbacks=[ProfileFallback(fallback, "gpt-5.6") for fallback in fallbacks],
        )

    @staticmethod
    def _sign_in() -> ResolvedCredential:
        return ResolvedCredential(
            provider="openai_codex",
            secret=codex_secret(),
            credential_source=VaultCodexCredentials(
                organization_id=uuid.uuid4(), secret_id=uuid.uuid4()
            ),
        )

    @staticmethod
    def _key() -> ResolvedCredential:
        return ResolvedCredential(provider="openai", secret=ApiKeySecret(api_key="sk-test-123456"))

    async def _resolve(self, spec: ModelRequestSpec, *, sees: bool, ctx: Principal | None = None):
        with (
            patch.object(ModelProfileService, "_resolve_in", AsyncMock(return_value=spec)),
            patch.object(VaultCodexCredentials, "visible_to", AsyncMock(return_value=sees)),
        ):
            return await ModelProfileService(_db()).resolve(ctx or _ctx())

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("visibility", "owned", "allowed"),
        [
            ("org", False, True),
            ("org", True, False),
            ("private", True, False),
            ("team", False, False),
        ],
    )
    async def test_only_organization_codex_models_allow_unattended_spend(
        self, visibility: str, owned: bool, allowed: bool
    ) -> None:
        ctx = _ctx()
        secret = _vault_secret(ctx, purpose="openai_codex", value=codex_secret())
        secret.kind = SecretKind.OPENAI_CODEX.value
        secret.visibility = visibility
        secret.owner_user_id = ctx.user_id if owned else None
        profile = _profile(ctx, secret, provider="openai_codex")
        service = ModelProfileService(_db())
        with patch(
            "app.services.model_profile.organization_secret_repo.get",
            AsyncMock(return_value=secret),
        ):
            credential = await service.resolve_credential(ctx.organization_id, profile)
        spec = self._spec(credential, credential, self._sign_in())
        for caller in (
            replace(ctx, api_key_id=uuid.uuid4()),
            replace(ctx, subject_is_publisher_fallback=True),
        ):
            if allowed:
                resolved = await self._resolve(spec, sees=False, ctx=caller)
                assert [item.credential for item in resolved.fallbacks] == [credential]
            else:
                with pytest.raises(AuthorizationError):
                    await self._resolve(spec, sees=True, ctx=caller)
        with patch.object(ModelProfileService, "_resolve_in", AsyncMock(return_value=spec)):
            if allowed:
                resolved = await service.resolve_for_organization(ctx.organization_id)
                assert [item.credential for item in resolved.fallbacks] == [credential]
            else:
                with pytest.raises(BadRequestError):
                    await service.resolve_for_organization(ctx.organization_id)

    @pytest.mark.anyio
    async def test_its_owner_runs_on_it(self):
        spec = self._spec(self._sign_in())
        assert await self._resolve(spec, sees=True) is spec

    @pytest.mark.anyio
    async def test_anybody_else_is_refused_by_the_model_s_name(self):
        with pytest.raises(AuthorizationError) as exc:
            await self._resolve(self._spec(self._sign_in()), sees=False)
        assert "Model 'ChatGPT'" in exc.value.message

    @pytest.mark.anyio
    async def test_a_caller_with_no_person_behind_it_reaches_nobody_s(self):
        ctx = Principal(
            user_id=None,
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with pytest.raises(AuthorizationError):
            await self._resolve(self._spec(self._sign_in()), sees=True, ctx=ctx)

    @pytest.mark.anyio
    async def test_a_fallback_on_somebody_s_sign_in_is_left_out_of_the_chain(self):
        key = self._key()
        resolved = await self._resolve(self._spec(key, self._sign_in(), key), sees=False)
        assert [entry.credential for entry in resolved.fallbacks] == [key]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "stand_in",
        [
            {"subject_is_publisher_fallback": True},
            {"api_key_id": uuid.uuid4()},
            {"key_scopes": frozenset({Perm.AGENTS_RUN})},
            {"key_scopes": frozenset()},
        ],
        ids=[
            "visitor-as-publisher",
            "key-holder-as-issuer",
            "persisted-key-ceiling",
            "empty-key-ceiling",
        ],
    )
    @pytest.mark.security
    async def test_a_stand_in_for_somebody_else_reaches_nobody_s(self, stand_in):
        """The publisher behind a public page, or a key's issuer, is the account a
        run is billed to - not the person asking, whose subscription it is not."""
        from dataclasses import replace

        ctx = replace(
            Principal(
                user_id=uuid.uuid4(),
                organization_id=uuid.uuid4(),
                active_member_role=OrgRoleName.OWNER,
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            ),
            **stand_in,
        )
        with pytest.raises(AuthorizationError):
            await self._resolve(self._spec(self._sign_in()), sees=True, ctx=ctx)

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_restored_key_keeps_api_credentials_but_not_a_private_fallback(self):
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset({Perm.AGENTS_RUN}),
            deployment_admin_granted=False,
        )
        key = self._key()
        resolved = await self._resolve(self._spec(key, self._sign_in(), key), sees=True, ctx=ctx)
        assert [entry.credential for entry in resolved.fallbacks] == [key]

    @pytest.mark.anyio
    async def test_background_work_never_runs_on_one(self):
        """Ingestion describing a document's images is nobody's run, long after the
        upload: a collection editor must not route it through another member's
        subscription."""
        with (
            patch.object(
                ModelProfileService,
                "_resolve_in",
                AsyncMock(return_value=self._spec(self._sign_in())),
            ),
            pytest.raises(BadRequestError, match="background work cannot use"),
        ):
            await ModelProfileService(_db()).resolve_for_organization(uuid.uuid4())

        key = self._key()
        with patch.object(
            ModelProfileService,
            "_resolve_in",
            AsyncMock(return_value=self._spec(key, self._sign_in(), key)),
        ):
            resolved = await ModelProfileService(_db()).resolve_for_organization(uuid.uuid4())
        assert [entry.credential for entry in resolved.fallbacks] == [key]

    @pytest.mark.anyio
    async def test_a_key_is_the_agent_s_whoever_runs_it(self):
        spec = self._spec(self._key(), self._key())
        assert await self._resolve(spec, sees=False) is spec


class TestProviderLookup:
    def test_a_known_provider_returns_its_spec(self):
        assert get_provider("anthropic").name == "Anthropic"


def _vault_secret(ctx, purpose="openai", value=None, endpoints=()):
    """A row of the vault, sealed the way the service will try to unseal it."""
    value = value or ApiKeySecret(api_key="sk-vault-abcd1234")
    sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
    secret = MagicMock()
    secret.endpoints = list(endpoints)
    secret.id = uuid.uuid4()
    secret.authorization_generation = uuid.uuid4()
    secret.organization_id = ctx.organization_id
    secret.purpose = purpose
    secret.kind = value.kind.value
    secret.sealed_secret = sealed.ciphertext
    secret.hint = sealed.hint
    secret.key_version = sealed.key_version
    return secret


class TestProfilesKeyedFromTheVault:
    """The store people actually manage.

    A model profile used to be keyed only by a provider credential, which is a
    second vault with its own dialog and no rotation. Pointing a profile at a
    vault secret is what makes "add an OpenRouter key" and "run an OpenRouter
    model" the same act - and it is the path with the failure modes: a key that
    was deleted, and a key for a different provider entirely.
    """

    @pytest.mark.anyio
    async def test_a_key_this_organization_does_not_have_is_refused_at_creation(self):
        ctx = _ctx()
        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(BadRequestError) as exc,
        ):
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="GPT",
                provider="openai",
                model="gpt-4.1",
                secret_id=uuid.uuid4(),
            )
        assert "not in this organization's vault" in exc.value.message

    @pytest.mark.anyio
    async def test_a_key_for_another_provider_is_refused_at_creation(self):
        """A Tavily key behind an OpenAI model authenticates against nothing;
        without this the failure arrives days later as a 401 from OpenAI."""
        ctx = _ctx()
        secret = _vault_secret(ctx, purpose="tavily")

        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            pytest.raises(BadRequestError) as exc,
        ):
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="GPT",
                provider="openai",
                model="gpt-4.1",
                secret_id=secret.id,
            )
        assert "for tavily, not openai" in exc.value.message

    @pytest.mark.anyio
    async def test_the_vault_key_is_what_the_model_runs_on(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        profile = _profile(ctx)
        profile.secret_id = secret.id

        with patch(
            "app.services.model_profile.organization_secret_repo.get",
            new=AsyncMock(return_value=secret),
        ):
            resolved = await ModelProfileService(_db()).resolve_credential(
                ctx.organization_id, profile
            )

        assert resolved.secret.api_key.get_secret_value() == "sk-vault-abcd1234"
        # A vault secret carries no endpoint; a base URL would silently point a
        # provider's own client at somebody else's host.
        assert resolved.base_url is None

    @pytest.mark.anyio
    async def test_a_chatgpt_sign_in_resolves_with_its_place_in_the_vault(self):
        """The provider is handed where the pair lives, not only the pair.

        A refresh spends the refresh token it presents, so the provider must be
        able to read the current pair and write the next one under this id.
        """
        ctx = _ctx()
        secret = _vault_secret(ctx, purpose="openai_codex", value=codex_secret())
        secret.kind = SecretKind.OPENAI_CODEX.value
        profile = _profile(ctx, secret, provider="openai_codex")

        with patch(
            "app.services.model_profile.organization_secret_repo.get",
            new=AsyncMock(return_value=secret),
        ):
            resolved = await ModelProfileService(_db()).resolve_credential(
                ctx.organization_id, profile
            )

        source = resolved.credential_source
        assert isinstance(source, VaultCodexCredentials)
        assert (source.organization_id, source.secret_id) == (ctx.organization_id, secret.id)

    @pytest.mark.anyio
    async def test_an_api_key_resolves_with_no_source_to_rotate_into(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        profile = _profile(ctx, secret)

        with patch(
            "app.services.model_profile.organization_secret_repo.get",
            new=AsyncMock(return_value=secret),
        ):
            resolved = await ModelProfileService(_db()).resolve_credential(
                ctx.organization_id, profile
            )

        assert resolved.credential_source is None

    @pytest.mark.anyio
    async def test_a_deleted_key_is_named_by_the_model_that_needed_it(self):
        """ "Missing key" with no profile in it is a message that sends somebody
        through every model in the list to find which one broke."""
        ctx = _ctx()
        profile = _profile(ctx)
        profile.secret_id = uuid.uuid4()

        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(BadRequestError) as exc,
        ):
            await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)

        assert "Test profile" in exc.value.message

    @pytest.mark.anyio
    async def test_a_matching_key_creates_the_profile_and_is_stored_on_it(self):
        """The success the two refusals above guard. Asserted on the row written
        rather than on "no exception": a profile that dropped its `secret_id`
        would pass every refusal test here and still have no key at run time."""
        ctx = _ctx()
        secret = _vault_secret(ctx, purpose="openai")
        created = _profile(ctx)
        created.secret_id = secret.id

        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=created),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
        ):
            profile = await ModelProfileService(_db()).create_profile(
                ctx,
                label="GPT",
                provider="openai",
                model="gpt-4.1",
                secret_id=secret.id,
            )

        assert create.call_args.kwargs["secret_id"] == secret.id
        assert profile.secret_id == secret.id


class TestEndpointValidation:
    """What a stored `base_url` may be.

    Internal addresses are allowed on purpose - Ollama on localhost is the
    whole point of the field, and local models are a first-class provider. The
    scheme and userinfo rules are what remain non-negotiable.
    """

    @pytest.mark.anyio
    @pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://models.example", "not a url"])
    async def test_only_http_and_https_are_endpoints(self, url):
        with pytest.raises(BadRequestError):
            await validate_endpoint_url(url)

    @pytest.mark.anyio
    async def test_an_endpoint_without_a_host_is_refused(self):
        with pytest.raises(BadRequestError):
            await validate_endpoint_url("http://")

    @pytest.mark.anyio
    async def test_credentials_in_the_url_are_refused(self):
        """The key belongs on the profile's secret, not inside a URL that ends
        up in logs and exports."""
        with pytest.raises(BadRequestError):
            await validate_endpoint_url("https://user:pass@models.example/v1")

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:11434/v1",
            "http://10.0.0.5:8000/v1",
            "https://models.example/v1",
        ],
    )
    async def test_local_and_public_endpoints_are_both_accepted(self, url):
        """No DNS resolution, no SSRF probe: localhost has to validate before
        Ollama is even running, and a public URL is just as fine."""
        assert await validate_endpoint_url(url) == url


class TestAnEndpointOfItsOwn:
    """A profile can point somewhere other than the provider's public API.

    Every piece of this existed before and nothing joined them: the provider
    catalog said which providers accept an endpoint, `validate_endpoint_url`
    checked one, and `_build_provider` knew how to pass one to the SDK - while
    `resolve_credential` returned `base_url=None` unconditionally and the
    validator had no caller outside this file. So a deployment could not reach a
    gateway, a LiteLLM proxy or an Ollama however carefully it stored the URL.
    """

    @pytest.mark.anyio
    async def test_a_stored_endpoint_is_the_one_the_client_is_built_with(self):
        """The point of the whole feature: it reaches the provider client."""
        ctx = _ctx()
        secret = _vault_secret(ctx)
        profile = _profile(ctx, secret=secret, base_url="http://localhost:11434/v1")

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert spec.credential.base_url == "http://localhost:11434/v1"

    @pytest.mark.anyio
    async def test_an_endpoint_is_refused_for_a_provider_that_has_none(self):
        """Storing one would be storing a value the SDK drops in silence.

        `groq` names no endpoint parameter, so a URL saved against it would
        look configured and change nothing about where the request went.
        """
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Through a proxy",
                provider="groq",
                model="llama",
                secret_id=uuid.uuid4(),
                base_url="https://proxy.example/v1",
            )
        assert "endpoint" in str(exc.value).lower()

    @pytest.mark.anyio
    async def test_a_keyless_provider_without_an_endpoint_is_refused(self):
        """There is no public API for it to fall back on."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Local llama",
                provider="ollama",
                model="llama3.3",
                secret_id=None,
            )
        assert "endpoint" in str(exc.value).lower()

    @pytest.mark.anyio
    async def test_a_keyless_provider_with_no_endpoint_names_the_endpoint_field(self):
        """The refusal is about `base_url`, and it named only `provider`.

        Which is a fact rather than a field, so the form had nothing to mark
        (#898). The provider stays beside the field, the way the "no endpoint
        setting" refusal above carries it."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Local llama",
                provider="ollama",
                model="llama3.3",
                secret_id=None,
            )

        assert exc.value.details == {
            "provider": "ollama",
            "fields": [{"field": "base_url", "message": exc.value.message}],
        }

    @pytest.mark.anyio
    async def test_a_keyed_provider_without_a_key_is_refused(self):
        """A model that cannot answer is not worth creating."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Anthropic, keyless",
                provider="anthropic",
                model="claude-sonnet-5",
                secret_id=None,
            )
        assert "key" in str(exc.value).lower()

    @pytest.mark.anyio
    async def test_a_missing_key_names_the_key_field_rather_than_the_provider(self):
        """Same defect as its neighbour above, about `secret_id` (#898)."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Anthropic, keyless",
                provider="anthropic",
                model="claude-sonnet-5",
                secret_id=None,
            )

        assert exc.value.details == {
            "provider": "anthropic",
            "fields": [{"field": "secret_id", "message": exc.value.message}],
        }

    @pytest.mark.anyio
    async def test_a_keyless_profile_resolves_with_no_secret_at_all(self):
        """The case that makes a self-hosted model usable from the product."""
        ctx = _ctx()
        profile = _profile(ctx, provider="ollama", model="llama3.3")
        profile.secret_id = None
        profile.runs_without_key = True
        profile.base_url = "http://localhost:11434/v1"

        with patch(
            "app.services.model_profile.credential_repo.get_profile",
            new=AsyncMock(return_value=profile),
        ):
            spec = await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert isinstance(spec.credential.secret, NoSecret)
        assert spec.credential.base_url == "http://localhost:11434/v1"
        assert spec.secret_id is None

    @pytest.mark.anyio
    async def test_a_profile_whose_key_was_deleted_still_refuses(self):
        """`keyless` alone must not excuse a missing key.

        It is true of `openai` as well, because OpenAI-compatible servers exist -
        and the secret foreign key is `ON DELETE SET NULL`, so a profile losing its
        key is ordinary. Without an endpoint there is nowhere to send the request,
        and reporting that plainly beats dialling api.openai.com with no
        credential.
        """
        ctx = _ctx()
        profile = _profile(ctx, provider="openai")
        profile.secret_id = None
        profile.base_url = None

        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            pytest.raises(BadRequestError) as exc,
        ):
            await ModelProfileService(_db()).resolve(ctx, profile_id=profile.id)

        assert "no key configured" in str(exc.value)

    @pytest.mark.anyio
    async def test_a_self_hosted_model_is_written_with_its_endpoint_and_no_key(self):
        """The whole path, end to end: no key, an endpoint, a stored profile.

        This is what "Ollama is a supported provider" has to mean. Before the
        endpoint was wired there was no way to reach this state: `secret_id` was
        required by the schema, and `base_url` was accepted nowhere.
        """
        ctx = _ctx()

        with (
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
        ):
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="Local llama",
                provider="ollama",
                model="llama3.3",
                secret_id=None,
                base_url="http://localhost:11434/v1",
            )

        written = create.call_args.kwargs
        assert written["secret_id"] is None
        assert written["base_url"] == "http://localhost:11434/v1"


class TestACustomEndpoint:
    """A provider that is an API shape rather than a vendor.

    The organization's own endpoint, reached at an address somebody types and a
    key somebody stores. Two shapes are spoken in the wild: OpenAI's Chat
    Completions and Anthropic's Messages. They are separate entries rather than
    an `openai` or an `anthropic` profile with an endpoint, because the key is
    the point - a key filed under a vendor names that vendor's public API, which
    the organization never talks to.
    """

    def test_the_chat_completions_one_serves_chat_and_nothing_else(self):
        spec = PROVIDERS["openai_compatible"]
        assert spec.apis == ("chat",)
        assert spec.default_api("https://models.example/v1") == "chat"
        assert spec.requires_base_url
        assert spec.keyless is False

    @pytest.mark.parametrize("provider_id", ["ollama", "litellm"])
    def test_a_self_hosted_server_needs_its_endpoint(self, provider_id):
        """No public API to fall back on, so a form leads with the endpoint, not a key."""
        spec = PROVIDERS[provider_id]
        assert spec.requires_base_url
        assert spec.keyless

    def test_the_messages_one_serves_one_api_and_needs_an_endpoint(self):
        spec = PROVIDERS["anthropic_compatible"]
        assert spec.apis == ()
        assert spec.default_api("https://models.example") is None
        assert spec.requires_base_url
        assert spec.keyless is False

    def test_the_endpoint_carries_no_path_the_sdk_adds_itself(self):
        """Anthropic's SDK posts to `<endpoint>/v1/messages`.

        An endpoint that already ends in `/v1` would ask for `/v1/v1/messages`,
        and the 404 names the path rather than the cause - so the platform trims
        it, and an endpoint copied out of a provider's own documentation works as
        written.
        """
        spec = PROVIDERS["anthropic_compatible"]
        assert spec.endpoint("https://models.example/v1") == "https://models.example"
        assert spec.endpoint("https://models.example/v1/") == "https://models.example"
        assert spec.endpoint("https://models.example") == "https://models.example"
        # A path that ends in something else is the server's own and is kept.
        assert spec.endpoint("https://models.example/api/v1") == "https://models.example/api"

    def test_the_chat_completions_one_keeps_the_endpoint_as_written(self):
        """OpenAI's SDK takes the `/v1` root as the endpoint itself."""
        spec = PROVIDERS["openai_compatible"]
        assert spec.endpoint("https://models.example/v1") == "https://models.example/v1"

    def test_the_chat_completions_one_runs_on_the_chat_completions_wrapper(self):
        """The API shape is the whole point: a server that answers
        `/chat/completions` and nothing else."""
        credential = ResolvedCredential(
            provider="openai_compatible",
            secret=ApiKeySecret(api_key="sk-test-abcd1234"),
            base_url="https://models.example/v1",
        )
        model = build_model(credential, "llama3.3")
        assert type(model) is OpenAIChatModel
        assert str(model.base_url) == "https://models.example/v1/"

    @pytest.mark.anyio
    async def test_a_custom_profile_needs_an_endpoint(self):
        """There is no public API for it to fall back on."""
        with pytest.raises(BadRequestError) as exc:
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Our gateway",
                provider="openai_compatible",
                model="llama3.3",
                secret_id=uuid.uuid4(),
            )
        assert exc.value.details["fields"][0]["field"] == "base_url"

    @pytest.mark.anyio
    async def test_the_endpoint_is_stored_as_the_sdk_will_use_it(self):
        """The trimming happens on the way in, so what is stored is what the
        client is built with - and what the form shows afterwards."""
        ctx = _ctx()
        secret = _vault_secret(
            ctx, purpose="anthropic_compatible", endpoints=["https://models.example/v1"]
        )

        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
            patch(
                "app.services.model_profile.models_for",
                new=AsyncMock(return_value=([], "unlisted")),
            ),
        ):
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="Our gateway",
                provider="anthropic_compatible",
                model="claude-sonnet-4-6",
                secret_id=secret.id,
                base_url="https://models.example/v1",
            )

        assert create.call_args.kwargs["base_url"] == "https://models.example"

    @pytest.mark.anyio
    async def test_a_custom_profile_is_listed_from_the_endpoint_it_names(self):
        """The model list is the endpoint's own, read with the profile's key.

        It is the only source of suggestions for a provider nobody else knows,
        so the listing has to reach the endpoint rather than a vendor's API.
        """
        ctx = _ctx()
        secret = _vault_secret(
            ctx, purpose="openai_compatible", endpoints=["https://models.example/v1"]
        )

        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
            patch(
                "app.services.model_profile.models_for",
                new=AsyncMock(return_value=([], "live")),
            ) as listing,
        ):
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="Our gateway",
                provider="openai_compatible",
                model="llama3.3",
                secret_id=secret.id,
                base_url="https://models.example/v1",
            )

        assert listing.await_args.kwargs["base_url"] == "https://models.example/v1"
        assert listing.await_args.kwargs["api_key"] is not None


class TestTheApiAProfileUses:
    """Which of OpenAI's two APIs a profile's requests go to, stored on the profile.

    It was decided for every `openai` profile at once - Chat Completions, for
    the OpenAI-compatible servers behind a `base_url` - so a profile on
    OpenAI's newest models, which are served on Responses only, failed at its
    first request with a 400. Deciding by `base_url` instead would be wrong for
    a regional OpenAI endpoint, which has one and serves Responses.
    """

    @staticmethod
    async def _written(ctx, *, provider="openai", **fields):
        """Create a keyed profile and return what reached the repository."""
        secret = _vault_secret(
            ctx,
            purpose=provider,
            endpoints=[fields["base_url"]] if fields.get("base_url") else [],
        )
        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=secret),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
        ):
            await ModelProfileService(_db()).create_profile(
                ctx, label="p", provider=provider, model="m", secret_id=secret.id, **fields
            )
        return create.call_args.kwargs

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("base_url", "stored"),
        [(None, "responses"), ("https://gateway.example.com/v1", "chat")],
    )
    async def test_an_omitted_api_is_stored_as_the_default(self, base_url, stored):
        """Written down, so a later change of default cannot move this profile."""
        written = await self._written(_ctx(), base_url=base_url)
        assert written["api"] == stored

    @pytest.mark.anyio
    async def test_a_chosen_api_wins_over_the_endpoint_default(self):
        """A regional OpenAI endpoint is a `base_url` that serves Responses."""
        written = await self._written(
            _ctx(), base_url="https://eu.api.openai.com/v1", api="responses"
        )
        assert written["api"] == "responses"

    @pytest.mark.anyio
    async def test_a_provider_with_one_api_stores_none(self):
        written = await self._written(_ctx(), provider="anthropic")
        assert written["api"] is None

    @pytest.mark.anyio
    async def test_a_choice_for_a_provider_with_one_api_is_refused_on_its_field(self):
        """Accepted, it would be a setting that changes nothing about the request."""
        with (
            patch(
                "app.services.model_profile.credential_repo.create_profile", new=AsyncMock()
            ) as create,
            pytest.raises(BadRequestError) as exc,
        ):
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="p",
                provider="anthropic",
                model="claude-sonnet-5",
                secret_id=uuid.uuid4(),
                api="chat",
            )

        assert exc.value.details == {
            "provider": "anthropic",
            "fields": [{"field": "api", "message": exc.value.message}],
        }
        assert create.await_count == 0

    @pytest.mark.anyio
    async def test_the_stored_api_reaches_the_keyed_credential(self):
        ctx = _ctx()
        secret = _vault_secret(ctx)
        profile = _profile(ctx, secret=secret, api="responses")

        with patch(
            "app.services.model_profile.organization_secret_repo.get",
            new=AsyncMock(return_value=secret),
        ):
            credential = await ModelProfileService(_db()).resolve_credential(
                ctx.organization_id, profile
            )

        assert credential.api == "responses"

    @pytest.mark.anyio
    async def test_the_stored_api_reaches_the_keyless_credential(self):
        """A vLLM without a key, on the API it implements."""
        ctx = _ctx()
        profile = _profile(ctx, base_url="http://vllm:8000/v1", api="chat")
        profile.secret_id = None
        profile.runs_without_key = True

        credential = await ModelProfileService(_db()).resolve_credential(
            ctx.organization_id, profile
        )

        assert credential.api == "chat"

    @pytest.mark.anyio
    async def test_a_stored_value_it_never_wrote_fails_loudly(self):
        """Not built as Chat Completions by default: the column holds a bug."""
        ctx = _ctx()
        profile = _profile(ctx, base_url="http://vllm:8000/v1", api="realtime")
        profile.secret_id = None
        profile.runs_without_key = True

        with pytest.raises(ValidationError):
            await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)


class TestTheWindowAModelAccepts:
    """What `context_length` is for, and why it is stored rather than resolved.

    The `compaction` capability triggers on a fraction of the context window, and
    the only thing it could otherwise resolve one from is the `genai-prices`
    snapshot - which records 1,000,000 for `anthropic:claude-sonnet-4-5` against
    a real 200,000, and answers nothing at all for a profile with fallbacks,
    whose `FallbackModel` has a composite `fallback:...` id. Over-recording is
    the direction that takes a run down: the trigger lands above the real
    ceiling, compaction never fires, and the provider refuses the request (#773).
    """

    @staticmethod
    def _catalog(*models: tuple[str, int | None]) -> AsyncMock:
        return AsyncMock(
            return_value=(
                [CatalogModel(id=mid, name=mid, context_length=n) for mid, n in models],
                "live",
            )
        )

    async def _created(self, catalog: AsyncMock, *, model: str) -> dict:
        with (
            patch("app.services.model_profile.models_for", new=catalog),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
        ):
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Local llama",
                provider="ollama",
                model=model,
                secret_id=None,
                base_url="http://localhost:11434/v1",
            )
        return create.call_args.kwargs

    @pytest.mark.anyio
    @pytest.mark.parametrize(("sent", "stored"), [(None, "eu"), ("global", "global")])
    async def test_a_stav_window_is_read_where_the_profile_points(self, sent, stored):
        """A regional or staging Stav serves its own catalogue; the window recorded
        is that endpoint's, read with the key the profile will send there - never
        the organization's listing key, which the caller may not be able to see -
        and in the region the profile runs in."""
        catalog = self._catalog(("mistralai/mistral-small-4", 128_000))
        secret_id = uuid.uuid4()
        profile_key = AsyncMock(return_value="sk_stav_profile")
        with (
            patch("app.services.model_profile.models_for", new=catalog),
            patch(
                "app.services.model_profile.OrganizationSecretService.listing_key", new=profile_key
            ),
            patch("app.services.model_profile.ModelProfileService._check_key", new=AsyncMock()),
            patch(
                "app.services.model_profile._checked_endpoint",
                new=AsyncMock(side_effect=lambda _spec, url: url),
            ),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
        ):
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Stav staging",
                provider="stav",
                model="mistralai/mistral-small-4",
                secret_id=secret_id,
                base_url="https://staging-api.stav.ai/v1",
                region=sent,
            )
        catalog.assert_awaited_once_with(
            "stav",
            api_key="sk_stav_profile",
            base_url="https://staging-api.stav.ai/v1",
            api="chat",
            region=stored,
        )
        assert profile_key.await_args.kwargs == {
            "secret_id": secret_id,
            "sent_to": PROVIDERS["stav"].sent_to("https://staging-api.stav.ai/v1"),
        }
        assert create.call_args.kwargs["context_length"] == 128_000
        assert create.call_args.kwargs["region"] == stored

    async def _stav_created(self, surfaces, *, api=None) -> dict:
        catalog = AsyncMock(
            return_value=(
                [CatalogModel(id="openai/o3-pro", name="o3-pro", surfaces=surfaces)],
                "live",
            )
        )
        with (
            patch("app.services.model_profile.models_for", new=catalog),
            patch(
                "app.services.model_profile.OrganizationSecretService.listing_key",
                new=AsyncMock(return_value="sk_stav_test"),
            ),
            patch("app.services.model_profile.ModelProfileService._check_key", new=AsyncMock()),
            patch(
                "app.services.model_profile.credential_repo.create_profile",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.model_profile.record_audit", new=AsyncMock()),
        ):
            await ModelProfileService(_db()).create_profile(
                _ctx(),
                label="Stav o3-pro",
                provider="stav",
                model="openai/o3-pro",
                secret_id=uuid.uuid4(),
                api=api,
            )
        return create.call_args.kwargs

    @pytest.mark.anyio
    async def test_a_responses_only_stav_model_gets_responses(self):
        assert (await self._stav_created(("responses",)))["api"] == "responses"

    @pytest.mark.anyio
    async def test_a_stav_model_on_chat_gets_chat(self):
        assert (await self._stav_created(("chat", "messages", "responses")))["api"] == "chat"

    @pytest.mark.anyio
    async def test_a_stav_model_the_listing_says_nothing_about_keeps_the_default(self):
        assert (await self._stav_created(()))["api"] == "chat"

    @pytest.mark.anyio
    async def test_an_api_someone_chose_wins_over_the_listing(self):
        written = await self._stav_created(("chat", "responses"), api="responses")
        assert written["api"] == "responses"

    @pytest.mark.anyio
    async def test_the_providers_own_number_is_what_gets_stored(self):
        written = await self._created(
            self._catalog(("llama3.3", 128_000), ("other", 8_000)), model="llama3.3"
        )

        assert written["context_length"] == 128_000

    @pytest.mark.anyio
    async def test_a_model_the_listing_does_not_mention_records_nothing(self):
        """A bespoke deployment, or one that shipped this morning. Null means not
        recorded, and the capability resolves the window itself."""
        written = await self._created(self._catalog(("other", 8_000)), model="llama3.3")

        assert written["context_length"] is None

    @pytest.mark.anyio
    async def test_a_provider_that_publishes_no_length_records_nothing(self):
        """A curated list carries ids and names; most of it carries no window."""
        written = await self._created(self._catalog(("llama3.3", None)), model="llama3.3")

        assert written["context_length"] is None

    @pytest.mark.anyio
    async def test_the_primarys_window_travels_even_when_the_chain_has_fallbacks(self):
        """A `FallbackModel` has no window of its own to resolve, and which model a
        run reaches is not known until one has refused."""
        profile = MagicMock(
            id=uuid.uuid4(),
            label="Prod",
            custom_pricing=None,
            provider="ollama",
            model="llama3.3",
            params={},
            secret_id=None,
            base_url="http://localhost:11434/v1",
            api=None,
            region=None,
            fallback_profile_ids=[],
            context_length=128_000,
            member_assertion=None,
        )
        with patch(
            "app.services.model_profile.credential_repo.get_profile",
            new=AsyncMock(return_value=profile),
        ):
            spec = await ModelProfileService(_db()).resolve_for_organization(
                uuid.uuid4(), profile_id=profile.id
            )

        assert spec.context_length == 128_000


class TestStavRegion:
    """A Stav profile carries its region on every request it sends."""

    def _client(self, region, base_url=None):
        credential = ResolvedCredential(
            provider="stav",
            secret=ApiKeySecret(api_key="sk_stav_test"),
            base_url=base_url,
            api="chat",
            region=region,
        )
        model = build_model(credential, "mistralai/mistral-small-4")
        return model._provider.client  # the AsyncOpenAI the requests go through

    @pytest.mark.parametrize("region", ["eu", "eea"])
    def test_a_limited_region_is_sent_as_a_header(self, region):
        client = self._client(region)
        assert client.default_headers["X-Stav-Runs-In"] == region

    def test_global_sends_no_limit(self):
        assert "X-Stav-Runs-In" not in self._client("global").default_headers

    def test_no_stored_region_is_eu(self):
        """A profile written by hand with no region does not leave the EU."""
        assert self._client(None).default_headers["X-Stav-Runs-In"] == "eu"

    def test_the_public_api_unless_the_profile_names_another(self):
        assert str(self._client("eu").base_url) == "https://api.stav.ai/v1/"
        local = self._client("eu", base_url="http://host.docker.internal:8100/v1")
        assert str(local.base_url) == "http://host.docker.internal:8100/v1/"

    def test_a_new_profile_defaults_to_eu(self):
        assert PROVIDERS["stav"].default_region() == "eu"

    def test_a_region_on_a_provider_without_one_is_refused(self):
        from app.services.model_profile import _check_shape

        with pytest.raises(BadRequestError):
            _check_shape(
                PROVIDERS["openai"],
                secret_id=uuid.uuid4(),
                base_url=None,
                api="responses",
                region="eu",
            )


class TestLlmtrEndpoint:
    """LLMTR has no Pydantic AI provider of its own, so its endpoint is the platform's to set."""

    def test_requests_go_to_llmtr_over_chat_completions(self):
        credential = ResolvedCredential(
            provider="llmtr", secret=ApiKeySecret(api_key="sk_llmtr_test")
        )
        model = build_model(credential, "llmtr/qwen3-8-27b")

        from app.agents.profile_pricing import PriceRequiredModel

        assert isinstance(model, PriceRequiredModel)
        assert isinstance(model.wrapped, OpenAIChatModel)
        # Inferred from `openai-chat` alone, the client would point at api.openai.com.
        assert str(model.wrapped._provider.client.base_url) == "https://llmtr.com/v1/"


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    "endpoint", ["https://api.otari.ai/api/v1", "https://eu.api.otari.ai/api/v1"]
)
async def test_otari_creation_metadata_uses_the_selected_key(endpoint: str | None) -> None:
    ctx, secret_id = _ctx(), uuid.uuid4()
    selected_key = AsyncMock(return_value="otari-selected-test")
    catalog = AsyncMock(
        return_value=(
            [CatalogModel(id="support-agent", name="Support", context_length=200_000)],
            "live",
        )
    )
    with (
        patch("app.services.model_profile.models_for", new=catalog),
        patch("app.services.model_profile.OrganizationSecretService.listing_key", new=selected_key),
        patch("app.services.model_profile.ModelProfileService._check_key", new=AsyncMock()),
        patch(
            "app.services.model_profile._checked_endpoint",
            new=AsyncMock(side_effect=lambda _spec, url: url),
        ),
        patch(
            "app.services.model_profile.credential_repo.create_profile",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch("app.services.model_profile.record_audit", new=AsyncMock()),
    ):
        await ModelProfileService(_db()).create_profile(
            ctx,
            label="Otari support",
            provider="otari",
            model="support-agent",
            secret_id=secret_id,
            base_url=endpoint,
        )
    selected_key.assert_awaited_once_with(
        ctx, "otari", secret_id=secret_id, sent_to=PROVIDERS["otari"].sent_to(endpoint)
    )
    catalog.assert_awaited_once_with(
        "otari", api_key="otari-selected-test", base_url=endpoint, api=None, region=None
    )
    assert create.call_args.kwargs["context_length"] == 200_000


@pytest.mark.anyio
@pytest.mark.security
async def test_otari_profile_metadata_never_forwards_a_builders_hidden_organization_key() -> None:
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.BUILDER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    selected = _credential(
        ctx, provider="otari", secret=ApiKeySecret(api_key="selected-otari-test")
    )
    hidden = _credential(ctx, provider="otari", secret=ApiKeySecret(api_key="hidden-otari-test"))
    selected.purpose = hidden.purpose = "otari"
    hidden.name, selected.name = "A private", "Z selected"
    endpoint = f"https://{uuid.uuid4().hex}.gateway.test/api/v1"
    selected.endpoints = [endpoint]
    db = _db()
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200, json={"data": [{"id": "support-agent", "context_window": 200000}]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=selected),
            ) as get,
            patch(
                "app.services.organization_secret.organization_secret_repo.list_secrets",
                new=AsyncMock(return_value=[hidden, selected]),
            ) as enumerate_keys,
            patch(
                "app.services.organization_secret._authorized",
                new=AsyncMock(
                    side_effect=lambda _db, _ctx, row, *_args, **_kwargs: row.id == selected.id
                ),
            ),
            patch("app.services.model_catalog._client", return_value=client),
        ):
            result = await ModelProfileService(db)._listed_model(
                ctx, "otari", "support-agent", endpoint, selected.id
            )
    get.assert_awaited_once_with(db, selected.id, organization_id=ctx.organization_id)
    enumerate_keys.assert_not_called()
    assert result is not None and result.context_length == 200000
    assert len(received) == 1
    assert str(received[0].url) == endpoint + "/models"
    assert received[0].headers["Authorization"] == "Bearer selected-otari-test"


@pytest.mark.anyio
@pytest.mark.security
async def test_otari_profile_requires_a_destination_before_reading_metadata() -> None:
    with (
        patch(
            "app.services.model_profile.OrganizationSecretService.listing_key", new=AsyncMock()
        ) as key,
        pytest.raises(BadRequestError),
    ):
        await ModelProfileService(_db()).create_profile(
            _ctx(),
            label="Otari",
            provider="otari",
            model="support-agent",
            secret_id=uuid.uuid4(),
        )
    key.assert_not_called()


@pytest.mark.anyio
@pytest.mark.security
async def test_otari_profile_destination_cannot_be_cleared() -> None:
    ctx = _ctx()
    row = _profile(ctx, provider="otari", base_url="https://api.otari.ai/api/v1")
    with (
        patch(
            "app.services.model_profile.ModelProfileService._get_profile",
            new=AsyncMock(return_value=row),
        ),
        pytest.raises(BadRequestError),
    ):
        await ModelProfileService(_db()).update_profile(
            ctx, row.id, ModelProfileUpdate(base_url=None)
        )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "provider,model,base_url",
    [
        ("openai", "gpt-6-luna", None),
        ("google", "gemini-decision-1", None),
        ("typesafe", "jev-1.14.0", None),
        ("openrouter", "typesafe/jev-1.14", None),
        ("system-one", "local-decision", "http://localhost:11434"),
    ],
)
async def test_native_decision_profiles_construct_the_explicit_transport(provider, model, base_url):
    from pydantic_ai.models.decision import DecisionModel

    credential = ResolvedCredential(
        provider=provider,
        secret=ApiKeySecret(api_key="test-not-a-key"),
        api="decisions",
        base_url=base_url,
    )
    built = build_model(credential, model)
    async with built:
        assert isinstance(built, DecisionModel)
        assert built.model_name == model
        if provider == "openrouter":
            assert "openrouter.ai/api/v1" in built.base_url
        if base_url is not None:
            assert built.base_url.startswith(base_url)


@pytest.mark.anyio
async def test_a_decision_profile_cannot_be_used_as_an_ordinary_chat_model_or_default():
    from app.services.model_profile import usable_for_agents

    ctx = _ctx()
    profile = _profile(ctx, api="decisions", model="gpt-6-luna")
    assert not usable_for_agents(profile)
    service = ModelProfileService(_db())
    with (
        patch.object(service, "profile_for_organization", new=AsyncMock(return_value=profile)),
        pytest.raises(BadRequestError, match="serves decisions"),
    ):
        await service.resolve(ctx, profile_id=profile.id)


@pytest.mark.anyio
async def test_a_native_decision_cannot_silently_change_to_a_fallback_model():
    ctx = _ctx()
    profile = _profile(ctx, api="decisions", model="gpt-6-luna", fallbacks=[uuid.uuid4()])
    service = ModelProfileService(_db())
    with (
        patch.object(service, "profile_for_organization", new=AsyncMock(return_value=profile)),
        patch.object(
            service,
            "resolve_credential",
            new=AsyncMock(
                return_value=ResolvedCredential(
                    provider="openai",
                    secret=ApiKeySecret(api_key="test-not-a-key"),
                    api="decisions",
                )
            ),
        ),
        pytest.raises(BadRequestError, match="cannot switch models"),
    ):
        await service.resolve(ctx, profile_id=profile.id, decision=True)


@pytest.mark.anyio
async def test_decision_profile_creation_and_conversion_refuse_existing_fallbacks():
    service = ModelProfileService(_db())
    ctx = _ctx()
    with pytest.raises(BadRequestError, match="automatic fallbacks"):
        await service.create_profile(
            ctx,
            label="Classifier",
            provider="openai",
            model="gpt-6-luna",
            secret_id=uuid.uuid4(),
            api="decisions",
            fallback_profile_ids=[uuid.uuid4()],
        )
    profile = _profile(ctx, fallbacks=[uuid.uuid4()])
    with (
        patch.object(service, "_get_profile", AsyncMock(return_value=profile)),
        pytest.raises(BadRequestError, match="fallbacks"),
    ):
        await service.update_profile(ctx, profile.id, ModelProfileUpdate(api="decisions"))


def test_decision_transports_refuse_credentials_for_another_authentication_protocol():
    from app.agents.model_resolver import _build_decision_model

    with pytest.raises(BadRequestError, match="requires an API key"):
        _build_decision_model(
            ResolvedCredential(provider="system-one", secret=codex_secret()), "classifier"
        )
    with pytest.raises(BadRequestError, match="supported decision API"):
        _build_decision_model(
            ResolvedCredential(provider="anthropic", secret=ApiKeySecret(api_key="test-not-a-key")),
            "classifier",
        )


def test_decision_only_and_google_gateway_defaults_name_their_supported_api():
    assert PROVIDERS["typesafe"].default_api(None) == "decisions"
    assert PROVIDERS["system-one"].default_api("http://localhost:1234") == "decisions"
    assert PROVIDERS["google"].default_api("http://localhost:1234") == "chat"
    assert PROVIDERS["openrouter"].default_api(None) == "chat"


@pytest.mark.anyio
@pytest.mark.parametrize("provider", ["openai", "azure", "bedrock", "google_cloud"])
async def test_resolved_credentials_pin_identity_generation_and_actual_cloud_routing(
    provider: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    ctx = _ctx()
    value = secret_for(get_provider(provider))
    row = _vault_secret(ctx, purpose=provider, value=value)
    profile = _profile(ctx, row, provider=provider)
    expected = {
        "openai": {},
        "azure": {"azure_endpoint": "https://demo.openai.azure.com", "api_version": "2024-10-21"},
        "bedrock": {"region_name": "us-east-1"},
        "google_cloud": {"project": "demo-project", "location": "us-central1"},
    }[provider]
    with patch(
        "app.services.model_profile.organization_secret_repo.get", AsyncMock(return_value=row)
    ):
        before = await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)
        assert before.credential_id == row.id
        assert before.authorization_generation == row.authorization_generation
        assert before.routing == expected
        generation = uuid.uuid4()
        row.authorization_generation = generation
        after = await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)
    assert after.credential_id == before.credential_id
    assert after.authorization_generation == generation != before.authorization_generation
    assert after.routing == before.routing
    # Routing metadata must never carry the credential itself.
    assert not set(after.routing).intersection(
        {
            "api_key",
            "aws_access_key_id",
            "aws_secret_access_key",
            "private_key",
            "service_account_json",
        }
    )


@pytest.mark.anyio
async def test_fallback_resolution_keeps_its_own_vault_identity_and_generation():
    ctx = _ctx()
    primary_key = _vault_secret(ctx)
    fallback_key = _vault_secret(ctx)
    fallback = _profile(ctx, fallback_key, model="gpt-4o-mini")
    primary = _profile(ctx, primary_key, fallbacks=[fallback.id])
    secrets = {primary_key.id: primary_key, fallback_key.id: fallback_key}
    with (
        patch(
            "app.services.model_profile.credential_repo.get_profile",
            AsyncMock(return_value=primary),
        ),
        patch(
            "app.services.model_profile.credential_repo.get_profiles_by_ids",
            AsyncMock(return_value={fallback.id: fallback}),
        ),
        patch(
            "app.services.model_profile.organization_secret_repo.get",
            AsyncMock(side_effect=lambda db, secret_id, **kwargs: secrets[secret_id]),
        ),
    ):
        resolved = await ModelProfileService(_db()).resolve(ctx, profile_id=primary.id)
    assert resolved.credential.credential_id == primary_key.id
    [(credential, model, _)] = resolved.fallbacks
    assert model == fallback.model
    assert credential.credential_id == fallback_key.id != resolved.credential.credential_id
    assert credential.authorization_generation == fallback_key.authorization_generation


@pytest.mark.anyio
@pytest.mark.parametrize("provider", ["azure", "bedrock", "google_cloud"])
async def test_cloud_routing_changes_under_the_same_vault_identity_are_resolved(provider: str):
    ctx = _ctx()
    value = secret_for(get_provider(provider))
    row = _vault_secret(ctx, purpose=provider, value=value)
    profile = _profile(ctx, row, provider=provider)
    if isinstance(value, AzureOpenAISecret):
        changed = value.model_copy(update={"azure_endpoint": "https://other.openai.azure.com"})
        field, destination = "azure_endpoint", "https://other.openai.azure.com"
    elif isinstance(value, AwsCredentialsSecret):
        changed = value.model_copy(update={"region_name": "eu-west-1"})
        field, destination = "region_name", "eu-west-1"
    else:
        assert isinstance(value, GcpServiceAccountSecret)
        changed = value.model_copy(update={"location": "europe-west4"})
        field, destination = "location", "europe-west4"
    with patch(
        "app.services.model_profile.organization_secret_repo.get", AsyncMock(return_value=row)
    ):
        before = await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)
        row.sealed_secret = seal_secret(
            changed, scope=VaultScope.organization(ctx.organization_id)
        ).ciphertext
        after = await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)
    assert before.credential_id == after.credential_id
    assert before.base_url == after.base_url
    assert after.routing[field] == destination != before.routing[field]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("stored", "environment", "expected"),
    [
        (None, None, "us-central1"),
        (None, "europe-west4", "europe-west4"),
        ("europe-west1", "europe-west4", "europe-west1"),
    ],
)
async def test_vertex_routing_records_effective_sdk_location(
    stored: str | None, environment: str | None, expected: str, monkeypatch: pytest.MonkeyPatch
):
    if environment is None:
        monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    else:
        monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", environment)
    ctx = _ctx()
    value = GcpServiceAccountSecret(service_account_json=service_account_json(), location=stored)
    row = _vault_secret(ctx, purpose="google_cloud", value=value)
    profile = _profile(ctx, row, provider="google_cloud")
    with patch(
        "app.services.model_profile.organization_secret_repo.get", AsyncMock(return_value=row)
    ):
        resolved = await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)
    assert resolved.routing == {"project": "demo-project", "location": expected}


@pytest.mark.anyio
async def test_new_keyless_profiles_persist_custom_prices():
    from app.schemas.token_pricing import TokenPricing

    rates = TokenPricing(input="0", output="2")
    db = _db()
    db.refresh = AsyncMock()
    with (
        patch(
            "app.services.model_profile.validate_endpoint_url",
            AsyncMock(return_value="http://localhost:11434/v1"),
        ),
        patch("app.services.model_profile.models_for", AsyncMock(return_value=([], "unlisted"))),
        patch("app.services.system_agents.SystemAgentService.adopt_model", AsyncMock()),
    ):
        profile = await ModelProfileService(db).create_profile(
            _ctx(),
            label="House",
            provider="ollama",
            model="alias",
            secret_id=None,
            base_url="http://localhost:11434/v1",
            custom_pricing=rates,
        )
    assert profile.custom_pricing == rates.model_dump(mode="json")
    assert profile.secret_id is None and profile.runs_without_key


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("scoped_key", [False, True])
async def test_model_prices_require_budget_authority_even_when_connections_are_manageable(
    scoped_key: bool,
) -> None:
    from app.schemas.token_pricing import TokenPricing

    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER if scoped_key else OrgRoleName.BUILDER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=frozenset({Perm.CONNECTIONS_MANAGE.value}) if scoped_key else None,
        deployment_admin_granted=False,
    )
    rates = TokenPricing(input="0", output="0")
    service = ModelProfileService(_db())
    with pytest.raises(AuthorizationError, match="budgets:manage"):
        await service.create_profile(
            ctx,
            label="Free",
            provider="ollama",
            model="alias",
            secret_id=None,
            custom_pricing=rates,
        )
    for pricing in (rates, None):
        with pytest.raises(AuthorizationError, match="budgets:manage"):
            await service.update_profile(
                ctx, uuid.uuid4(), ModelProfileUpdate(custom_pricing=pricing)
            )


@pytest.mark.parametrize("api", ["chat", "responses"])
@pytest.mark.parametrize(
    "model", ["mistral-ai/mistral-small-4", "deepseek-ai/deepseek-v4-flash-0731"]
)
def test_a_stav_model_takes_its_creators_profile_not_openais(api: str, model: str) -> None:
    """Built on Pydantic AI's StavProvider, a Stav model is described as its
    creator's (schema transformer, reasoning tags, which OpenAI-only features
    apply), not as an OpenAI model."""
    from pydantic_ai.providers.stav import StavProvider

    from app.agents.model_resolver import ResolvedCredential, build_model
    from app.core.secret_kinds import ApiKeySecret

    built = build_model(
        ResolvedCredential(provider="stav", secret=ApiKeySecret(api_key="sk_stav_test"), api=api),
        model,
    )
    inner = built.wrapped
    assert isinstance(inner._provider, StavProvider)
    expected = StavProvider.model_profile(model)
    assert expected is not None
    # The model fills in defaults; every field the provider states is the model's.
    assert {field: inner.profile.get(field) for field in expected} == dict(expected)


@pytest.mark.anyio
@pytest.mark.parametrize(("region", "sent"), [("eu", "eu"), ("eea", "eea"), ("global", None)])
async def test_a_stav_profiles_region_is_the_providers(region: str, sent: str | None) -> None:
    from app.agents.model_resolver import _StavProvider

    received: list[str | None] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        received.append(request.headers.get("X-Stav-Runs-In"))
        return httpx2.Response(200, json={"id": "test"})

    provider = _StavProvider(api_key="test", base_url="https://stav.example/v1", region=region)
    async with (
        provider,
        httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as transport,
    ):
        client = provider.client.with_options(http_client=transport)
        await client.post("chat/completions", cast_to=object)
    assert received == [sent]


@pytest.mark.anyio
class TestTheProfileForAnOrganization:
    async def test_an_agent_with_no_model_is_refused_rather_than_given_a_default(self) -> None:
        with pytest.raises(NotFoundError, match="no model selected"):
            await ModelProfileService(_db()).profile_for_organization(uuid.uuid4(), profile_id=None)

    async def test_a_profile_another_organization_holds_is_not_found(self) -> None:
        profile_id = uuid.uuid4()
        with (
            patch(
                "app.services.model_profile.credential_repo.get_profile",
                AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError) as refused,
        ):
            await ModelProfileService(_db()).profile_for_organization(
                uuid.uuid4(), profile_id=profile_id
            )

        assert refused.value.details == {"profile_id": str(profile_id)}

    async def test_the_named_profile_is_read_without_its_credential(self) -> None:
        profile = MagicMock()
        organization_id = uuid.uuid4()
        get = AsyncMock(return_value=profile)
        with patch("app.services.model_profile.credential_repo.get_profile", get):
            found = await ModelProfileService(_db()).profile_for_organization(
                organization_id, profile_id=uuid.uuid4()
            )

        assert found is profile
        assert get.await_args.kwargs == {"organization_id": organization_id}
