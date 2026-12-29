"""What an OpenAI-compatible profile's requests tell its gateway about the member they are for.

Each test reads the request where the gateway reads it, through a mock transport
behind the model `build_model` returns - one HTTP client for every model, as
Pydantic AI shares one per provider - and verifies the assertion as a gateway
would, with the shared key alone.
"""

import asyncio
import inspect
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx2
import jwt
import pytest
from pydantic import SecretStr, ValidationError
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, UserPromptPart
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.test import TestModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from app.agents import member_assertion
from app.agents.capabilities import load_builtins
from app.agents.capabilities.approval._judge import PreGateJudge
from app.agents.factory import build_agent
from app.agents.member_assertion import (
    MEMBER_ASSERTION_HEADER,
    MEMBER_ASSERTION_PROVIDERS,
    AssertedMember,
    MemberAssertionModel,
    MemberAssertionSigner,
    WhenNoMember,
    refused_header,
)
from app.agents.model_fallback import build_chain
from app.agents.model_resolver import (
    ModelRequestSpec,
    ProfileFallback,
    ResolvedCredential,
    build_model,
    get_provider,
    is_decision_api,
)
from app.agents.run_reviewer import RunReviewer
from app.agents.spec import AgentSpec
from app.core.secret_kinds import ApiKeySecret
from app.schemas.model_profile import MemberAssertion
from tests.test_stav_cost import MODEL, _wire

pytestmark = [pytest.mark.anyio, pytest.mark.security]

KEY = "k" * 32
GATEWAY = "https://gateway.example/v1"
STREAM = pytest.mark.parametrize("stream", [False, True])


def _signer(**overrides: Any) -> MemberAssertionSigner:
    return MemberAssertionSigner(
        **{
            "header": MEMBER_ASSERTION_HEADER,
            "issuer": "agenticos",
            "subject": "user_id",
            "lifetime_seconds": 120,
            "when_no_member": "omit",
            "key": SecretStr(KEY),
            **overrides,
        }
    )


def _credential(signer: MemberAssertionSigner | None = None) -> ResolvedCredential:
    return ResolvedCredential(
        provider="openai_compatible",
        secret=ApiKeySecret(api_key="sk-gateway-key"),
        base_url=GATEWAY,
        api="chat",
        member_assertion=signer,
    )


def _member(**overrides: Any) -> AssertedMember:
    return AssertedMember(
        **{
            "user_id": uuid4(),
            "organization_id": uuid4(),
            "run_id": uuid4(),
            "email": "ada@example.com",
            "oidc_issuer": "https://id.example.com",
            "oidc_subject": "oidc-sub-1",
            **overrides,
        }
    )


class _Source:
    """One run's member, as a `RunModelMember` answers for it."""

    def __init__(self, member: AssertedMember | None, *, delay: float = 0) -> None:
        self._member = member
        self.delay = delay
        self.asked: list[WhenNoMember] = []

    async def member(self, when_no_member: WhenNoMember) -> AssertedMember | None:
        self.asked.append(when_no_member)
        await asyncio.sleep(self.delay)
        return self._member


@pytest.fixture
def received() -> list[httpx2.Request]:
    """Every request the gateway answered, in order."""
    return []


@pytest.fixture
def gateway(received: list[httpx2.Request]):
    """One HTTP client for every OpenAI-compatible model, answering like a gateway."""

    def serve(stream: bool, fail: Callable[[httpx2.Request], bool] = lambda _: False):
        async def respond(request: httpx2.Request) -> httpx2.Response:
            received.append(request)
            # Let the other runs in flight interleave with this one.
            await asyncio.sleep(0)
            if fail(request):
                # A 400, which the SDK does not retry: one refusal, then the fallback.
                return httpx2.Response(400, json={"error": {"message": "refused"}})
            return _wire("chat", stream, None)

        client = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
        return client, patch.object(OpenAIProvider, "_get_http_client", return_value=client)

    return serve


async def _run(
    model: Model, stream: bool, prompt: str = "hello", headers: dict[str, str] | None = None
) -> None:
    agent = Agent(model, model_settings={"extra_headers": headers or {}})
    if stream:
        async with agent.run_stream(prompt) as result:
            await result.get_output()
    else:
        await agent.run(prompt)


def _verified(token: str, *, issuer: str = "agenticos", key: str = KEY) -> dict[str, Any]:
    """What a gateway accepts: HS256 under the shared key, from the issuer it trusts."""
    return jwt.decode(
        token,
        key,
        algorithms=["HS256"],
        issuer=issuer,
        options={"require": ["iss", "sub", "iat", "exp"]},
    )


def _prompt(request: httpx2.Request) -> str:
    return json.loads(request.content)["messages"][-1]["content"]


@STREAM
async def test_each_request_carries_a_fresh_assertion_the_gateway_can_verify(
    gateway, received: list[httpx2.Request], stream: bool
) -> None:
    member = _member()
    client, transport = gateway(stream)
    with transport:
        model = build_model(_credential(_signer()), MODEL, member=_Source(member))
    before = int(datetime.now(UTC).timestamp())
    async with client:
        await _run(model, stream)
        await _run(model, stream)

    first, second = (request.headers[MEMBER_ASSERTION_HEADER] for request in received)
    assert jwt.get_unverified_header(first) == {"alg": "HS256", "typ": "JWT"}
    claims = _verified(first)
    assert claims == {
        "iss": "agenticos",
        "sub": str(member.user_id),
        "org": str(member.organization_id),
        "run": str(member.run_id),
        "iat": claims["iat"],
        "exp": claims["iat"] + 120,
    }
    assert before <= claims["iat"] <= int(datetime.now(UTC).timestamp())
    assert _verified(second)["sub"] == str(member.user_id)
    # The gateway's own key still authenticates the request.
    assert received[0].headers["authorization"] == "Bearer sk-gateway-key"


async def test_a_token_signed_with_another_key_or_issuer_is_not_the_gateways(
    gateway, received: list[httpx2.Request]
) -> None:
    client, transport = gateway(False)
    with transport:
        model = build_model(_credential(_signer()), MODEL, member=_Source(_member()))
    async with client:
        await _run(model, False)
    token = received[0].headers[MEMBER_ASSERTION_HEADER]

    with pytest.raises(jwt.InvalidSignatureError):
        _verified(token, key="x" * 32)
    with pytest.raises(jwt.InvalidIssuerError):
        _verified(token, issuer="somebody-else")


async def test_an_assertion_expires_with_its_lifetime() -> None:
    signer = _signer(lifetime_seconds=10)
    issued = datetime.now(UTC) - timedelta(seconds=11)
    with patch.object(member_assertion, "datetime") as clock:
        clock.now.return_value = issued
        token = signer.sign(_member())
    assert token is not None
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == 10

    with pytest.raises(jwt.ExpiredSignatureError):
        _verified(token)


@STREAM
@pytest.mark.parametrize("spelled", [MEMBER_ASSERTION_HEADER, MEMBER_ASSERTION_HEADER.lower()])
async def test_a_profiles_own_headers_cannot_supply_the_assertion(
    gateway, received: list[httpx2.Request], stream: bool, spelled: str
) -> None:
    """A static value in `extra_headers` would assert one person for everyone."""
    member = _member()
    forged = jwt.encode({"iss": "agenticos", "sub": "the-boss"}, KEY, algorithm="HS256")
    client, transport = gateway(stream)
    with transport:
        asserted = build_model(_credential(_signer()), MODEL, member=_Source(member))
        nobody = build_model(_credential(_signer()), MODEL, member=_Source(None))
    async with client:
        await _run(asserted, stream, headers={spelled: forged, "x-trace": "kept"})
        await _run(nobody, stream, headers={spelled: forged, "x-trace": "kept"})

    signed, unsigned = received
    assert signed.headers.get_list(MEMBER_ASSERTION_HEADER) != [forged]
    assert _verified(signed.headers[MEMBER_ASSERTION_HEADER])["sub"] == str(member.user_id)
    assert MEMBER_ASSERTION_HEADER not in unsigned.headers
    assert signed.headers["x-trace"] == unsigned.headers["x-trace"] == "kept"


@pytest.mark.parametrize("source", [None, _Source(None)], ids=["no run", "nobody"])
async def test_a_request_for_nobody_carries_no_assertion(
    gateway, received: list[httpx2.Request], source: _Source | None
) -> None:
    client, transport = gateway(False)
    with transport:
        model = build_model(_credential(_signer()), MODEL, member=source)
    async with client:
        await _run(model, False)
    assert MEMBER_ASSERTION_HEADER not in received[0].headers


async def test_a_profile_that_asserts_nobody_is_built_as_before(
    gateway, received: list[httpx2.Request]
) -> None:
    """Off by default: the model is not wrapped and the request names nobody."""
    client, transport = gateway(False)
    with transport:
        model = build_model(_credential(), MODEL, member=_Source(_member()))
    async with client:
        await _run(model, False, headers={"x-trace": "kept"})

    assert not isinstance(model, MemberAssertionModel)
    [request] = received
    assert MEMBER_ASSERTION_HEADER not in request.headers
    assert request.headers["x-trace"] == "kept"


async def test_the_header_and_issuer_are_the_profiles(
    gateway, received: list[httpx2.Request]
) -> None:
    client, transport = gateway(False)
    with transport:
        model = build_model(
            _credential(_signer(header="X-Gateway-Person", issuer="https://agents.example")),
            MODEL,
            member=_Source(_member()),
        )
    async with client:
        await _run(model, False)
    [request] = received
    assert MEMBER_ASSERTION_HEADER not in request.headers
    _verified(request.headers["X-Gateway-Person"], issuer="https://agents.example")


async def test_an_oidc_subject_travels_with_its_issuer_and_needs_one() -> None:
    """A `sub` is unique within its issuer only: the gateway is told which one."""
    signer = _signer(subject="oidc_subject")

    token = signer.sign(_member(email=None))
    assert token is not None
    claims = _verified(token)
    assert (claims["sub"], claims["idp"]) == ("oidc-sub-1", "https://id.example.com")
    assert "email" not in claims
    assert signer.sign(_member(oidc_issuer=None, oidc_subject=None)) is None
    assert signer.sign(_member(oidc_issuer=None)) is None
    assert signer.sign(_member(oidc_subject=None)) is None
    # The platform's own id belongs to no identity provider.
    assert "idp" not in _verified(_signer().sign(_member()) or "")


def test_the_address_travels_only_where_the_profile_asks_for_it() -> None:
    """A token is signed, not encrypted, and gateways log headers: a profile that names
    its members by an opaque `sub` does not send the gateway their addresses too."""

    def claims(signer: MemberAssertionSigner, member: AssertedMember) -> dict[str, Any]:
        return _verified(signer.sign(member) or "")

    assert "email" not in claims(_signer(), _member())
    assert "email" not in claims(_signer(subject="oidc_subject"), _member())
    for subject in ("user_id", "oidc_subject"):
        asked = _signer(subject=subject, include_email=True)
        assert claims(asked, _member())["email"] == "ada@example.com"
        # An address that is not verified is never sent, whatever the profile asks.
        assert "email" not in claims(asked, _member(email=None))


def test_an_audience_names_the_one_gateway_its_tokens_are_for() -> None:
    """A key shared by two gateways no longer makes one's tokens good at the other."""
    token = _signer(audience="https://gateway-a.example").sign(_member())
    assert token is not None
    claims = jwt.decode(
        token, KEY, algorithms=["HS256"], issuer="agenticos", audience="https://gateway-a.example"
    )
    assert claims["aud"] == "https://gateway-a.example"
    with pytest.raises(jwt.InvalidAudienceError):
        jwt.decode(
            token,
            KEY,
            algorithms=["HS256"],
            issuer="agenticos",
            audience="https://gateway-b.example",
        )
    # Unset, the token is what it was before audiences existed.
    assert "aud" not in _verified(_signer().sign(_member()) or "")


def test_a_decision_step_never_reaches_a_profile_that_asserts() -> None:
    """Why a workflow's decision step passes no member: it cannot build such a model.

    It takes a decision profile alone, which has no fallbacks, and no provider an
    assertion is allowed on serves decisions.
    """
    for provider in MEMBER_ASSERTION_PROVIDERS:
        apis = get_provider(provider).apis
        assert apis
        assert not any(is_decision_api(provider, api) for api in apis)


async def test_a_request_outside_any_run_names_none() -> None:
    claims = _verified(_signer().sign(_member(run_id=None)) or "")
    assert "run" not in claims


async def test_the_profiles_choice_for_nobody_is_what_the_run_is_asked() -> None:
    source = _Source(None)
    model = MemberAssertionModel(TestModel(), _signer(when_no_member="agent_owner"), source)
    await Agent(model).run("hello")
    assert source.asked == ["agent_owner"]


class _Recorder(TestModel):
    """Records the settings each call reaches the provider's model with."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[ModelSettings | None] = []

    async def count_tokens(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> RequestUsage:
        self.seen.append(model_settings)
        return RequestUsage(input_tokens=1)

    async def compact_messages(
        self, request_context: ModelRequestContext, *, instructions: str | None = None
    ) -> ModelResponse:
        self.seen.append(request_context.model_settings)
        return ModelResponse(parts=[])


async def test_counting_and_compaction_carry_the_assertion_too() -> None:
    member = _member()
    recorder = _Recorder()
    model = MemberAssertionModel(recorder, _signer(), _Source(member))
    messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("hello")])]
    settings: ModelSettings = {"temperature": 0.5}

    await model.count_tokens(messages, settings, ModelRequestParameters())
    await model.compact_messages(
        ModelRequestContext(
            model=recorder,
            messages=messages,
            model_settings=settings,
            model_request_parameters=ModelRequestParameters(),
        )
    )

    for seen in recorder.seen:
        assert seen is not None
        assert seen["temperature"] == 0.5
        assert _verified(seen["extra_headers"][MEMBER_ASSERTION_HEADER])["sub"] == str(
            member.user_id
        )
    assert settings == {"temperature": 0.5}


def test_every_model_call_that_sends_settings_is_covered() -> None:
    """A wrapper only sees the calls it overrides; a new one upstream would go unsigned."""

    def sends_settings(name: str) -> bool:
        function = inspect.unwrap(getattr(Model, name))
        if not (inspect.iscoroutinefunction(function) or inspect.isasyncgenfunction(function)):
            return False
        parameters = inspect.signature(function).parameters
        return "model_settings" in parameters or "request_context" in parameters

    calls = {name for name in dir(Model) if sends_settings(name)}
    assert calls == {"request", "request_stream", "count_tokens", "compact_messages"}
    assert all(name in vars(MemberAssertionModel) for name in calls)


@pytest.mark.parametrize(
    "header",
    [
        "Authorization",
        "authorization",
        "Proxy-Authorization",
        "Cookie",
        "Connection",
        "Transfer-Encoding",
        "Upgrade",
        "Host",
        "Content-Length",
        "X Member",
        "X-Member:",
        "",
    ],
)
def test_a_header_that_authenticates_frames_or_is_no_header_is_refused(header: str) -> None:
    assert refused_header(header) is not None
    with pytest.raises(ValidationError):
        MemberAssertion(secret_id=uuid4(), header=header)


@pytest.mark.parametrize("header", [MEMBER_ASSERTION_HEADER, "X-Gateway-Person", "x-member"])
def test_a_header_of_its_own_is_accepted(header: str) -> None:
    assert refused_header(header) is None
    assert MemberAssertion(secret_id=uuid4(), header=header).header == header


@pytest.mark.parametrize("lifetime", [9, 301])
def test_a_lifetime_outside_ten_seconds_to_five_minutes_is_refused(lifetime: int) -> None:
    with pytest.raises(ValidationError):
        MemberAssertion(secret_id=uuid4(), lifetime_seconds=lifetime)


def test_the_defaults_are_off_by_choice_and_neutral() -> None:
    assertion = MemberAssertion(secret_id=uuid4())
    assert (assertion.header, assertion.issuer, assertion.subject) == (
        MEMBER_ASSERTION_HEADER,
        "agenticos",
        "user_id",
    )
    assert (assertion.lifetime_seconds, assertion.when_no_member) == (120, "omit")
    assert assertion.audience is None
    assert assertion.include_email is False


def test_the_key_never_shows_in_a_repr() -> None:
    credential = _credential(_signer())
    assert KEY not in repr(credential)
    assert KEY not in repr(credential.member_assertion)


@STREAM
async def test_ten_people_running_at_once_on_one_profile_are_each_asserted_alone(
    gateway, received: list[httpx2.Request], stream: bool
) -> None:
    """Ten concurrent runs, one profile, one HTTP client: each request names its own person.

    The runs ask for their member in reverse order of starting, so the requests
    reach the gateway interleaved, and a token bound to anything shared - the
    client, the provider, the profile - would land on another run's request.
    """
    spec = ModelRequestSpec(
        profile_id=uuid4(),
        label="Gateway",
        provider="openai_compatible",
        model=MODEL,
        params={},
        credential=_credential(_signer(include_email=True)),
        fallbacks=[],
    )
    organization_id = uuid4()
    members = [
        _member(organization_id=organization_id, email=f"person-{index}@example.com")
        for index in range(10)
    ]
    client, transport = gateway(stream)
    with transport:
        models = [
            replace(spec, member=_Source(member, delay=(10 - index) / 1000)).build()
            for index, member in enumerate(members)
        ]
    async with client:
        await asyncio.gather(
            *(
                _run(model, stream, prompt=f"from {member.user_id}")
                for model, member in zip(models, members, strict=True)
            )
        )

    assert len(received) == 10
    seen: dict[UUID, dict[str, Any]] = {}
    for request in received:
        claims = _verified(request.headers[MEMBER_ASSERTION_HEADER])
        person = UUID(_prompt(request).removeprefix("from "))
        assert claims["sub"] == str(person)
        seen[person] = claims
    by_person = {member.user_id: member for member in members}
    assert seen.keys() == by_person.keys()
    for person, claims in seen.items():
        assert claims["email"] == by_person[person].email
        assert claims["run"] == str(by_person[person].run_id)


async def test_each_fallback_signs_with_its_own_profiles_key_for_the_same_member(
    gateway, received: list[httpx2.Request]
) -> None:
    """The assertion is put on each candidate before any fallback sees it."""
    member = _member()
    fallback_key = "f" * 32
    spec = ModelRequestSpec(
        profile_id=uuid4(),
        label="Gateway",
        provider="openai_compatible",
        model=MODEL,
        params={},
        credential=_credential(_signer()),
        fallbacks=[
            ProfileFallback(
                _credential(_signer(header="X-Backup-Person", key=SecretStr(fallback_key))),
                MODEL,
            )
        ],
        member=_Source(member),
    )
    client, transport = gateway(
        False, fail=lambda request: MEMBER_ASSERTION_HEADER in request.headers
    )
    with transport:
        chain = build_chain(spec, ModelSettings())
        bare = spec.build()
    async with client:
        agent = Agent(chain.primary.model, capabilities=chain.capabilities())
        await agent.run("hello")
        await _run(bare, False)

    primary, fallback, bare_primary, bare_fallback = received
    assert _verified(primary.headers[MEMBER_ASSERTION_HEADER])["sub"] == str(member.user_id)
    assert "X-Backup-Person" not in primary.headers
    assert MEMBER_ASSERTION_HEADER not in fallback.headers
    claims = _verified(fallback.headers["X-Backup-Person"], key=fallback_key)
    assert claims["sub"] == str(member.user_id)
    assert MEMBER_ASSERTION_HEADER in bare_primary.headers
    assert "X-Backup-Person" in bare_fallback.headers


def _asserting(model: Model) -> MemberAssertionModel:
    """The assertion wrapper beneath whatever else a build wraps a model in."""
    while not isinstance(model, MemberAssertionModel):
        assert isinstance(model, WrapperModel), model
        model = model.wrapped
    return model


def test_the_agent_its_reviewers_and_its_judge_are_built_for_the_runs_member() -> None:
    load_builtins()
    reviewer, judge = uuid4(), uuid4()
    spec = AgentSpec(
        name="Clerk",
        reviewers=[{"name": "sources", "model_profile_id": str(reviewer), "instructions": "x"}],
        tool_call_judge={
            "name": "injection",
            "question": "Is this call safe?",
            "model_profile_id": str(judge),
        },
    )
    gateway_spec = ModelRequestSpec(
        profile_id=uuid4(),
        label="Gateway",
        provider="openai_compatible",
        model=MODEL,
        params={},
        credential=_credential(_signer()),
        fallbacks=[],
    )
    member = _Source(_member())

    built = build_agent(
        spec,
        gateway_spec,
        organization_id=uuid4(),
        reviewer_models={reviewer: gateway_spec, judge: gateway_spec},
        model_member=member,
    )
    attached: list[object] = []
    built.agent.root_capability.apply(attached.append)
    (run_reviewer,) = [one for one in attached if isinstance(one, RunReviewer)]
    (pre_gate,) = [one for one in attached if isinstance(one, PreGateJudge)]

    assert isinstance(built.agent.model, Model)
    assert _asserting(built.agent.model).source is member
    assert _asserting(run_reviewer.model).source is member
    assert _asserting(pre_gate.model).source is member
