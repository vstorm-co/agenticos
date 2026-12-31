"""The part of `orjson` that Mirage and Chroma's client call, on the standard library.

Every orjson release has unfixed memory-safety and key-confusion advisories
(CVE-2026-120506, CVE-2026-111182, CVE-2026-111186, CVE-2026-111189), so
`[tool.uv] exclude-dependencies` keeps it out of the deployment. Both libraries
import it unconditionally, though, and what a mount reads from a connected
service is what they would serialize with it. `app/__init__.py` calls `install`
before anything can import them.

The output matches orjson's for the values they pass, except that a very small or
very large float is spelled the way Python spells it (`1e-05`), which is the same
number in JSON. `tests/test_orjson_compat.py` pins the behaviour.
"""

import json
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import NoReturn
from uuid import UUID

JSONDecodeError = json.JSONDecodeError
JSONEncodeError = TypeError

OPT_INDENT_2 = 1 << 0
OPT_NON_STR_KEYS = 1 << 2
OPT_SERIALIZE_NUMPY = 1 << 4

_INT_MIN, _INT_MAX = -(2**63), 2**64 - 1


@dataclass(frozen=True, slots=True)
class Fragment:
    """JSON that is already written, included in the output as it is."""

    contents: bytes | str


def _key(key: object, option: int) -> str:
    if isinstance(key, str):
        return key
    if not option & OPT_NON_STR_KEYS:
        raise JSONEncodeError("Dict key must be str")
    return str(key)


def _container(items: list[str], brackets: str, option: int, depth: int) -> str:
    opening, closing = brackets
    if not items:
        return brackets
    if not option & OPT_INDENT_2:
        return opening + ",".join(items) + closing
    inner = "\n" + "  " * (depth + 1)
    return opening + inner + ("," + inner).join(items) + "\n" + "  " * depth + closing


def _encode(
    value: object, default: Callable[[object], object] | None, option: int, depth: int
) -> str:
    if value is None or isinstance(value, str | bool):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        if not _INT_MIN <= value <= _INT_MAX:
            raise JSONEncodeError("Integer exceeds 64-bit range")
        return json.dumps(value)
    if isinstance(value, float):
        return json.dumps(value) if math.isfinite(value) else "null"
    if isinstance(value, Fragment):
        contents = value.contents
        return contents.decode() if isinstance(contents, bytes) else contents
    if isinstance(value, dict):
        colon = ": " if option & OPT_INDENT_2 else ":"
        members = [
            json.dumps(_key(key, option), ensure_ascii=False)
            + colon
            + _encode(item, default, option, depth + 1)
            for key, item in value.items()
        ]
        return _container(members, "{}", option, depth)
    if isinstance(value, list | tuple):
        elements = [_encode(item, default, option, depth + 1) for item in value]
        return _container(elements, "[]", option, depth)
    if isinstance(value, datetime | date | time):
        return json.dumps(value.isoformat())
    if isinstance(value, UUID):
        return json.dumps(str(value))
    # numpy arrays and scalars, without importing numpy to recognise them.
    to_list = getattr(value, "tolist", None) if option & OPT_SERIALIZE_NUMPY else None
    if callable(to_list):
        return _encode(to_list(), default, option, depth)
    if default is not None:
        return _encode(default(value), default, option, depth)
    raise JSONEncodeError(f"Type is not JSON serializable: {type(value).__name__}")


def dumps(
    value: object, /, default: Callable[[object], object] | None = None, option: int | None = None
) -> bytes:
    """`value` as UTF-8 JSON, compact unless `OPT_INDENT_2` is set.

    Raises:
        JSONEncodeError: The value, or something in it, has no JSON form.
    """
    try:
        return _encode(value, default, option or 0, 0).encode()
    except UnicodeEncodeError as error:
        raise JSONEncodeError("str is not valid UTF-8: surrogates not allowed") from error


def _refuse_constant(name: str) -> NoReturn:
    raise JSONDecodeError(f"{name} is not JSON", name, 0)


def loads(data: bytes | bytearray | memoryview | str, /) -> object:
    """The value `data` holds, refusing `NaN` and `Infinity` as orjson does.

    Raises:
        JSONDecodeError: The text is not JSON.
    """
    text = bytes(data) if isinstance(data, memoryview) else data
    return json.loads(text, parse_constant=_refuse_constant)


def install() -> None:
    """Answer every later `import orjson` with this module."""
    sys.modules["orjson"] = sys.modules[__name__]
