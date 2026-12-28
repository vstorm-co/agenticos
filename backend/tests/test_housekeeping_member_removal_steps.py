"""Removal's summary names every step `end_membership` takes, and nothing it does not."""

import ast
import inspect
import textwrap
from typing import get_args

from app.schemas.housekeeping import RemovalStepKind
from app.services.housekeeping.member_estate import END_MEMBERSHIP_STEPS
from app.services.member import end_membership


def _awaited_calls() -> list[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(end_membership)))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            func = node.value.func
            if isinstance(func, ast.Attribute):
                owner = func.value.func if isinstance(func.value, ast.Call) else func.value
                names.append(f"{ast.unparse(owner)}.{func.attr}")
            else:
                names.append(ast.unparse(func))
    return names


def test_every_call_end_membership_awaits_is_accounted_for_and_none_is_left_over() -> None:
    assert _awaited_calls() == list(END_MEMBERSHIP_STEPS)


def test_every_step_the_summary_names_is_one_end_membership_takes() -> None:
    named = [what for what in END_MEMBERSHIP_STEPS.values() if what is not None]

    assert sorted(named) == sorted(get_args(RemovalStepKind))
    assert len(named) == len(set(named))
