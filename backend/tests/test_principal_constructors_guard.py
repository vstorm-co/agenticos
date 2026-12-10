"""Named principals are built in one place: `app/services/authz/` (authz plan, M1).

The constructors moved into `PrincipalService` were deleted, not wrapped: two names
for one rule is how a fix lands in one copy and not the other (#640). This fails on
a function or method that brings an old name back anywhere under `app/`, and on a
second class or module defining `PrincipalService`.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
AUTHZ = APP / "services" / "authz"
MOVED = {
    "member_context",
    "decider_context",
    "acting_member",
    "publisher_context",
    "agent_context",
    "job_context",
    "_creator_context",
}


def _definitions() -> list[tuple[Path, ast.AST]]:
    found = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.append((path, node))
    return found


def test_no_moved_constructor_is_defined_again() -> None:
    again = [
        f"{path.relative_to(APP.parent)}:{node.lineno} {node.name}"
        for path, node in _definitions()
        if not isinstance(node, ast.ClassDef) and node.name in MOVED
    ]

    assert again == []


def test_principal_service_is_defined_only_in_the_authz_package() -> None:
    homes = [
        path
        for path, node in _definitions()
        if isinstance(node, ast.ClassDef) and node.name == "PrincipalService"
    ]

    assert homes == [AUTHZ / "principals.py"]
