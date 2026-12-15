"""Workflow bindings and nodes use JMESPath with numeric arithmetic.

A graph is configuration an organization writes, so nothing in it may execute
code: no `eval`, no JavaScript, no template language with loops. JMESPath is a
declarative JSON query language - selections, projections, comparisons and a
fixed set of functions - with no assignment, no loops and no user-defined
functions. It is further narrowed here to the functions in `ALLOWED_FUNCTIONS`,
checked by walking the parsed expression, so what an expression may do is this
module's list rather than whatever a later JMESPath release adds.

An expression is checked when the config is validated - at publish and at every
draft-time validation - so a malformed one or a refused function is a
`GraphValidationError`. A runtime type mismatch or arithmetic failure raises
`ExpressionError`.
"""

import math
import operator
from functools import lru_cache
from typing import Any, TypedDict

from jmespath.lexer import Lexer
from jmespath.parser import Parser
from jmespath.visitor import TreeInterpreter

MAX_EXPRESSION_LENGTH = 1000
"""The longest expression a node accepts: long enough for any honest selection."""

ALLOWED_FUNCTIONS = frozenset(
    {
        "abs",
        "avg",
        "ceil",
        "contains",
        "ends_with",
        "floor",
        "join",
        "keys",
        "length",
        "max",
        "merge",
        "min",
        "not_null",
        "reverse",
        "sort",
        "starts_with",
        "sum",
        "to_array",
        "to_number",
        "to_string",
        "type",
        "values",
    }
)
"""Pure functions over the value at hand. `map`, `sort_by`, `max_by` and `min_by`
take an expression reference and are left out: nothing a node needs, and the
one way to make an expression's cost depend on nested evaluation."""


class ExpressionError(ValueError):
    """An expression that does not parse, calls a refused function, or fails on its data."""


def check(expression: str) -> str:
    """Return `expression` unchanged if it may be used, or raise `ExpressionError`.

    For a `field_validator`: a Pydantic `ValueError` becomes a field-scoped
    problem in the graph's validation report.
    """
    _compile(expression)
    return expression


_OPERATIONS = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "%": operator.mod,
}


class _Token(TypedDict):
    type: str
    value: object
    start: int
    end: int


class _ArithmeticNode(TypedDict):
    value: str
    children: list[dict[str, object]]


class _Lexer(Lexer):
    # Reuse JMESPath's quoted identifiers, strings and JSON literals verbatim.
    SIMPLE_TOKENS = {**Lexer.SIMPLE_TOKENS, "+": "add", "-": "add", "/": "product", "%": "product"}


class _Parser(Parser):
    # In the JMESPath Pratt parser, comparisons bind at 5 and flatten binds at 9.
    BINDING_POWER = {**Parser.BINDING_POWER, "add": 6, "product": 7}

    def _parse(self, expression: str) -> dict[str, object]:
        tokens: list[_Token] = []
        for token in _Lexer().tokenize(expression):
            previous = tokens[-1] if tokens else None
            if token["type"] == "number":
                # Keep negative indices and slice boundaries as signed integer tokens.
                if (
                    len(tokens) >= 2
                    and previous is not None
                    and previous["type"] == "add"
                    and previous["value"] == "-"
                    and tokens[-2]["type"] in ("lbracket", "colon")
                    and expression[token["end"] :].lstrip().startswith(("]", ":"))
                ):
                    token["value"] = -token["value"]
                    tokens.pop()
                elif (
                    len(tokens) >= 2
                    and previous is not None
                    and previous["type"] == "dot"
                    and tokens[-2]["type"] == "number"
                ):
                    start = tokens[-2]["start"]
                    token.update(
                        type="literal", value=_number(float(expression[start : token["end"]]))
                    )
                    del tokens[-2:]
            elif (
                token["type"] == "star"
                and previous
                and previous["type"]
                in {
                    "number",
                    "literal",
                    "unquoted_identifier",
                    "quoted_identifier",
                    "rparen",
                    "rbracket",
                    "current",
                }
            ):
                # A wildcard is still a wildcard in records[*], fields.* and *.
                token["type"] = "product"
            tokens.append(token)
        self._tokens = tokens
        self._index = 0
        result = self._expression()
        if self._current_token() != "eof":
            self._raise_parse_error_for_token(self._lookahead_token(0), "Unexpected token")
        return result

    def _token_nud_number(self, token: dict[str, object]) -> dict[str, object]:
        return self._token_nud_literal(token)

    def _token_nud_add(self, token: dict[str, object]) -> dict[str, object]:
        return {
            "type": "arithmetic",
            "value": token["value"],
            "children": [{"type": "literal", "value": 0, "children": []}, self._expression(8)],
        }

    def _token_led_add(self, left: dict[str, object]) -> dict[str, object]:
        token = self._lookahead_token(-1)
        return {
            "type": "arithmetic",
            "value": token["value"],
            "children": [left, self._expression(self.BINDING_POWER[token["type"]])],
        }

    _token_led_product = _token_led_add


def _number(value: object) -> int | float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ExpressionError("Arithmetic needs finite numbers")
    return value


class _Interpreter(TreeInterpreter):
    def visit_arithmetic(self, node: _ArithmeticNode, value: object) -> int | float:
        left, right = node["children"]
        operation = _OPERATIONS[node["value"]]
        return _number(
            operation(_number(self.visit(left, value)), _number(self.visit(right, value)))
        )


@lru_cache(maxsize=256)
def _compile(expression: str) -> dict[str, object]:
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(
            f"An expression may be at most {MAX_EXPRESSION_LENGTH} characters long"
        )
    try:
        # Do not use Parser.parse's shared cache, which also serves plain JMESPath.
        parsed = _Parser()._do_parse(expression)
        refused = sorted(_function_names(parsed) - ALLOWED_FUNCTIONS)
    except (ValueError, RecursionError) as exc:
        raise ExpressionError(
            f"This expression does not parse: {str(exc).splitlines()[0]}"
        ) from exc
    if refused:
        raise ExpressionError(f"These functions are not allowed here: {', '.join(refused)}")
    return parsed


def evaluate(expression: str, data: Any) -> Any:
    """Evaluate a checked `expression` against JSON-shaped `data`.

    Raises:
        ExpressionError: Invalid syntax, an incompatible value or an arithmetic error.
    """
    try:
        return _Interpreter().visit(_compile(expression), data)
    except ExpressionError:
        raise
    except (TypeError, ValueError, ArithmeticError, RecursionError) as exc:
        # JMESPath functions can propagate native errors, e.g. contains('text', 1).
        raise ExpressionError(f"This expression could not be evaluated: {exc}") from exc


def truthy(value: Any) -> bool:
    """JMESPath's own truthiness: false for null, false, and an empty string, list or object.

    Checked by identity and type rather than `value in (...)`: in Python `0 == False`,
    and JMESPath counts zero as true.
    """
    if value is None or value is False:
        return False
    return not (isinstance(value, str | list | dict) and not value)


def _function_names(node: dict[str, Any]) -> set[str]:
    """Every function an expression's parsed tree calls, at any depth."""
    names: set[str] = set()
    if node.get("type") == "expref":
        # No allowed function consumes these and the interpreter would return a non-JSON object.
        raise ExpressionError("Expression references are not allowed here")
    if node.get("type") == "function_expression":
        names.add(str(node.get("value")))
    if node.get("type") == "slice" and node["children"][2] == 0:
        raise ExpressionError("A slice step cannot be zero")
    for child in node.get("children", ()):
        if isinstance(child, dict):
            names |= _function_names(child)
    return names
