"""Rules about single tools: which call a rule covers, and whether it applies to it.

A rule names one tool, or every tool of one source, and says `ask` - a person
decides this call - or `deny`. Conditions narrow it to some arguments. There is no
`allow`: a rule only ever tightens what an agent may do, and `deny` beats `ask`.

An organization keeps rules for all its agents and an agent's spec may carry its
own; both are matched here, by identities a rename does not change. Nothing here
reads the database.

**A rule that cannot judge a call applies to it.** An argument may be missing from
a tool that no longer has it, or hold something other than text, or be too long to
read. Letting such a call through would make a rule fail exactly where somebody
found a value it does not understand, so the answer is "cannot be told" and the
rule acts: an ask asks, a deny denies.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from hashlib import sha256
from posixpath import normpath
from typing import Annotated, Literal, NamedTuple
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

MAX_VALUE_CHARS = 20_000
MAX_VALUES = 1_000
MAX_TEXT_CHARS = 100_000
"""How much of one argument is read. Past any of these it cannot be told."""

type ToolRuleDecision = Literal["ask", "deny"]
type ToolRuleTest = Literal["matches", "not_matches", "emails_outside"]
type JsonSchema = Mapping[str, object]

ToolName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
ArgumentPath = Annotated[
    str, StringConstraints(max_length=200, pattern=r"^[^.]+(\.[^.]+){0,9}$", strip_whitespace=True)
]
RuleValue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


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
            "The organization's connection to the server. The rule also covers every other "
            "connection to the same address, a member's own included."
        ),
        json_schema_extra={"x-resource": "mcp_connection"},
    )
    catalog_key: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
        description=(
            "The catalog service, for people's own accounts on one the organization "
            "has no connection to."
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
            "Patterns over the whole value, where `*` is any text; for `emails_outside`, "
            "domains, where `*.example.com` is every subdomain."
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
class ToolSource:
    """Where a tool comes from, by what an agent cannot rename.

    Attributes:
        kind: The same three sources a rule names.
        capability_id: The capability that has the tool.
        connection_ids: The MCP connection it is reached through, and for a test
            connection the production one it stands in for.
        addresses: The :func:`server_address` of each of those.
        catalog_key: The catalog service the connection is to.
    """

    kind: Literal["capability", "mcp", "platform"]
    capability_id: str | None = None
    connection_ids: frozenset[UUID] = frozenset()
    addresses: frozenset[str] = frozenset()
    catalog_key: str | None = None


class RuleTarget(NamedTuple):
    """One tool as rules know it: where it comes from, and its stable name there."""

    source: ToolSource
    tool: str


@dataclass(frozen=True)
class RuleInForce:
    """A rule, and the addresses of the server its connection leads to.

    `rule_id` is what a standing consent names; a rule without one has none.
    """

    rule: ToolRule
    addresses: frozenset[str] = field(default_factory=frozenset)
    rule_id: UUID | None = None
    every_time: bool = False
    """The rule accepts no standing consent."""

    def reaches(self, source: ToolSource) -> bool:
        """Whether the rule is about this source, whichever of its tools it names."""
        selector = self.rule.tool
        if selector.source != source.kind:
            return False
        if isinstance(selector, CapabilityToolSelector):
            return selector.capability_id == source.capability_id
        if isinstance(selector, McpToolSelector):
            return (
                selector.connection_id in source.connection_ids
                or not self.addresses.isdisjoint(source.addresses)
                or (selector.catalog_key is not None and selector.catalog_key == source.catalog_key)
            )
        return True

    def covers(self, source: ToolSource, tool: str) -> bool:
        return self.rule.tool.tool in (None, tool) and self.reaches(source)


def server_address(url: str) -> str:
    """What makes two connections one server: the host and path, not how they are written.

    Hashed, because the path of some servers' URLs is a credential.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    usual = {"http": 80, "https": 443}.get(parts.scheme)
    port = "" if parts.port in (None, usual) else f":{parts.port}"
    return sha256(f"{host}{port}{parts.path.rstrip('/')}".encode()).hexdigest()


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
    return [
        covering
        for covering in rules
        if covering.covers(source, tool) and _applies(covering.rule, args, parameters)
    ]


def decision_of(rules: Iterable[RuleInForce]) -> ToolRuleDecision | None:
    """What rules that apply to a call say together; `None` when there are none."""
    decisions = {applied.rule.decision for applied in rules}
    if "deny" in decisions:
        return "deny"
    return "ask" if decisions else None


def argument_problems(
    when: Sequence[ToolRuleCondition], parameters: JsonSchema | None
) -> list[tuple[str, str]]:
    """The arguments a tool does not have or that hold no text, as `(field, message)`."""
    problems: list[tuple[str, str]] = []
    for at, condition in enumerate(when):
        for index, argument in enumerate(condition.arguments):
            shape = _Argument(argument, parameters).shape
            if shape == "missing":
                message = f"The tool has no argument called {argument}."
            elif shape == "not_text":
                message = f"{argument} holds no text, so a rule cannot compare it."
            else:
                continue
            problems.append((f"when.{at}.arguments.{index}", message))
    return problems


def arguments_unchecked(when: Sequence[ToolRuleCondition], parameters: JsonSchema | None) -> bool:
    """Whether a condition names an argument that nothing describes, so a typo would show nowhere."""
    return any(
        _Argument(argument, parameters).shape == "unchecked"
        for condition in when
        for argument in condition.arguments
    )


def _applies(
    rule: ToolRule, args: Mapping[str, object] | None, parameters: JsonSchema | None
) -> bool:
    return all(_holds(condition, args, parameters) is not False for condition in rule.when)


def _holds(
    condition: ToolRuleCondition,
    args: Mapping[str, object] | None,
    parameters: JsonSchema | None,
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
        values, incomplete = _Argument(name, parameters).read(args)
        unread = unread or incomplete
        for value in values:
            found = True
            answer = _test(condition, value)
            if answer:
                return True
            unread = unread or answer is None
    if unread or (not found and condition.test != "matches"):
        return None
    return False


def _test(condition: ToolRuleCondition, value: str) -> bool | None:
    if condition.test == "emails_outside":
        return _any_outside(value, condition.values)
    forms = (value, _normalized(value))
    if condition.test == "not_matches":
        return not any(
            all(fnmatchcase(form, pattern) for form in forms) for pattern in condition.values
        )
    return any(
        fnmatchcase(form, pattern) or fnmatchcase(form.casefold(), pattern.casefold())
        for form in forms
        for pattern in condition.values
    )


_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")


def _normalized(value: str) -> str:
    """The value as the path it leads to: without `..`, `.` and doubled slashes."""
    scheme = _SCHEME.match(value)
    prefix = scheme.group() if scheme else ""
    rest = value[len(prefix) :]
    path = normpath(rest)
    if path.startswith("//"):
        path = path[1:]
    if rest.endswith("/") and not path.endswith("/"):
        path += "/"
    return prefix + path


_QUOTED = re.compile(r'"[^"]*"')
_ENTRIES = re.compile(r"[,;\r\n]+")
_AROUND_ADDRESSES = re.compile(r"""[\s<>()\[\]'"]+""")
_DOMAIN = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)+")


def _any_outside(value: str, domains: Sequence[str]) -> bool | None:
    """Whether an address in the text is in none of the domains.

    `None` when an entry of a list holds no address, such as an alias: nobody can say
    where it leads.
    """
    # A quoted display name may hold commas and an address of its own; only what
    # follows it receives the mail.
    text = _QUOTED.sub('""', unicodedata.normalize("NFKC", value))
    unread = False
    for entry in _ENTRIES.split(text):
        if not entry.strip():
            continue
        addresses = [part for part in _AROUND_ADDRESSES.split(entry) if "@" in part]
        unread = unread or not addresses
        for address in addresses:
            for after in address.split("@")[1:]:
                domain = _domain(after)
                if domain is None:
                    unread = True
                elif not any(_inside(domain, allowed) for allowed in domains):
                    return True
    return None if unread else False


def _inside(domain: str, allowed: str) -> bool:
    return domain.endswith(allowed[1:]) if allowed.startswith("*.") else domain == allowed


def _domain(text: str) -> str | None:
    name = text.rstrip(".").lower()
    if not name.isascii():
        try:
            name = name.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    return name if _DOMAIN.fullmatch(name) else None


type _Shape = Literal["text", "not_text", "unchecked", "missing"]


class _Argument:
    """One argument path, resolved against the tool's schema.

    A key may itself hold a dot, so every way of joining neighbouring parts into a key
    is followed, and a call has to pass under each of them.
    """

    def __init__(self, path: str, parameters: JsonSchema | None) -> None:
        self._parts = path.split(".")
        ends = len(self._parts)
        self._known = bool(parameters)
        self._declared = [False] * ends
        self._described = [True] + [False] * ends
        self._open = [False] * ends
        self._defaults: dict[tuple[int, int], object] = {}
        self._schemas: list[list[JsonSchema]] = [[] for _ in range(ends + 1)]
        if parameters:
            self._schemas[0] = _variants([parameters], parameters)
            for start in range(ends):
                for end in range(start + 1, ends + 1):
                    self._describe(start, end, parameters)

    def _describe(self, start: int, end: int, root: JsonSchema) -> None:
        key = self._key(start, end)
        for schema in self._schemas[start]:
            properties = schema.get("properties")
            extra = schema.get("additionalProperties")
            if isinstance(properties, Mapping) and key in properties:
                self._declared[start] = True
                self._described[end] = self._described[end] or self._described[start]
                found = properties[key]
                if isinstance(found, Mapping) and not _blank(found.get("default")):
                    self._defaults[start, end] = found["default"]
            elif _is_open(schema):
                self._open[start] = True
                found = extra if isinstance(extra, Mapping) else {}
            else:
                continue
            self._schemas[end].extend(_variants([found], root))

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
                pending.extend((at, item) for item in value)
            elif at < len(self._parts):
                inner = self._within(at, value)
                unread = unread or inner is None
                pending.extend(inner or ())
            elif isinstance(value, str) and len(value) <= MAX_VALUE_CHARS:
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
            if _blank(held):
                held = self._defaults.get((at, end), held)
            if held is not None or self._key(at, end) in value:
                found.append((end, held))
        if found or self._declared[at] or self._open[at]:
            return found
        return None


def _blank(value: object) -> bool:
    return value is None or value == [] or (isinstance(value, str) and not value.strip())


def _types(schema: JsonSchema) -> Sequence[object]:
    kind = schema.get("type")
    return kind if isinstance(kind, list) else [kind]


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
        return "string" in kinds
    listed = schema.get("enum", [schema["const"]] if "const" in schema else None)
    if isinstance(listed, list):
        return any(isinstance(item, str) for item in listed)
    return "properties" not in schema


def _variants(schemas: Iterable[object], root: JsonSchema) -> list[JsonSchema]:
    """Every shape the schemas allow, through references, unions and lists."""
    found: list[JsonSchema] = []
    followed: set[str] = set()
    pending = list(schemas)
    while pending:
        schema = {} if (schema := pending.pop()) is True else schema
        if not isinstance(schema, Mapping):
            continue
        reference = schema.get("$ref")
        if isinstance(reference, str):
            if reference not in followed:
                followed.add(reference)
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
    if not reference.startswith("#/"):
        return True
    found: object = root
    for part in reference[2:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(found, Mapping) or key not in found:
            return True
        found = found[key]
    return found
