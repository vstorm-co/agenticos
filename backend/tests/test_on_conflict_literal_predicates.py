"""Every `ON CONFLICT` that names a partial index states its predicate without a parameter.

PostgreSQL proves that a conflict target matches a partial index when it plans the
insert. A long-lived connection replans a repeated statement generically, without
its parameter values, so a predicate such as `status = $1` stops matching and the
insert fails with "there is no unique or exclusion constraint matching the ON
CONFLICT specification".
"""

import ast
from pathlib import Path

_APP = Path(__file__).resolve().parents[1] / "app"


def _literal(node: ast.expr) -> bool:
    """`text("...")`, or a column tested against `None`, which renders as `IS [NOT] NULL`."""
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name) and node.func.id == "text":
        return True
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr in {"is_", "is_not"}
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value is None
    )


def _predicates(source: str) -> list[tuple[int, bool]]:
    """Each `index_where=` in the source: its line, and whether it is literal."""
    return [
        (keyword.value.lineno, _literal(keyword.value))
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "index_where"
    ]


def test_no_partial_index_conflict_target_binds_a_parameter() -> None:
    checked, bound = 0, []
    for path in sorted(_APP.rglob("*.py")):
        for line, literal in _predicates(path.read_text()):
            checked += 1
            if not literal:
                bound.append(f"{path.relative_to(_APP.parent)}:{line}")

    assert checked, "no index_where= found under app/"
    assert not bound, (
        "index_where binds a parameter at "
        + ", ".join(bound)
        + ". Pass the index's own postgresql_where as text(...), "
        "e.g. text(\"status = 'pending'\")."
    )


def test_a_compared_value_is_bound_and_text_or_a_null_test_is_not() -> None:
    source = """
insert(T).on_conflict_do_nothing(index_elements=["a"], index_where=T.status == "pending")
insert(T).on_conflict_do_nothing(index_elements=["a"], index_where=text("status = 'pending'"))
insert(T).on_conflict_do_nothing(index_elements=["a"], index_where=T.key.is_not(None))
insert(T).on_conflict_do_nothing(index_elements=["a"], index_where=and_(T.key.is_(None)))
"""

    assert _predicates(source) == [(2, False), (3, True), (4, True), (5, False)]
