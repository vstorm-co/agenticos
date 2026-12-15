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
enforced. Each dropped keyword is reported so the run can say which constraint
went unchecked until the agent is republished.

The walk mirrors the validator's own: the values of `enum`, `const`,
`default`, `examples` and `dependentRequired` are data, and the keys of
`properties`, `$defs` and the other name maps are names, not keywords.
"""

import copy
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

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
            pattern taken out of it.
    """

    path: str
    keyword: str

    @property
    def note(self) -> str:
        """What went unchecked, and what to do about it."""
        return (
            f"`{self.keyword}` at {self.path or 'the root'} was not checked: the answer "
            "validator does not support it. Republish the agent with a supported schema "
            "to enforce it again."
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
    runnable, relaxed = runnable_output_schema(schema)
    problems = [
        _refusal(keyword) for keyword in relaxed if keyword.keyword != "additionalProperties"
    ]
    problems += [
        f"`$ref` {ref!r} at {path or 'the root'} must point inside the schema, as `#/...`"
        for path, ref in _refs(runnable)
        if not _resolves(runnable, ref)
    ]
    if problems:
        return problems
    try:
        StructuredDict(runnable, validate=True)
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


def _relax(schema: dict[str, Any]) -> tuple[RelaxedKeyword, ...]:
    """Drop what the validator refuses from `schema`, in place."""
    relaxed: list[RelaxedKeyword] = []
    nodes = list(_nodes(schema, ""))
    for node, path in nodes:
        pattern = node.get("pattern")
        if isinstance(pattern, str) and not _linear(pattern):
            del node["pattern"]
            relaxed.append(RelaxedKeyword(path, "pattern"))
        patterns = node.get("patternProperties")
        if isinstance(patterns, dict):
            unmatched = [key for key in patterns if not _linear(key)]
            for key in unmatched:
                del patterns[key]
                relaxed.append(
                    RelaxedKeyword(f"{path}/patternProperties/{_escape(key)}", "patternProperties")
                )
            if unmatched and "additionalProperties" in node:
                # The names that pattern covered are additional properties now, and
                # an `additionalProperties` that refuses them would tighten the schema.
                del node["additionalProperties"]
                relaxed.append(RelaxedKeyword(path, "additionalProperties"))
            if not patterns:
                del node["patternProperties"]
        if path and "$schema" in node:
            del node["$schema"]
            relaxed.append(RelaxedKeyword(path, "$schema"))
    dropped_pattern = any(keyword.keyword == "patternProperties" for keyword in relaxed)
    if dropped_pattern or any("patternProperties" in node for node, _ in nodes):
        # Refused beside `patternProperties`; and after a dropped pattern it would
        # refuse names that pattern allowed.
        for node, path in nodes:
            if "unevaluatedProperties" in node:
                del node["unevaluatedProperties"]
                relaxed.append(RelaxedKeyword(path, "unevaluatedProperties"))
    return tuple(relaxed)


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
