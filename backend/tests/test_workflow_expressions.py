"""Workflow expressions share one syntax across checks, bindings and nodes."""

import pytest

from app.workflows.nodes import _expr


@pytest.mark.parametrize(
    ("expression", "result"),
    [
        ("2.5", 2.5),
        ("{n: -1.5}", {"n": -1.5}),
        ("records[0].fields.number + 1", 5),
        ("@.n*2 - 1", 7),
        ("(n + 4) / 2 + 1 * 3", 7),
        ("n % 2 == 0", True),
        ("n - 2 - 1", 1),
        ("-n + +1.5", -2.5),
        ("sum(items[1:]) + `1`", 6),
        ("items[::-1]", [3, 2, 1]),
        ("items[-2:-1]", [2]),
        ("items[:1]", [1]),
        ("items[-1] * 2", 6),
        ("records[*].fields.number", [4]),
        ("records[0].fields.*", [4]),
        ("join('+', ['a-b','c/d'])", "a-b+c/d"),
        ('"x+y"*n', 12),
        ("{total: n*2, tax: n / 4}", {"total": 8, "tax": 1}),
        ("items[?@ % 2 == 1]", [1, 3]),
    ],
)
def test_arithmetic_and_query_syntax(expression: str, result: object) -> None:
    data = {"records": [{"fields": {"number": 4}}], "n": 4, "items": [1, 2, 3], "x+y": 3}
    assert _expr.check(expression) == expression
    assert _expr.evaluate(expression, data) == result


@pytest.mark.parametrize(
    "expression",
    [
        "a b",
        "a +",
        "source[::0]",
        "map(&x, items) + 1",
        "&x",
        "unknown_function(1) + 1",
        "1.1.1",
        "x" * (_expr.MAX_EXPRESSION_LENGTH + 1),
    ],
)
def test_invalid_expressions_fail_the_syntax_check(expression: str) -> None:
    with pytest.raises(_expr.ExpressionError):
        _expr.check(expression)


@pytest.mark.parametrize(
    "expression",
    [
        "n / 0",
        "n % 0",
        "`true` * 1",
        "'text' * 3",
        "missing + 1",
        "length(n)",
        "contains('text', 1)",
    ],
)
def test_arithmetic_requires_finite_numbers(expression: str) -> None:
    with pytest.raises(_expr.ExpressionError):
        _expr.evaluate(expression, {"n": 4})
