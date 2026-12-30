"""Telling a model gateway of the organization's own which member each request is for.

A profile on an OpenAI-compatible gateway sends every request with the same key,
so the gateway sees one caller however many people run agents through it: it can
neither count, limit nor log usage per person. A profile that opts in sends, on
each request, a short-lived HS256 JWT naming the member the run is for, signed
with a key the organization shares with its gateway (see `docs/models.md`).

The token is minted per request, streamed or not, by :class:`MemberAssertionModel`,
which wraps one candidate model of a run - each fallback signs with its own
profile's key, before any `FallbackModel` sees it. Who the run is for travels
with the model it was built for (:class:`MemberSource`), never through a hook
on an HTTP client, which Pydantic AI shares between every model of a provider,
nor through ambient state another run could change.
"""

import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import UUID

import jwt
from pydantic import SecretStr
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage

MEMBER_ASSERTION_HEADER = "X-AgenticOS-Member-Assertion"
DEFAULT_ISSUER = "agenticos"
DEFAULT_LIFETIME_SECONDS = 120
MIN_LIFETIME_SECONDS = 10
MAX_LIFETIME_SECONDS = 300

MEMBER_ASSERTION_PURPOSE = "model_member_assertion"
"""The vault purpose of the key a profile signs its assertions with."""

MEMBER_ASSERTION_PROVIDERS = frozenset({"openai_compatible"})
"""Where a profile may assert its members: an endpoint the organization runs.

Not a vendor's public API, which would be told every member's address and id
for nothing it could verify.
"""

type MemberSubject = Literal["user_id", "oidc_subject"]
"""What `sub` names: the platform's own user id, or the subject the deployment's
OIDC issuer gave the person - the one a gateway behind the same issuer knows."""

type WhenNoMember = Literal["omit", "agent_owner"]
"""What a request a run makes for nobody carries: nothing, or its agent's owner."""

_TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
"""An HTTP field name (RFC 9110, section 5.1)."""

_REFUSED_HEADERS = frozenset(
    {
        # What authenticates the request, which the assertion travels beside.
        "authorization",
        "proxy-authorization",
        "cookie",
        # Hop-by-hop, which a proxy drops or acts on (RFC 9110, section 7.6.1).
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-connection",
        "te",  # codespell:ignore te
        "trailer",
        "transfer-encoding",
        "upgrade",
        # What frames the request rather than describing it.
        "host",
        "content-length",
        "content-type",
        "content-encoding",
        "expect",
    }
)


def same_header(name: str, other: str) -> bool:
    """Whether two names are one HTTP field, which is named in any case (RFC 9110, section 5.1).

    What a request's assertion replaces among the profile's own `extra_headers`,
    and so what those may not name: the value would be lost on every request.
    """
    return name.lower() == other.lower()


def refused_header(name: str) -> str | None:
    """Why `name` cannot carry a member assertion, or `None` when it can."""
    if not _TOKEN.fullmatch(name):
        return "A header name is letters, digits and !#$%&'*+-.^_`|~, without spaces"
    if name.lower() in _REFUSED_HEADERS:
        return f"{name} authenticates or frames the request; choose a header of its own"
    return None


@dataclass(frozen=True, slots=True)
class AssertedMember:
    """The member a request is made for, as a gateway is told.

    `email` is set only where the account's address is verified, and sent only
    by a profile that asks for it. `oidc_issuer` and `oidc_subject` are set
    together, and only where the person signed in through the deployment's
    configured OIDC issuer: the issuer without its trailing slash, and the `sub`
    it gave them.
    """

    user_id: UUID
    organization_id: UUID
    run_id: UUID | None
    email: str | None = None
    oidc_issuer: str | None = None
    oidc_subject: str | None = None


class MemberSource(Protocol):
    """Who one run's model requests are made for."""

    async def member(self, when_no_member: WhenNoMember) -> AssertedMember | None:
        """The member to assert, or `None` for a request that asserts nobody."""
        ...


@dataclass(frozen=True, slots=True)
class MemberAssertionSigner:
    """One profile's assertion contract with its gateway, and the key it signs with."""

    header: str
    issuer: str
    subject: MemberSubject
    lifetime_seconds: int
    when_no_member: WhenNoMember
    key: SecretStr = field(repr=False)
    audience: str | None = None
    include_email: bool = False

    def sign(self, member: AssertedMember) -> str | None:
        """A compact HS256 JWT for `member`, or `None` when it has no such subject.

        An `oidc_subject` is unique within its issuer only, so it travels with
        that issuer as `idp`, and a member with no identity of the configured
        issuer is not asserted at all. An `audience` travels as `aud`, so a
        gateway can refuse a token minted for another one signed with the same key.
        The member's address travels as `email` only where the profile sets
        `include_email`: the token is signed, not encrypted, and gateways log
        request headers, so a profile naming members by an opaque `sub` would
        otherwise hand every address to the gateway as well.
        """
        claims: dict[str, str | int] = {"iss": self.issuer}
        if self.subject == "user_id":
            claims["sub"] = str(member.user_id)
        elif member.oidc_issuer and member.oidc_subject:
            claims |= {"sub": member.oidc_subject, "idp": member.oidc_issuer}
        else:
            return None
        issued_at = int(datetime.now(UTC).timestamp())
        claims |= {
            "org": str(member.organization_id),
            "iat": issued_at,
            "exp": issued_at + self.lifetime_seconds,
        }
        if self.audience is not None:
            claims["aud"] = self.audience
        if self.include_email and member.email is not None:
            claims["email"] = member.email
        if member.run_id is not None:
            claims["run"] = str(member.run_id)
        return jwt.encode(claims, self.key.get_secret_value(), algorithm="HS256")


class MemberAssertionModel(WrapperModel):
    """A model whose every request carries a fresh assertion of the member it is for.

    The profile's own `extra_headers` may not supply the assertion: a profile that
    names its header there is refused when it is saved, a value of the same name
    that reaches a request anyway is dropped, in any case, and a request that
    asserts nobody leaves the header out. Every call that sends settings is
    overridden, as `_StavRegionModel`'s are; `tests/test_member_assertion.py`
    fails when `Model` grows another.
    """

    def __init__(
        self, wrapped: Model, signer: MemberAssertionSigner, source: MemberSource | None
    ) -> None:
        super().__init__(wrapped)
        self.signer = signer
        self.source = source

    async def _asserted(self, model_settings: ModelSettings | None) -> ModelSettings:
        member = (
            None if self.source is None else await self.source.member(self.signer.when_no_member)
        )
        token = None if member is None else self.signer.sign(member)
        header = self.signer.header
        headers = {
            name: value
            for name, value in (model_settings or {}).get("extra_headers", {}).items()
            if not same_header(name, header)
        }
        if token is not None:
            headers[header] = token
        return {**(model_settings or {}), "extra_headers": headers}

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        return await self.wrapped.request(
            messages, await self._asserted(model_settings), model_request_parameters
        )

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        asserted = await self._asserted(model_settings)
        async with self.wrapped.request_stream(
            messages, asserted, model_request_parameters, run_context
        ) as stream:
            yield stream

    async def count_tokens(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> RequestUsage:
        return await self.wrapped.count_tokens(
            messages, await self._asserted(model_settings), model_request_parameters
        )

    async def compact_messages(
        self, request_context: ModelRequestContext, *, instructions: str | None = None
    ) -> ModelResponse:
        asserted = replace(
            request_context, model_settings=await self._asserted(request_context.model_settings)
        )
        return await self.wrapped.compact_messages(asserted, instructions=instructions)
