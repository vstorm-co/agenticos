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
enforced. Every rule `_relax` applies only removes or weakens a constraint,
so the copy never refuses an answer the stored schema allowed. Each change is
reported so the run can say which constraint went unchecked until the agent is
republished.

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
_REFERENCES = ("$ref", "$dynamicRef", "$recursiveRef")
_NAME_MAPS = frozenset(
    {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependencies"}
)


@dataclass(frozen=True)
class RelaxedKeyword:
    """A keyword taken out of a stored schema so its answers can still be validated.

    Attributes:
        path: JSON Pointer to the schema node the keyword was on; empty for the root.
        keyword: The keyword dropped. For `patternProperties`, `path` ends at the
            pattern taken out of it; `oneOf` was kept as `anyOf`, and `if` went with
            its `then` and `else`.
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
    problems = [_refusal(item.keyword) for item in _unsupported(list(_nodes(schema, "")))]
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


class _Unsupported(NamedTuple):
    node: dict[str, Any]
    path: str
    keyword: RelaxedKeyword
    name: str | None = None


def _relax(schema: dict[str, Any]) -> tuple[RelaxedKeyword, ...]:
    """Drop what the validator refuses from `schema`, in place, only ever loosening it.

    1. The unsupported keyword itself is dropped.
    2. A `not` with a dropped keyword inside it, directly or through `$ref`, is
       dropped whole: loosening what it negates would tighten it. A reference
       that cannot be followed counts as reaching one.
    3. Likewise an `if` with one in its `if`, `then` or `else` goes with both.
    4. A `oneOf` with one in a branch becomes `anyOf`, which more than one
       branch may match.
    5. A `contains` with one inside loses its `maxContains`.
    6. Every `unevaluatedProperties` and `unevaluatedItems` is dropped, since
       rules 2 and 3 take away annotations they would otherwise see.
    """
    nodes = list(_nodes(schema, ""))
    found = _unsupported(nodes)
    # A `$schema` below the root names a dialect and constrains nothing.
    if not [item for item in found if item.keyword.keyword != "$schema"]:
        return _drop(found)
    already = {item.keyword for item in found}
    found += [
        _Unsupported(node, path, RelaxedKeyword(path, keyword))
        for node, path in nodes
        for keyword in ("unevaluatedProperties", "unevaluatedItems")
        if keyword in node and RelaxedKeyword(path, keyword) not in already
    ]
    points = [item.path for item in found if item.keyword.keyword != "$schema"]
    marked = _marked(schema, nodes, points + _opaque(schema, nodes))
    loosened: list[tuple[dict[str, Any], RelaxedKeyword]] = []
    for node, path in nodes:
        if f"{path}/not" in marked:
            loosened.append((node, RelaxedKeyword(path, "not")))
        if any(f"{path}/{keyword}" in marked for keyword in ("if", "then", "else")):
            loosened.append((node, RelaxedKeyword(path, "if")))
        branches = node.get("oneOf")
        if isinstance(branches, list) and any(
            f"{path}/oneOf/{index}" in marked for index in range(len(branches))
        ):
            loosened.append((node, RelaxedKeyword(path, "oneOf")))
        if f"{path}/contains" in marked and "maxContains" in node:
            loosened.append((node, RelaxedKeyword(path, "maxContains")))
    relaxed = list(_drop(found))
    for node, keyword in loosened:
        relaxed.append(keyword)
        if keyword.keyword == "oneOf":
            branches = node.pop("oneOf")
            if "anyOf" in node:
                node.setdefault("allOf", []).append({"anyOf": branches})
            else:
                node["anyOf"] = branches
        elif keyword.keyword == "if":
            for name in ("if", "then", "else"):
                node.pop(name, None)
        else:
            del node[keyword.keyword]
    return tuple(relaxed)


def _drop(found: list[_Unsupported]) -> tuple[RelaxedKeyword, ...]:
    relaxed: list[RelaxedKeyword] = []
    for item in found:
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


def _unsupported(nodes: list[tuple[dict[str, Any], str]]) -> list[_Unsupported]:
    """Every keyword among `nodes` the validator refuses, at the node it is on."""
    found: list[_Unsupported] = []
    for node, path in nodes:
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
    if any("patternProperties" in node for node, _ in nodes):
        found += [
            _Unsupported(node, path, RelaxedKeyword(path, "unevaluatedProperties"))
            for node, path in nodes
            if "unevaluatedProperties" in node
        ]
    return found


def _opaque(schema: dict[str, Any], nodes: list[tuple[dict[str, Any], str]]) -> list[str]:
    """Every reference `_marked` cannot follow, which may reach a dropped keyword.

    An anchor, a `$dynamicRef` or a `$recursiveRef` names its target without a
    pointer, and a nested `$id` moves the base a `#/...` pointer resolves against.
    """
    moved = any(path and "$id" in node for node, path in nodes)
    return [
        path
        for node, path in nodes
        for keyword in _REFERENCES
        if keyword in node and (keyword != "$ref" or moved or not _resolves(schema, node[keyword]))
    ]


def _marked(
    schema: dict[str, Any], nodes: list[tuple[dict[str, Any], str]], points: list[str]
) -> set[str]:
    """Every path that holds one of `points`, directly or through a `$ref` to it.

    Each path is marked once and each `$ref` followed once, so a definition
    reached many ways costs no more than one reached once.
    """
    referrers: dict[str, list[str]] = {}
    for node, path in nodes:
        ref = node.get("$ref")
        if isinstance(ref, str) and _resolves(schema, ref):
            referrers.setdefault(ref[1:], []).append(path)
    marked: set[str] = set()
    queue = list(points)
    while queue:
        parts = queue.pop().split("/")
        for depth in range(1, len(parts) + 1):
            holder = "/".join(parts[:depth])
            if holder not in marked:
                marked.add(holder)
                queue += referrers.get(holder, [])
    return marked


def _nodes(schema: dict[str, Any], path: str) -> Iterator[tuple[dict[str, Any], str]]:
    """`schema` and every subschema in it, each with its JSON Pointer."""
    yield schema, path
    for key, value in schema.items():
        if key in _DATA_KEYWORDS:
            continue
        here = f"{path}/{_escape(key)}"
        if key in _NAME_MAPS and isinstance(value, dict):
            for name, child in value.items():
                if isinstance(child, dict):
                    yield from _nodes(child, f"{here}/{_escape(name)}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                if isinstance(child, dict):
                    yield from _nodes(child, f"{here}/{index}")
        elif isinstance(value, dict):
            yield from _nodes(value, here)


def _refs(schema: dict[str, Any]) -> Iterator[tuple[str, object]]:
    for node, path in _nodes(schema, ""):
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
