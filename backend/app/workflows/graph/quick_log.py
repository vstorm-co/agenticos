"""A Quick Log's message template: which references it holds, and how it renders.

A reference is `{{name}}` or `{{a.b}}`. The platform's names are `step`, `outcome`,
`output` (the step's whole output, or `output.a.b` a field of it), `input` (the whole
input the step was called with, or `input.a.b` a field of it) and `error.code` /
`error.message` on a failed step (`{{error}}` alone is its message as plain text); anything else reads the step's own output, so
`{{a.b}}` is `{{output.a.b}}`. A step whose output has a top-level field named
`output` or `input` reads it through the root: `{{output.output}}`; the bare
`{{output}}` and `{{input}}` are always the whole values. Rendering is lenient by design: the line is written
while a step settles, so a reference with no value renders empty and nothing here
raises. `error.details` is never readable; a failure's details can carry what the
step was handed.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)\s*\}\}")
"""A reference as written. Dotted names walk into an object."""

ERROR_FIELDS = frozenset({"code", "message"})
"""What of a failed step's error a message may read."""


def references(message: str) -> tuple[tuple[str, ...], ...]:
    """Every reference in `message`, as its path, in order of appearance."""
    return tuple(tuple(match.split(".")) for match in PLACEHOLDER.findall(message))


def refused_reference(path: tuple[str, ...]) -> bool:
    """Whether a message may not read `path`: anything of `error` but itself, its code and message."""
    return path[0] == "error" and not (
        len(path) == 1 or (len(path) == 2 and path[1] in ERROR_FIELDS)
    )


def _text(value: Any, limit: int) -> str:
    """`value` as text, cut at `limit` characters while it is built."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value[:limit]
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), default=str)
    parts: list[str] = []
    size = 0
    for chunk in encoder.iterencode(value):
        parts.append(chunk)
        size += len(chunk)
        if size >= limit:
            break
    return "".join(parts)[:limit]


def render(
    message: str,
    *,
    step: str,
    outcome: str,
    output: Mapping[str, Any] | None,
    error: Mapping[str, Any] | None,
    limit: int,
    node_input: Mapping[str, Any] | None = None,
) -> str:
    """`message` with each reference replaced by its value, or by nothing.

    `output` is what the step completed with, `error` what it failed with and
    `node_input` what it was called with, when that is known; a reference to
    anything missing renders empty. `{{output}}` and `{{input}}` are the whole
    values as compact JSON, `{{output.x}}` and `{{input.x}}` fields of them, and a
    bare `{{x}}` reads the output. A top-level output field named `output` or
    `input` is shadowed by the root of that name. The text is
    built only up to `limit` characters: a large output never becomes a large
    string, because this runs while the run's lock is held.
    """

    def value(path: tuple[str, ...]) -> str:
        if path == ("step",):
            return step
        if path == ("outcome",):
            return outcome
        if path == ("error",):
            return _text((error or {}).get("message"), limit)
        if path == ("output",):
            return _text(output, limit)
        if path == ("input",):
            return _text(node_input, limit)
        if refused_reference(path):
            return ""
        roots: dict[str, Mapping[str, Any] | None] = {
            "error": error,
            "output": output,
            "input": node_input,
        }
        rooted = path[0] in roots
        current: Any = roots[path[0]] if rooted else output
        for part in path[1:] if rooted else path:
            current = current.get(part) if isinstance(current, Mapping) else None
        return _text(current, limit)

    parts: list[str] = []
    size = 0
    position = 0
    for match in PLACEHOLDER.finditer(message):
        parts.append(message[position : match.start()])
        parts.append(value(tuple(match.group(1).split("."))))
        position = match.end()
        size += len(parts[-2]) + len(parts[-1])
        if size >= limit:
            break
    else:
        parts.append(message[position:])
    return "".join(parts)[:limit]
