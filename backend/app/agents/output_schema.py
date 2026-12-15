"""Which answer schemas Pydantic AI can validate, and how a stored one it cannot still runs.

A structured answer is checked by `StructuredDict(validate=True)`: `pattern`
and `patternProperties` are matched with a linear-time regex engine, so an
answer cannot stall the worker on a pattern like `^(a+)+$`, and a `$ref` is
resolved inside the schema only. That engine has no lookarounds or
backreferences, and the validator refuses a `$schema` below the root or
`unevaluatedProperties` beside `patternProperties`.

Publishing refuses such a schema, with `output_schema_problems`. A version
published before that rule existed is stored as it was written and keeps
running: `runnable_output_schema` drops exactly the keyword the validator
cannot take, at the node it is on, and everything else in the schema is still
enforced. The copy only ever accepts more than the stored schema: where that
node sits under a `not`, an `if`, a `oneOf` branch or a `contains` with
`maxContains`, dropping a keyword would refuse more, so that construct is
loosened instead. Each change is reported so the run can say which constraint
went unchecked until the agent is republished.

The walk mirrors the validator's own: the values of `enum`, `const`,
`default`, `examples` and `dependentRequired` are data, and the keys of
`properties`, `$defs` and the other name maps are names, not keywords.
"""

import copy
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

from pydantic_ai import StructuredDict
from pydantic_ai.exceptions import UserError
from pydantic_core import SchemaError, SchemaValidator, core_schema

_DATA_KEYWORDS = frozenset({"enum", "const", "default", "examples", "dependentRequired"})
_NAME_MAPS = frozenset(
    {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependencies"}
)


@dataclass(frozen=True)
class RelaxedKeyword:
    """A keyword taken out of a stored schema so its answers can still be validated.

    Attributes:
        path: JSON Pointer to the schema node the keyword was on; empty for the root.
        keyword: The keyword dropped. For `patternProperties`, `path` ends at the
            pattern taken out of it; `oneOf` was kept as `anyOf`, and `if` was
            rewritten as `anyOf` of `if` with `then`, and `else`.
    """

    path: str
    keyword: str

    @property
    def note(self) -> str:
        """What went unchecked, and what to do about it."""
        return (
            f"`{self.keyword}` at {self.path or 'the root'} was not checked: the answer "
            "validator does not support it or something inside it. Republish the agent "
            "with a supported schema to enforce it again."
        )


def runnable_output_schema(
    schema: dict[str, Any],
) -> tuple[dict[str, Any], tuple[RelaxedKeyword, ...]]:
    """A copy of `schema` the validator accepts, and the keywords dropped to make it so.

    `schema` itself is never changed: a parked run's provenance digests it as
    the run stored it.
    """
    runnable = copy.deepcopy(schema)
    return runnable, _relax(runnable)


def output_schema_problems(schema: dict[str, Any]) -> list[str]:
    """Why `schema` cannot be published as an answer format; empty when it can.

    `schema` has already passed `checked_output_schema`, so it is a valid JSON
    Schema for an object.
    """
    problems = [_refusal(item.keyword) for item in _unsupported(schema)]
    problems += [
        f"`$ref` {ref!r} at {path or 'the root'} must point inside the schema, as `#/...`"
        for path, ref in _refs(schema)
        if not _resolves(schema, ref)
    ]
    if problems:
        return problems
    try:
        StructuredDict(copy.deepcopy(schema), validate=True)
    except UserError as exc:
        return [f"The answer validator cannot use this schema: {exc}"]
    return []


def _refusal(relaxed: RelaxedKeyword) -> str:
    where = relaxed.path or "the root"
    if relaxed.keyword == "$schema":
        return f"`$schema` is allowed only at the root of the schema, not at {where}"
    if relaxed.keyword == "unevaluatedProperties":
        return (
            f"`unevaluatedProperties` at {where} cannot be used together with `patternProperties`"
        )
    return (
        f"The pattern at {where} uses a lookaround, a backreference or another construct "
        "the answer validator cannot match in linear time"
    )


_Edge = tuple[str, str]
"""A subschema edge on which loosening the inside tightens the outside: its owner's path and keyword."""


class _Unsupported(NamedTuple):
    node: dict[str, Any]
    path: str
    keyword: RelaxedKeyword
    name: str | None = None


def _relax(schema: dict[str, Any]) -> tuple[RelaxedKeyword, ...]:
    """Drop what the validator refuses from `schema`, in place, only ever loosening it."""
    relaxed = _neutralize(schema)
    for item in _unsupported(schema):
        node = item.node
        relaxed.append(item.keyword)
        if item.name is None:
            del node[item.keyword.keyword]
            continue
        patterns = node["patternProperties"]
        del patterns[item.name]
        if not patterns:
            del node["patternProperties"]
        if "additionalProperties" in node:
            # The names that pattern covered are additional properties now, and
            # an `additionalProperties` that refuses them would tighten the schema.
            del node["additionalProperties"]
            relaxed.append(RelaxedKeyword(item.path, "additionalProperties"))
    return tuple(relaxed)


def _unsupported(schema: dict[str, Any]) -> list[_Unsupported]:
    """Every keyword in `schema` the validator refuses, at the node it is on."""
    nodes = list(_walk(schema))
    found: list[_Unsupported] = []
    for node, path, _ in nodes:
        pattern = node.get("pattern")
        if isinstance(pattern, str) and not _linear(pattern):
            found.append(_Unsupported(node, path, RelaxedKeyword(path, "pattern")))
        patterns = node.get("patternProperties")
        if isinstance(patterns, dict):
            found += [
                _Unsupported(
                    node,
                    path,
                    RelaxedKeyword(f"{path}/patternProperties/{_escape(key)}", "patternProperties"),
                    key,
                )
                for key in patterns
                if not _linear(key)
            ]
        if path and "$schema" in node:
            found.append(_Unsupported(node, path, RelaxedKeyword(path, "$schema")))
    if any("patternProperties" in node for node, _, _ in nodes):
        found += [
            _Unsupported(node, path, RelaxedKeyword(path, "unevaluatedProperties"))
            for node, path, _ in nodes
            if "unevaluatedProperties" in node
        ]
    return found


def _neutralize(schema: dict[str, Any]) -> list[RelaxedKeyword]:
    """Loosen each `not`, `if`, `oneOf` or `maxContains` above a keyword about to be dropped.

    Dropping a keyword loosens its own node, which tightens the schema wherever
    that node is used through one of those, so the outermost such use is
    loosened instead: `not` and `maxContains` are taken out, `oneOf` is kept as
    `anyOf`, and `if` becomes `anyOf` of `if` with `then`, and `else`. That
    rewrite still collects every annotation the stored `if` could, so an
    `unevaluatedProperties` beside it refuses nothing new.
    """
    relaxed: list[RelaxedKeyword] = []
    while (edge := _first_flip(schema)) is not None:
        path, keyword = edge
        owner = _index(schema)[0][path]
        if keyword == "oneOf":
            _add_any_of(owner, owner.pop("oneOf"))
        elif keyword == "if":
            condition = owner.pop("if")
            then = owner.pop("then", True)
            _add_any_of(owner, [{"allOf": [condition, then]}, owner.pop("else", True)])
        elif keyword == "contains":
            del owner["maxContains"]
            keyword = "maxContains"
        else:
            del owner["not"]
        relaxed.append(RelaxedKeyword(path, keyword))
    return relaxed


def _add_any_of(owner: dict[str, Any], branches: list[Any]) -> None:
    if "anyOf" in owner:
        owner.setdefault("allOf", []).append({"anyOf": branches})
    else:
        owner["anyOf"] = branches


def _first_flip(schema: dict[str, Any]) -> _Edge | None:
    """The outermost flipping edge some use of an unsupported keyword passes through."""
    _, edges, refs = _index(schema)
    for item in _unsupported(schema):
        if item.keyword.keyword == "$schema":
            continue
        chain = _flipping_use(item.path, edges, refs, set())
        if chain is None:
            continue
        edge, seen = chain[0], {chain[0]}
        # Taking the edge out loosens its owner, so the owner's own uses must not flip either.
        while (outer := _flipping_use(edge[0], edges, refs, set())) is not None:
            if outer[0] in seen:
                break
            edge = outer[0]
            seen.add(edge)
        return edge
    return None


def _flipping_use(
    path: str,
    edges: dict[str, tuple[_Edge, ...]],
    refs: list[tuple[str, str]],
    visited: set[str],
) -> tuple[_Edge, ...] | None:
    """The flipping edges on one way the node at `path` is reached, directly or by `$ref`.

    `None` when no way flips. Any one is enough, since `_neutralize` repeats
    until none does; each `$ref` site is expanded once, so this stays linear.
    """
    if edges[path]:
        return edges[path]
    for site, target in refs:
        if site in visited or not _within(path, target):
            continue
        visited.add(site)
        if (chain := _flipping_use(site, edges, refs, visited)) is not None:
            return chain
    return None


def _within(path: str, ancestor: str) -> bool:
    return path == ancestor or path.startswith(f"{ancestor}/")


def _index(
    schema: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, tuple[_Edge, ...]], list[tuple[str, str]]]:
    """Each node by path, the flipping edges above it, and each `$ref` site with its target."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[str, tuple[_Edge, ...]] = {}
    refs: list[tuple[str, str]] = []
    for node, path, flips in _walk(schema):
        nodes[path] = node
        edges[path] = flips
        ref = node.get("$ref")
        if isinstance(ref, str) and _resolves(schema, ref):
            refs.append((path, ref[1:]))
    return nodes, edges, refs


def _walk(
    schema: dict[str, Any], path: str = "", flips: tuple[_Edge, ...] = ()
) -> Iterator[tuple[dict[str, Any], str, tuple[_Edge, ...]]]:
    """`schema` and every subschema in it, each with its JSON Pointer and the flipping edges above it."""
    yield schema, path, flips
    for key, value in schema.items():
        if key in _DATA_KEYWORDS:
            continue
        here = f"{path}/{_escape(key)}"
        inner = (*flips, (path, key)) if _flips(schema, key) else flips
        if key in _NAME_MAPS and isinstance(value, dict):
            for name, child in value.items():
                if isinstance(child, dict):
                    yield from _walk(child, f"{here}/{_escape(name)}", inner)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                if isinstance(child, dict):
                    yield from _walk(child, f"{here}/{index}", inner)
        elif isinstance(value, dict):
            yield from _walk(value, here, inner)


def _flips(node: dict[str, Any], keyword: str) -> bool:
    """Whether loosening the subschema under `keyword` can tighten `node`."""
    return keyword in {"not", "if", "oneOf"} or (keyword == "contains" and "maxContains" in node)


def _refs(schema: dict[str, Any]) -> Iterator[tuple[str, object]]:
    for node, path, _ in _walk(schema):
        if "$ref" in node:
            yield path, node["$ref"]


def _resolves(schema: dict[str, Any], ref: object) -> bool:
    """Whether `ref` is a JSON Pointer fragment naming a node of `schema`."""
    if ref == "#":
        return True
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return False
    target: object = schema
    for part in ref[2:].split("/"):
        name = part.replace("~1", "/").replace("~0", "~")
        if isinstance(target, dict) and name in target:
            target = target[name]
        elif isinstance(target, list) and name.isdigit() and int(name) < len(target):
            target = target[int(name)]
        else:
            return False
    return True


def _linear(pattern: str) -> bool:
    """Whether the validator's linear-time regex engine compiles `pattern`."""
    try:
        SchemaValidator(core_schema.str_schema(pattern=pattern, regex_engine="rust-regex"))
    except SchemaError:
        return False
    return True


def _escape(name: str) -> str:
    return name.replace("~", "~0").replace("/", "~1")
