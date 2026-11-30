"""Web fetch capability - read the page behind a URL."""

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationInfo, field_validator
from pydantic_ai.capabilities import AbstractCapability

from app.agents.capabilities._registry import (
    CapabilityBuildContext,
    CapabilityToolInfo,
    ProviderExecuted,
    register,
)
from app.agents.capabilities.web_fetch._capability import (
    FETCH_TEXT,
    PROVIDER_EXECUTED_METHODS,
    FetchMethod,
    a_label,
    build_web_fetch,
)
from app.agents.named_urls import addresses_named_in, page_address

if TYPE_CHECKING:
    from app.agents.deps import AgentDeps

__all__ = ["PROVIDER_EXECUTED_METHODS", "WebFetchConfig"]

# A bare hostname, lower case, which is the only thing the filter can ever match:
# it compares against the hostname `urlparse` read off the URL. Anything else -
# a scheme, a path, a port, a `*.example.com` glob copied from `browser_use`,
# whose engine does support them - matches nothing, and an agent configured with
# an allowlist that matches nothing can fetch no page at all.
_HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


class WebFetchConfig(BaseModel):
    """How this agent reads a URL.

    `method` is the whole decision; the rest bounds what one call can cost and
    where it may go.
    """

    method: FetchMethod = Field(
        title="How pages are fetched",
        default="local",
        description=(
            "local: we fetch the page, identically on every model. "
            "native: the model provider fetches it with its own egress and citations "
            "(only on models that support it). "
            "auto: native where the model has it, ours everywhere else."
        ),
        json_schema_extra={
            "x-enum-labels": {
                "local": "This deployment fetches the page",
                "native": "The model provider fetches it",
                "auto": "The provider where it can, this deployment otherwise",
            }
        },
    )
    max_content_chars: int = Field(
        title="Page length limit (characters)",
        default=50_000,
        ge=1_000,
        le=200_000,
        description=(
            "How much of a page one fetch returns before it is truncated; roughly "
            "four characters per token. Ignored under native fetch, which the "
            "provider bounds itself."
        ),
        json_schema_extra={"x-advanced": True},
    )
    allowed_domains: list[str] | None = Field(
        title="Allowed domains",
        default=None,
        description=(
            "Bare hostnames the agent may fetch, e.g. docs.example.com; empty means "
            "any. Matched exactly - no wildcards, no subdomains."
        ),
    )
    blocked_domains: list[str] | None = Field(
        title="Blocked domains",
        default=None,
        description="Bare hostnames the agent may never fetch, matched exactly.",
    )
    named_pages_without_approval: bool = Field(
        title="Fetch a page the person wrote without asking",
        default=False,
        description=(
            "When fetching asks for approval, a page whose exact address the person "
            "wrote in this conversation is fetched without asking. Another page on the "
            "same site still asks, and so does a redirect to another site."
        ),
    )

    @field_validator("allowed_domains", "blocked_domains")
    @classmethod
    def _bare_hostnames(cls, value: list[str] | None, info: ValidationInfo) -> list[str] | None:
        """Settle every entry's spelling, and refuse one that could never match.

        A filter entry the comparison cannot match is silent in both directions:
        it leaves a hole in a denylist, and takes a page out of an allowlist. So
        anything that is not a bare hostname is refused here, and anything that
        is one is stored in the single spelling DNS would be asked for - lower
        case, no root label, IDNA-encoded. What the filter is *handed* at build
        time is wider than what is stored; :func:`a_label` has the whole of it.

        An empty list means different things on the two fields, so it is not
        answered the same way. An empty allowlist allows nothing, which is an
        agent holding a tool that refuses every URL - `null` is how unrestricted
        is said, and the refusal is what stops the two being confused. An empty
        denylist denies nothing, which *is* what `null` means, so it is read as
        `null` rather than refused: an imported spec or an API caller
        representing "no denied hosts" as `[]` is saying something true.
        """
        if value is None:
            return None
        if not value:
            if info.field_name == "blocked_domains":
                return None
            raise ValueError("use null for no restriction; an empty list allows nothing")
        cleaned: list[str] = []
        bad: list[str] = []
        for entry in value:
            try:
                canonical = a_label(entry)
            except UnicodeError:
                bad.append(entry)
                continue
            if _HOSTNAME.match(canonical):
                cleaned.append(canonical)
            else:
                bad.append(canonical)
        if bad:
            raise ValueError(
                f"not bare hostnames: {', '.join(bad)}. Give a host on its own, "
                "like docs.example.com - no scheme, path, port or wildcard"
            )
        return cleaned


async def _named_page(deps: AgentDeps, args: Mapping[str, Any], config: BaseModel | None) -> bool:
    """A fetch of a page the run's person wrote, on a binding that releases those.

    Only the person's own words count: what they wrote in this conversation and
    the corrections they sent while the run worked. Never a page, a file, a tool
    result or the agent's own text.
    """
    if not isinstance(config, WebFetchConfig) or not config.named_pages_without_approval:
        return False
    url = args.get("url")
    if deps.person_pages is None or not isinstance(url, str):
        return False
    address = page_address(url)
    if address is None:
        return False
    steered = () if deps.steering is None else deps.steering.delivered
    return address in deps.person_pages or any(
        address in addresses_named_in(text) for text in steered
    )


@register(
    id="web_fetch",
    read_only=True,
    name="Read web pages",
    category="research",
    description="Read the page behind a URL, so an agent can follow a link it found.",
    tools=(
        CapabilityToolInfo(
            id="web_fetch",
            # The summary, not the whole text: this is what the Builder shows,
            # and the model reads the same sentence with the usage and the
            # return shape after it.
            description=FETCH_TEXT.summary,
        ),
    ),
    config_schema=WebFetchConfig,
    # Its own scope rather than `web_research`'s `web:read`. Searching reaches one
    # API this deployment chose; fetching dereferences whatever URL a model asks
    # for, from inside the container - so an operator who allows the first and not
    # the second has somewhere to say so.
    scopes=("web:fetch",),
    provider_executed=ProviderExecuted(
        tools=("web_fetch",),
        field="method",
        equals=tuple(sorted(PROVIDER_EXECUTED_METHODS)),
        kept_local="local",
    ),
    released_when={"web_fetch": _named_page},
)
def _build(ctx: CapabilityBuildContext) -> AbstractCapability[object]:
    config = ctx.config if isinstance(ctx.config, WebFetchConfig) else WebFetchConfig()
    return build_web_fetch(
        method=config.method,
        max_content_chars=config.max_content_chars,
        allowed_domains=config.allowed_domains,
        blocked_domains=config.blocked_domains,
    )
