"""Rules about single tools: which call a rule covers, and whether it applies to it.

A rule names one tool, or every tool of one source, and says `ask` - a person
decides this call - or `deny`. Conditions narrow it to some arguments. There is no
`allow`: a rule only ever tightens what an agent may do, and `deny` beats `ask`.

An organization keeps rules for all its agents and an agent's spec may carry its
own; both are matched here, by identities a rename does not change. Nothing here
reads the database.

**A rule that cannot judge a call applies to it.** An argument may be missing from
a tool that no longer has it, or hold something other than text. It, or the tool's
schema, may be too long to read. Letting such a call through would make a rule fail
exactly where somebody found a value it does not understand, so the answer is "cannot
be told" and the rule acts: an ask asks, a deny denies.
"""

import re
import unicodedata
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from functools import cached_property, lru_cache
from hashlib import sha256
from posixpath import normpath
from typing import Annotated, Literal, NamedTuple
from urllib.parse import unquote
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import Url

from app.core.sanitize import wire_spelling

MAX_VALUE_CHARS = 20_000
MAX_VALUES = 1_000
MAX_TEXT_CHARS = 100_000
"""How much of one argument is read. Past any of these it cannot be told."""

MAX_LISTING_WORK = 5_000
"""How much is read and written to list the arguments of one tool, in parts of its schema
and characters of the list."""

MAX_RULE_WORK = 40_000
MAX_RULES_WORK = 1_000_000
"""How much is read and compared to check one rule, and to check all of them together: parts
of the tool's schema, values and their characters. Past that nothing can be told."""

MAX_LISTED_VALUES = 2_000
"""How many characters the values of one argument may have together to be listed."""

type ToolRuleDecision = Literal["ask", "deny"]
type ToolRuleTest = Literal["matches", "not_matches", "emails_outside"]
type JsonSchema = Mapping[str, object]

ToolName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
ArgumentPath = Annotated[
    str, StringConstraints(max_length=200, pattern=r"^[^.]+(\.[^.]+){0,9}$", strip_whitespace=True)
]
RuleValue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
_ARGUMENT_PATH: TypeAdapter[str] = TypeAdapter(ArgumentPath)
_RULE_VALUE: TypeAdapter[str] = TypeAdapter(RuleValue)


class CapabilityToolSelector(BaseModel):
    """A tool this platform ships with, by the capability that has it."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["capability"]
    capability_id: str = Field(min_length=1, max_length=64)
    tool: ToolName | None = Field(
        default=None,
        description=(
            "The tool's id, which stays the same when an agent renames the tool. "
            "Null is every tool of the capability."
        ),
    )


class McpToolSelector(BaseModel):
    """A tool of an MCP server, by the organization's connection or the catalog service."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["mcp"]
    connection_id: UUID | None = Field(
        default=None,
        description=(
            "The organization's connection to the server. The rule also reaches every other "
            "connection to the same host and port, a member's own included. A rule about every "
            "tool takes at another path of the host only the tools this server is known to have, "
            "unless the host belongs to a catalog service."
        ),
        json_schema_extra={"x-resource": "mcp_connection"},
    )
    catalog_key: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
        description=(
            "The catalog service, for people's own accounts on one the organization "
            "has no connection to. The rule also covers any connection to the service's host."
        ),
    )
    tool: ToolName | None = Field(
        default=None,
        description=(
            "The tool's name as the server gives it, without the prefix an agent sees. "
            "Null is every tool of the server."
        ),
    )

    @model_validator(mode="after")
    def _names_one_server(self) -> McpToolSelector:
        if (self.connection_id is None) == (self.catalog_key is None):
            raise ValueError("Name the server by a connection or by a catalog service")
        return self


class PlatformToolSelector(BaseModel):
    """A tool of this deployment's own MCP server."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["platform"]
    tool: ToolName | None = Field(
        default=None, description="The tool's name. Null is every platform tool."
    )


ToolSelector = Annotated[
    CapabilityToolSelector | McpToolSelector | PlatformToolSelector,
    Field(discriminator="source"),
]


class ToolRuleCondition(BaseModel):
    """What a call's arguments have to say for the rule to apply to it.

    One named argument for which the test holds is enough. An argument is a name, or
    a path into an object with its parts joined by dots; lists on the way are walked,
    so `message.recipients.address` reads the address of every recipient.
    """

    model_config = ConfigDict(extra="forbid")

    arguments: list[ArgumentPath] = Field(min_length=1, max_length=10)
    test: ToolRuleTest = Field(
        description=(
            "`matches`: a value fits one of the patterns, ignoring case. `not_matches`: a "
            "value fits none of them, compared exactly. `emails_outside`: an address is "
            "in none of the domains."
        )
    )
    values: list[RuleValue] = Field(
        min_length=1,
        max_length=50,
        description=(
            "Patterns over the whole value, where `*` is any text and no other character is "
            "special. In a URL's host, `*` in a `not_matches` pattern is only a part of the "
            "host. For `emails_outside`, domains, where `*.example.com` is every subdomain."
        ),
    )

    @field_validator("values")
    @classmethod
    def _domains_as_compared(cls, values: list[str], info: ValidationInfo) -> list[str]:
        if info.data.get("test") != "emails_outside":
            return values
        domains: list[str] = []
        for value in values:
            star, name = ("*.", value[2:]) if value.startswith("*.") else ("", value)
            domain = _domain(name.removeprefix("@"))
            if domain is None:
                raise ValueError("Write each domain like example.com or *.example.com")
            domains.append(star + domain)
        return domains


class ToolRule(BaseModel):
    """Ask a person about a tool's calls, or refuse them."""

    model_config = ConfigDict(extra="forbid")

    decision: ToolRuleDecision = Field(
        description="`ask`: a person decides each call. `deny`: the call is refused."
    )
    tool: ToolSelector
    when: list[ToolRuleCondition] = Field(
        default_factory=list,
        max_length=10,
        description="All of these have to hold. Empty is every call of the tool.",
    )

    @field_validator("when")
    @classmethod
    def _conditions_need_a_tool(
        cls, when: list[ToolRuleCondition], info: ValidationInfo
    ) -> list[ToolRuleCondition]:
        selector = info.data.get("tool")
        if when and selector is not None and selector.tool is None:
            raise ValueError("Conditions are about one tool's arguments; choose the tool")
        return when


@dataclass(frozen=True)
class ServerAddress:
    """Where an MCP server answers.

    Attributes:
        host: The host, and the port when it is not the web's own.
        path: A hash of the path, because a path may hold a secret.
    """

    host: str
    path: str


class RuleServer(BaseModel):
    """An MCP server a rule is about, at an address it has or had.

    Attributes:
        tools: The tools it is known to have, or `None` if every tool of its host counts.
    """

    model_config = ConfigDict(frozen=True)

    address: ServerAddress
    tools: tuple[str, ...] | None = None

    @classmethod
    def at(cls, url: str, tools: Iterable[object] = ()) -> RuleServer:
        """The server at a URL with the names of its tools. No names is not knowing them."""
        names = {name for name in tools if isinstance(name, str)}
        return cls(address=server_address(url), tools=tuple(sorted(names)) or None)


@dataclass(frozen=True)
class ServerAccount:
    """One MCP connection, and where its server answers."""

    connection_id: UUID
    address: ServerAddress


@dataclass(frozen=True)
class ToolSource:
    """Where a tool comes from, by what an agent cannot rename.

    Attributes:
        kind: The same three sources a rule names.
        capability_id: The capability that has the tool.
        connection_ids: The MCP connection it is reached through, and for a test
            connection the production one it stands in for.
        addresses: The :func:`server_address` of each of those.
        catalog_key: The catalog service the connection is to.
        account: The one of those connections that calls go through.
    """

    kind: Literal["capability", "mcp", "platform"]
    capability_id: str | None = None
    connection_ids: frozenset[UUID] = frozenset()
    addresses: frozenset[ServerAddress] = frozenset()
    catalog_key: str | None = None
    account: ServerAccount | None = None


class RuleTarget(NamedTuple):
    """One tool as rules know it: where it comes from, and its stable name there."""

    source: ToolSource
    tool: str


@dataclass(frozen=True)
class RuleInForce:
    """A rule, and the MCP servers it is about.

    Attributes:
        rule: What the rule says.
        servers: Every address its server has or had.
        rule_id: What a standing consent names. A rule without one has none.
        every_time: The rule accepts no standing consent.
    """

    rule: ToolRule
    servers: Sequence[RuleServer] = ()
    rule_id: UUID | None = None
    every_time: bool = False

    def tools_at(self, source: ToolSource) -> frozenset[str | None]:
        """The tools of a source the rule is about. `None` among them is every tool.

        One host may serve several MCP servers under different paths, and one server
        may answer at several paths, so another path does not tell the two apart. There
        a rule about a whole server takes the tools that its own server has. At the same
        path it takes every tool: another account may see more of them.
        """
        selector = self.rule.tool
        if selector.source != source.kind:
            return frozenset()
        if isinstance(selector, CapabilityToolSelector):
            named = selector.capability_id == source.capability_id
        elif isinstance(selector, McpToolSelector):
            named = selector.connection_id in source.connection_ids or (
                selector.catalog_key is not None and selector.catalog_key == source.catalog_key
            )
        else:
            named = True
        hosts = {address.host for address in source.addresses}
        shared = [server for server in self.servers if server.address.host in hosts]
        if named or (shared and selector.tool is not None):
            return frozenset({selector.tool})
        if any(server.tools is None or server.address in source.addresses for server in shared):
            return frozenset({None})
        return frozenset(tool for server in shared for tool in server.tools or ())

    def covers(self, source: ToolSource, tool: str) -> bool:
        return not self.tools_at(source).isdisjoint({None, tool})


@dataclass(frozen=True)
class StandingConsent:
    """One tool an organization's rule asks about, let run in advance.

    For one routine or one workflow version, whose runs read it with the rules.
    """

    rule_id: UUID
    tool: str
    account: ServerAccount | None = None
    """The connection it was given for, at the server it had then. `None` for a tool that is
    not reached through one."""
    whole_host: bool = False
    """The server's host is one service's own, so another path there is the same server."""
    given_by: UUID | None = None
    """`None` once that person's account is gone. The consent stays the organization's."""

    def is_for(self, account: ServerAccount | None) -> bool:
        """Whether it was given for calls through this account.

        A connection keeps its id when somebody points it at another server, and a new
        server is not the one that was consented to. New credentials for the same server
        do not end a consent: a rotated token cannot be told from another account's.
        """
        if self.account is None or account is None:
            return self.account is account
        given, called = self.account.address, account.address
        return (
            self.account.connection_id == account.connection_id
            and bool(given.host)
            and (given == called or (self.whole_host and given.host == called.host))
        )


def server_address(url: str) -> ServerAddress:
    """Where the server at a URL answers. URLs that cannot be read are all one address.

    A server's `/mcp` and `/sse` are two ways to the same tools, so they are one path.
    """
    try:
        parts = Url(url)
    except ValidationError:
        return ServerAddress("", "")
    host = _host(parts) if parts.port in (80, 443) else f"{_host(parts)}:{parts.port}"
    path = _path(unquote(parts.path or "")).casefold().strip("/").split("/")
    while path and path[-1] in ("", "mcp", "sse"):
        path.pop()
    return ServerAddress(host, sha256("/".join(path).encode()).hexdigest())


def _host(url: Url) -> str:
    return (url.host or "").rstrip(".")


def applying(
    rules: Iterable[RuleInForce],
    source: ToolSource,
    tool: str,
    args: Mapping[str, object] | None,
    *,
    parameters: JsonSchema | None,
) -> list[RuleInForce]:
    """The rules that apply to one call.

    Args:
        rules: The rules in force.
        source: Where the tool comes from.
        tool: The tool's stable name at that source.
        args: The call's arguments as JSON values, or `None` when they could not be
            read as such.
        parameters: The JSON Schema of the tool's arguments, when it is known.
    """
    covering = [rule for rule in rules if rule.covers(source, tool)]
    limit = work_per_rule(len(covering))
    return [found for found in covering if _applies(found.rule, args, _Schema(parameters, limit))]


def work_per_rule(rules: int) -> int:
    """How much each of so many rules may read when they are checked together."""
    return min(MAX_RULE_WORK, MAX_RULES_WORK // max(rules, 1))


def decision_of(rules: Iterable[RuleInForce]) -> ToolRuleDecision | None:
    """What rules that apply to a call say together; `None` when there are none."""
    decisions = {applied.rule.decision for applied in rules}
    if "deny" in decisions:
        return "deny"
    return "ask" if decisions else None


def argument_problems(
    when: Sequence[ToolRuleCondition], parameters: JsonSchema | None, limit: int = MAX_RULE_WORK
) -> list[tuple[str, str]]:
    """The arguments a tool does not have or that hold no text, as `(field, message)`."""
    schema = _Schema(parameters, limit)
    problems: list[tuple[str, str]] = []
    with suppress(_SpentError):
        for at, condition in enumerate(when):
            for index, argument in enumerate(condition.arguments):
                shape = _Argument(argument, schema).shape
                if shape == "missing":
                    message = f"The tool has no argument called {argument}."
                elif shape == "not_text":
                    message = f"{argument} holds no text, so a rule cannot compare it."
                else:
                    continue
                problems.append((f"when.{at}.arguments.{index}", message))
    return problems


def arguments_unchecked(
    when: Sequence[ToolRuleCondition], parameters: JsonSchema | None, limit: int = MAX_RULE_WORK
) -> bool:
    """Whether a typo in an argument would show nowhere.

    Nothing describes the argument, or the schema is too long to read.
    """
    schema = _Schema(parameters, limit)
    try:
        return any(
            _Argument(argument, schema).shape == "unchecked"
            for condition in when
            for argument in condition.arguments
        )
    except _SpentError:
        return True


class ToolArgument(NamedTuple):
    """An argument of a tool that a condition can be about."""

    path: str
    kind: Literal["text", "object"]
    """An `object` holds fields that nothing describes. A condition names one of them."""

    values: tuple[str, ...] | None = ()
    """The values the tool takes, without those that a condition cannot hold. Empty when it
    takes any text, `None` when it takes only some and they are not listed."""


class ToolArguments(NamedTuple):
    listed: list[ToolArgument]
    """The outermost come first."""

    incomplete: bool
    """Whether there may be others: nothing describes them, or the schema is too long to read or
    contains itself."""


class _SpentError(Exception):
    """There is more to read than the limit allows."""


class _Work:
    """What is left of the limit for one tool or rule.

    A server writes the schemas of its tools, and with references a short one describes
    millions of fields and values. So a shape counts every time it is reached.
    """

    def __init__(self, left: int) -> None:
        self._left = left

    def spend(self, amount: int) -> None:
        """Take it off, also when it is too much: nothing more is read after that."""
        self._left -= amount
        if self._left < 0:
            raise _SpentError

    def read(self, schema: JsonSchema) -> None:
        amount = 1
        for keyword in _KEYWORDS:
            part = schema.get(keyword)
            if isinstance(part, (list, dict, str)):
                amount += len(part)
        self.spend(amount)


_KEYWORDS = ("$ref", "type", "enum", "anyOf", "oneOf", "allOf", "prefixItems", "properties")


def tool_arguments(parameters: JsonSchema | None, limit: int = MAX_LISTING_WORK) -> ToolArguments:
    """The arguments of a tool that a condition can compare, as many as are read within `limit`.

    One that :func:`argument_problems` would refuse is left out.
    """
    if not parameters:
        return ToolArguments([], incomplete=True)
    work = _Work(limit)
    # A key with a dot in it and a field inside an object can be the same argument.
    found: dict[str, list[JsonSchema]] = {}
    try:
        roots = _variants([parameters], parameters, set(), work)
        incomplete = any(map(_is_open, roots))
        for path, schemas, repeats in _described_fields(roots, parameters, work):
            incomplete = incomplete or repeats
            if _compared_as(schemas):
                work.spend(len(path) + sum(map(len, _listed_values(schemas) or ())))
            found.setdefault(path, []).extend(schemas)
    except _SpentError:
        incomplete = True
    listed = []
    for path, schemas in found.items():
        if kind := _compared_as(schemas):
            values = _listed_values(schemas) if kind == "text" else ()
            listed.append(ToolArgument(path, kind, values))
    return ToolArguments(listed, incomplete)


def _described_fields(
    roots: Sequence[JsonSchema], root: JsonSchema, work: _Work
) -> Iterator[tuple[str, list[JsonSchema], bool]]:
    """Every field that a schema describes, by path, with the shapes it allows.

    A schema that contains itself is followed once on each path. The last item says that the
    field is where it comes again, so what is inside is left out.
    """
    pending = deque([("", roots, frozenset(map(id, roots)))])
    while pending:
        prefix, schemas, above = pending.popleft()
        described: dict[str, list[object]] = {}
        for schema in schemas:
            properties = schema.get("properties")
            for key, held in properties.items() if isinstance(properties, Mapping) else ():
                described.setdefault(prefix + key, []).append(held)
        for path, held in described.items():
            if not _is_kept(_ARGUMENT_PATH, path):
                continue
            shapes = _variants(held, root, set(), work)
            objects = [shape for shape in shapes if "properties" in shape]
            inner = [shape for shape in objects if id(shape) not in above]
            yield path, shapes, len(inner) < len(objects)
            if inner:
                pending.append((f"{path}.", inner, above.union(map(id, inner))))


def _is_kept(rules: TypeAdapter[str], text: str) -> bool:
    """Whether a condition can hold the text, exactly as it is."""
    try:
        return rules.validate_python(text) == text
    except ValidationError:
        return False


def _compared_as(schemas: Sequence[JsonSchema]) -> Literal["text", "object"] | None:
    if any(map(_holds_text, schemas)):
        return "text"
    if any(_is_open(schema) and _listed(schema) is None for schema in schemas):
        return "object"
    return None


def _listed_values(schemas: Sequence[JsonSchema]) -> tuple[str, ...] | None:
    values: dict[str, None] = {}
    for schema in filter(_holds_text, schemas):
        listed = _listed(schema)
        if listed is None:
            return ()
        values |= dict.fromkeys(value for value in listed if isinstance(value, str))
    if sum(map(len, values)) > MAX_LISTED_VALUES:
        return None
    return tuple(value for value in values if _is_kept(_RULE_VALUE, value)) or None


def _applies(rule: ToolRule, args: Mapping[str, object] | None, schema: _Schema) -> bool:
    try:
        return all(_holds(condition, args, schema) is not False for condition in rule.when)
    except _SpentError:
        return True


def _holds(
    condition: ToolRuleCondition, args: Mapping[str, object] | None, schema: _Schema
) -> bool | None:
    """Whether a condition holds for a call; `None` is "cannot be told".

    With no value in any of its arguments, `matches` does not hold: there is nothing
    to fit the pattern. The other two say "unless it is known to be fine", and an empty
    recipient list is not known to be fine - a reply may take its recipients from the
    thread.
    """
    if args is None:
        return None
    unread = found = False
    for name in condition.arguments:
        values, incomplete = _Argument(name, schema).read(args)
        unread = unread or incomplete
        for value in values:
            found = True
            answer = _test(condition, value, schema.work)
            if answer:
                return True
            unread = unread or answer is None
    if unread or (not found and condition.test != "matches"):
        return None
    return False


def _test(condition: ToolRuleCondition, value: str, work: _Work) -> bool | None:
    """Whether one value fits, for about as much work as reading a schema in the same time."""
    if condition.test == "emails_outside":
        return _any_outside(value, condition.values, work)
    seen = value.translate(_UNSEEN).strip()
    is_url = _URL.match(seen) is not None
    opened = _opened(seen) if is_url else _path(value.strip())
    forms = {value, opened}
    if is_url and condition.test == "matches":
        forms.update(_without_scheme(opened))
    # Every form is searched for each part between the stars of every pattern.
    parts = 1 + "*".join(condition.values).count("*")
    work.spend((5 if is_url else 1) + len(forms) * parts * (1 + len(value) // 100) // 5)
    if condition.test == "matches":
        folded = {form.casefold() for form in forms}
        return any(
            _fits(form, one)
            for pattern in condition.values
            for one in _folded(pattern)
            for form in folded
        )
    if is_url:
        urls = [_url_parts(form) for form in forms]
        return not any(
            _all_fit(urls, _allowed_urls(pattern), _fits_url) for pattern in condition.values
        )
    return not any(_all_fit(forms, _spellings(pattern), _fits) for pattern in condition.values)


def _all_fit[T](forms: Iterable[T], spellings: Sequence[T], fits: Callable[[T, T], bool]) -> bool:
    """Whether every form fits the pattern in one of its spellings."""
    for form in forms:
        for one in spellings:
            if fits(form, one):
                break
        else:
            return False
    return True


@lru_cache(maxsize=1024)
def _spellings(pattern: str) -> tuple[str, ...]:
    """A pattern as written, and for a URL also as a value is compared with it."""
    return tuple({pattern, _opened(pattern)}) if _URL.match(pattern) else (pattern,)


@lru_cache(maxsize=1024)
def _folded(pattern: str) -> tuple[str, ...]:
    return tuple({one.casefold() for one in _spellings(pattern)})


def _fits(text: str, pattern: str) -> bool:
    """Whether the pattern describes the whole text, with `*` standing for any text."""
    first, *rest = pattern.split("*")
    if not rest:
        return text == first
    if not text.startswith(first):
        return False
    *middle, last = rest
    at = len(first)
    for part in middle:
        at = text.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return text.endswith(last, at)


class _UrlParts(NamedTuple):
    scheme: str
    host: str
    rest: str
    marks: int
    """How many characters of the host are not a letter, a digit, `.` or `-`."""


_URL_PARTS = re.compile(r"(?:([^/?#:]*)://)?([^/?#]*)(.*)", re.DOTALL)
_NOT_IN_A_NAME = re.compile(r"[^\w.-]|_")


def _url_parts(url: str) -> _UrlParts:
    scheme, host, rest = _URL_PARTS.findall(url)[0]
    return _UrlParts(scheme, host, rest or "/", len(_NOT_IN_A_NAME.findall(host)))


@lru_cache(maxsize=1024)
def _allowed_urls(pattern: str) -> tuple[_UrlParts, ...]:
    """The parts of a pattern in each of its spellings, for :func:`_fits_url`.

    One that ends in the host with a `*` is about how the URL begins, so it takes every path.
    """
    allowed = []
    for one in _spellings(pattern):
        scheme, host, rest = _URL_PARTS.findall(one)[0]
        if host.endswith("*") and not rest:
            rest = "*"
        marks = len(_NOT_IN_A_NAME.findall(host.replace("*", "")))
        allowed.append(_UrlParts(scheme, host, rest or "/", marks))
    return tuple(allowed)


def _fits_url(url: _UrlParts, pattern: _UrlParts) -> bool:
    """As `_fits`, with a `*` in the host standing for a part of the host only.

    Otherwise `https://*.acme.com/*` would take `https://other.com/x.acme.com/`. So a
    character that no name has must be in the pattern itself.
    """
    return (
        url.marks == pattern.marks
        and _fits(url.host, pattern.host)
        and (not pattern.scheme or _fits(url.scheme, pattern.scheme))
        and _fits(url.rest, pattern.rest)
    )


def _without_scheme(url: str) -> tuple[str, ...]:
    """A URL from its host on, for a pattern that names no scheme."""
    _, host, rest = _URL_PARTS.findall(url)[0]
    return (host, f"{host}/") if rest == "/" else (f"{host}{rest}",)


_URL = re.compile(r"(https?|wss?|ftp|file):|[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_UNSEEN = dict.fromkeys(range(32))
_USUAL_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443, "ftp": 21}


def _opened(text: str) -> str:
    """A URL as a browser reads it, without the credentials, the usual port and encoding.

    What no browser could open stays as it is written.
    """
    try:
        url = Url(text)
    except ValidationError:
        return text
    port = "" if url.port in (None, _USUAL_PORTS.get(url.scheme)) else f":{url.port}"
    query = "" if url.query is None else f"?{unquote(url.query)}"
    fragment = "" if url.fragment is None else f"#{unquote(url.fragment)}"
    path = _path(unquote(url.path or ""))
    return f"{url.scheme}://{_host(url)}{port}{path}{query}{fragment}"


def _path(text: str) -> str:
    """A path without `..`, `.` and doubled slashes."""
    path = normpath(text) if text else ""
    if path.startswith("//"):
        path = path[1:]
    if text.endswith("/") and not path.endswith("/"):
        path += "/"
    return path


_QUOTED = re.compile(r'"[^"]*"')
_ENTRIES = re.compile(r"[,;\r\n]+")
_AROUND_ADDRESSES = re.compile(r"""[\s<>()\[\]'",;]+""")
_DOMAIN = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)+")


def _any_outside(value: str, domains: Sequence[str], work: _Work) -> bool | None:
    """Whether an address in the text is in none of the domains.

    `None` when there is no address, or an entry of a list holds none, such as an
    alias: nobody can say where it leads.
    """
    text = unicodedata.normalize("NFKC", value)
    work.spend(1 + len(text) // 8)
    # A quoted name may hold a comma, so it is one entry with what follows it. An
    # address inside it still counts: not every mail server reads quotes alike.
    for entry in _ENTRIES.split(_QUOTED.sub('""', text)):
        if entry.strip() and "@" not in entry:
            return None
    found = False
    for part in _AROUND_ADDRESSES.split(text):
        for after in part.split("@")[1:]:
            work.spend(1 + len(domains) // 15 + _spelling_work(after))
            domain = _domain(after)
            if domain is None:
                return None
            if not any(_inside(domain, allowed) for allowed in domains):
                return True
            found = True
    return False if found else None


def _spelling_work(domain: str) -> int:
    """What :func:`wire_spelling` takes. It reads a part again for each different letter."""
    if domain.isascii():
        return 0
    again = sum(
        len(part) * sum(not letter.isascii() for letter in set(part)) for part in domain.split(".")
    )
    return 15 + len(domain) // 2 + again // 10


def _inside(domain: str, allowed: str) -> bool:
    return domain.endswith(allowed[1:]) if allowed.startswith("*.") else domain == allowed


def _domain(text: str) -> str | None:
    name = text.rstrip(".").lower()
    if not name.isascii():
        name = wire_spelling(name)
    return name if _DOMAIN.fullmatch(name) else None


type _Shape = Literal["text", "not_text", "unchecked", "missing"]


class _Schema:
    """A tool's schema, as far as one rule may read it."""

    def __init__(self, parameters: JsonSchema | None, limit: int) -> None:
        self.root = parameters or {}
        self.work = _Work(limit)

    @cached_property
    def outermost(self) -> list[JsonSchema]:
        return self.variants([self.root], set())

    def variants(self, schemas: Iterable[object], seen: set[int]) -> list[JsonSchema]:
        return _variants(schemas, self.root, seen, self.work)


class _Argument:
    """One argument path, resolved against the tool's schema.

    A key may itself hold a dot, so every way of joining neighbouring parts into a key
    is followed, and a call has to pass under each of them.
    """

    def __init__(self, path: str, schema: _Schema) -> None:
        self._parts = path.split(".")
        ends = len(self._parts)
        self._known = bool(schema.root)
        self._work = schema.work
        self._declared = [False] * ends
        self._described = [True] + [False] * ends
        self._open = [False] * ends
        self._defaults: dict[tuple[int, int], list[object]] = {}
        self._schemas: list[list[JsonSchema]] = [[] for _ in range(ends + 1)]
        if self._known:
            self._schemas[0] = schema.outermost
            for end in range(1, ends + 1):
                seen: set[int] = set()
                for start in range(end):
                    self._schemas[end] += schema.variants(self._describe(start, end), seen)

    def _describe(self, start: int, end: int) -> list[object]:
        """Note what the schemas at `start` say about the key up to `end`; give its schemas."""
        key = self._key(start, end)
        reached: list[object] = []
        for schema in self._schemas[start]:
            kinds = schema.get("type")
            self._work.spend(1 + (len(kinds) if isinstance(kinds, list) else 0))
            properties = schema.get("properties")
            extra = schema.get("additionalProperties")
            if isinstance(properties, Mapping) and key in properties:
                self._declared[start] = True
                self._described[end] = self._described[end] or self._described[start]
                found = properties[key]
                if isinstance(found, Mapping) and not _blank(found.get("default")):
                    self._defaults.setdefault((start, end), []).append(found["default"])
            elif _is_open(schema):
                self._open[start] = True
                found = extra if isinstance(extra, Mapping) else _ANYTHING
            elif not _types(schema):
                found = _ANYTHING
            else:
                continue
            reached.append(found)
        return reached

    def _key(self, start: int, end: int) -> str:
        return ".".join(self._parts[start:end])

    @property
    def shape(self) -> _Shape:
        """What the schema says the argument holds."""
        if not self._known:
            return "unchecked"
        reached = self._schemas[-1]
        if not reached:
            return "missing"
        if self._described[-1]:
            return "text" if any(map(_holds_text, reached)) else "not_text"
        return "unchecked"

    def read(self, args: Mapping[str, object]) -> tuple[list[str], bool]:
        """The argument's texts in one call, and whether something in it could not be read."""
        texts: list[str] = []
        unread = False
        seen = size = 0
        pending: list[tuple[int, object]] = [(0, args)]
        while pending:
            at, value = pending.pop()
            seen += 1
            if seen > MAX_VALUES:
                return texts, True
            if _blank(value):
                continue
            if isinstance(value, list):
                self._work.spend(len(value))
                pending.extend((at, item) for item in value)
            elif at < len(self._parts):
                inner = self._within(at, value)
                unread = unread or inner is None
                self._work.spend(len(inner or ()))
                pending.extend(inner or ())
            elif isinstance(value, str) and len(value) <= MAX_VALUE_CHARS:
                self._work.spend(len(value) // 20)
                size += len(value)
                if size > MAX_TEXT_CHARS:
                    return texts, True
                texts.append(value)
            else:
                unread = True
        return texts, unread

    def _within(self, at: int, value: object) -> list[tuple[int, object]] | None:
        """Where the path goes on inside `value`; `None` when that cannot be told."""
        if not isinstance(value, Mapping):
            return None
        found: list[tuple[int, object]] = []
        for end in range(at + 1, len(self._parts) + 1):
            held = value.get(self._key(at, end))
            if _blank(held) and (at, end) in self._defaults:
                # Nobody can tell which of the shapes the server will read the call as.
                found.extend((end, default) for default in self._defaults[at, end])
            elif held is not None or self._key(at, end) in value:
                found.append((end, held))
        if found or self._declared[at] or self._open[at]:
            return found
        return None


def _blank(value: object) -> bool:
    return value is None or value == [] or (isinstance(value, str) and not value.strip())


_ANYTHING: JsonSchema = {}


def _types(schema: JsonSchema) -> list[str | None]:
    """The types a schema names: `[None]` when it names none, `[]` when they are not names."""
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    return [name for name in kinds if name is None or isinstance(name, str)]


def _is_open(schema: JsonSchema) -> bool:
    """Whether an object may hold keys the schema does not name."""
    extra = schema.get("additionalProperties")
    if extra is not None:
        return extra is not False
    if "patternProperties" in schema:
        return True
    return "properties" not in schema and not {None, "object"}.isdisjoint(_types(schema))


def _holds_text(schema: JsonSchema) -> bool:
    kinds = _types(schema)
    if kinds != [None]:
        return "string" in kinds or not kinds
    listed = _listed(schema)
    if listed is not None:
        return any(isinstance(item, str) for item in listed)
    return "properties" not in schema


def _listed(schema: JsonSchema) -> list[object] | None:
    """The only values a schema allows, or `None` when it does not list them."""
    listed = schema.get("enum", [schema["const"]] if "const" in schema else None)
    return listed if isinstance(listed, list) else None


def _variants(
    schemas: Iterable[object], root: JsonSchema, seen: set[int], work: _Work
) -> list[JsonSchema]:
    """Every shape the schemas allow, through references, unions and lists.

    Each once: `seen` holds the `id` of those already given. A few that refer to each
    other would otherwise multiply with every part of an argument's path.
    """
    found: list[JsonSchema] = []
    pending = deque(schemas)
    while pending:
        schema = _ANYTHING if (schema := pending.popleft()) is True else schema
        if not isinstance(schema, Mapping) or id(schema) in seen:
            continue
        seen.add(id(schema))
        work.read(schema)
        reference = schema.get("$ref")
        if isinstance(reference, str):
            pending.append(_referenced(reference, root))
            continue
        choices = [
            choice
            for keyword in ("anyOf", "oneOf", "allOf")
            if isinstance(listed := schema.get(keyword), list)
            for choice in listed
        ]
        pending.extend(choices)
        if "array" in _types(schema):
            items = schema.get("prefixItems")
            pending.extend(items if isinstance(items, list) else [])
            if "items" in schema or not items:
                pending.append(schema.get("items", True))
        if not choices or "type" in schema or "properties" in schema:
            found.append(schema)
    return found


def _referenced(reference: str, root: JsonSchema) -> object:
    """What a `$ref` names inside the schema; anything at all when it leads elsewhere."""
    if reference == "#":
        return root
    if not reference.startswith("#/"):
        return True
    found: object = root
    for part in reference[2:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(found, Mapping) or key not in found:
            return True
        found = found[key]
    return found
