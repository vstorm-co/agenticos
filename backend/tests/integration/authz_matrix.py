"""Run a characterization matrix from its YAML file.

The matrix file in `docs/plans/authz/m0/matrices/` is the one place a case's
principal and expected answer are written. A test module only says how to build
each case's situation and which entry point to ask, registered under the case's
ID with `case`; `check` runs that setup and compares what it did with the file.

A case changes its expected answer in the YAML alone, so a fix that flips a
`suspicious` case cannot do it by editing the test.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import yaml

from tests.integration.authz_world import Outcome, World

MATRICES = Path(__file__).resolve().parents[3] / "docs" / "plans" / "authz" / "m0" / "matrices"

# The key every matrix test records its row under; `conftest.py` prints the rows.
PROPERTY = "authz_matrix_row"

type Setup = Callable[[World], Awaitable[Outcome]]


@dataclass(frozen=True)
class MatrixCase:
    """The fields of one matrix entry a test needs."""

    id: str
    principal: str
    action: str
    resource: str
    expected: Outcome
    pinned: str


def _text(entry: dict[str, object], key: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str):
        raise TypeError(f"{entry.get('id')}: {key} is not text")
    return value


def _pinned(entry: dict[str, object]) -> str:
    pinned = _text(entry, "pinned_as")
    findings = entry.get("finding_ids") or []
    if not isinstance(findings, list):
        raise TypeError(f"{entry.get('id')}: finding_ids is not a list")
    return f"{pinned} ({', '.join(str(f) for f in findings)})" if findings else pinned


def _expected(entry: dict[str, object]) -> Outcome:
    expected = _text(entry, "expected")
    for outcome in get_args(Outcome):
        if expected == outcome:
            return outcome
    raise ValueError(f"{entry.get('id')}: expected {expected!r} is not a matrix answer")


def load(area: str) -> dict[str, MatrixCase]:
    """Every case of `matrices/<area>.yaml`, by ID, in file order."""
    document = yaml.safe_load((MATRICES / f"{area}.yaml").read_text())
    cases: dict[str, MatrixCase] = {}
    for entry in document["entries"]:
        case = MatrixCase(
            id=_text(entry, "id"),
            principal=_text(entry, "principal"),
            action=_text(entry, "action"),
            resource=_text(entry, "resource"),
            expected=_expected(entry),
            pinned=_pinned(entry),
        )
        cases[case.id] = case
    return cases


def registry() -> tuple[dict[str, Setup], Callable[[str], Callable[[Setup], Setup]]]:
    """A module's setups, and the decorator registering one under a case ID."""
    setups: dict[str, Setup] = {}

    def case(case_id: str) -> Callable[[Setup], Setup]:
        def register(setup: Setup) -> Setup:
            if case_id in setups:
                raise ValueError(f"{case_id} has two setups")
            setups[case_id] = setup
            return setup

        return register

    return setups, case


async def check(
    world: World,
    case: MatrixCase,
    setups: dict[str, Setup],
    record_property: Callable[[str, object], None],
) -> None:
    """Run `case`'s setup and assert it acted as the case's principal and got its answer.

    The row for the summary table is recorded before the assertions, so a case
    that fails still shows what it got.
    """
    setup = setups.get(case.id)
    assert setup is not None, f"{case.id} is in the matrix but no setup is registered for it"
    got = "error"
    try:
        got = await setup(world)
    finally:
        record_property(
            PROPERTY,
            {
                "case": case.id,
                "principal": case.principal,
                "action": case.action,
                "expected": case.expected,
                "got": got,
                "pinned": case.pinned,
            },
        )
    assert world.acted_as == {case.principal}, (
        f"{case.id} is {case.principal}'s case, but its setup acted as {sorted(world.acted_as)}"
    )
    assert got == case.expected, (
        f"{case.id}: {case.principal} - {case.action} - {case.resource}: "
        f"the matrix expects {case.expected}, the code answered {got}"
    )
