"""The stand-in for orjson, which no release makes safe to install."""

import importlib
import importlib.metadata
import json
import tomllib
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import numpy
import pytest

from app import orjson_compat as orjson

BACKEND = Path(__file__).parents[1]


def test_orjson_is_neither_locked_nor_installed() -> None:
    locked = tomllib.loads((BACKEND / "uv.lock").read_text())["package"]
    assert "orjson" not in {package["name"] for package in locked}
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.version("orjson")


@pytest.mark.parametrize(
    "name", ["mirage.core.render.json", "mirage.core.postgres.read", "chromadb.api.fastapi"]
)
def test_the_libraries_that_need_orjson_get_the_stand_in(name: str) -> None:
    assert vars(importlib.import_module(name))["orjson"] is orjson


def test_a_value_is_written_as_orjson_writes_it() -> None:
    value = {
        "at": datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=UTC).replace(tzinfo=None),
        "utc": datetime(2026, 1, 2, tzinfo=UTC),
        "day": date(2026, 1, 2),
        "time": time(1, 2),
        "id": UUID(int=1),
        "nan": float("nan"),
        "text": 'é "quoted"\n',
        "flags": [True, None, 1, 1.5],
        "pair": (1, orjson.Fragment(b"1e-7"), orjson.Fragment("2")),
        "empty": [[], {}],
    }
    assert orjson.dumps(value).decode() == (
        '{"at":"2026-01-02T03:04:05.000006","utc":"2026-01-02T00:00:00+00:00",'
        '"day":"2026-01-02","time":"01:02:00","id":"00000000-0000-0000-0000-000000000001",'
        '"nan":null,"text":"é \\"quoted\\"\\n","flags":[true,null,1,1.5],'
        '"pair":[1,1e-7,2],"empty":[[],{}]}'
    )


def test_indented_output_matches_orjson() -> None:
    value = {"a": [1, {"b": "é"}], "c": [], "d": {}}
    assert (
        orjson.dumps(value, option=orjson.OPT_INDENT_2)
        == (
            '{\n  "a": [\n    1,\n    {\n      "b": "é"\n    }\n  ],\n  "c": [],\n  "d": {}\n}'
        ).encode()
    )


def test_an_unknown_type_goes_through_default() -> None:
    assert orjson.dumps({"price": Decimal("1.50")}, default=str) == b'{"price":"1.50"}'


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({1: 2}, "Dict key must be str"),
        (2**64, "64-bit"),
        ("\ud800", "surrogates"),
        ({"x": {1}}, "not JSON serializable: set"),
        (numpy.array([1]), "not JSON serializable: ndarray"),
    ],
)
def test_a_value_with_no_json_form_is_refused(value: object, message: str) -> None:
    with pytest.raises(orjson.JSONEncodeError, match=message):
        orjson.dumps(value)


def test_options_admit_numpy_and_other_keys() -> None:
    value = {"v": numpy.array([[1.5, 2.0]]), "n": numpy.int64(3)}
    assert orjson.dumps(value, option=orjson.OPT_SERIALIZE_NUMPY) == b'{"v":[[1.5,2.0]],"n":3}'
    assert orjson.dumps({1: 2}, option=orjson.OPT_NON_STR_KEYS) == b'{"1":2}'


def test_strings_followed_by_numbers_in_nested_lists_stay_intact() -> None:
    """The shapes that overflow orjson's buffer (CVE-2026-111186, CVE-2026-120506)."""
    value = [["\x00" * 4000, *range(200)], [[[[]]]] * 500]
    assert json.loads(orjson.dumps(value)) == value


@pytest.mark.parametrize("data", ['{"a":1}', b'{"a":1}', bytearray(b'{"a":1}')])
def test_json_is_read_from_text_and_bytes(data: str | bytes | bytearray) -> None:
    assert orjson.loads(data) == {"a": 1}


def test_a_released_view_is_refused_rather_than_read() -> None:
    view = memoryview(b'{"a":1}')
    assert orjson.loads(view) == {"a": 1}
    view.release()
    with pytest.raises(ValueError, match="released"):
        orjson.loads(view)


@pytest.mark.parametrize("text", ["NaN", "-Infinity", "{"])
def test_text_that_is_not_json_is_refused(text: str) -> None:
    with pytest.raises(orjson.JSONDecodeError):
        orjson.loads(text)
