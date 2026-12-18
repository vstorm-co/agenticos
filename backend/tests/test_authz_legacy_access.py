"""M8: keep the inventory of dependencies on services.access shrinking.

After migrating callers, run `uv run python tests/test_authz_legacy_access.py`
from backend/ and review the removed entries. The script refuses additions.
"""

import ast
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "docs/plans/authz/m8/legacy_access.txt"
LEGACY = {"resolve_access", "visible_resource_ids", "accessible_ids"}
MODULE = "app.services.access"


def _argument(call: ast.Call, name: str, position: int | None = None) -> str:
    for kw in call.keywords:
        if kw.arg == name:
            return ast.unparse(kw.value)
    if position is not None and len(call.args) > position:
        return ast.unparse(call.args[position])
    return "?"


def _mock_target(call: ast.Call) -> str | None:
    """Recognize string patches without counting prose or engine method patches."""
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if name not in {"patch", "object", "setattr", "getattr"}:
        return None
    for arg in call.args[:2]:
        if isinstance(arg, ast.JoinedStr):
            arg = arg.values[-1]
        if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str):
            continue
        if arg.value.rsplit(".", 1)[-1] not in LEGACY:
            continue
        if arg.value.endswith("AuthorizationService.accessible_ids") or (
            arg.value == "accessible_ids"
            and ast.unparse(call.args[0]).endswith("AuthorizationService")
        ):
            return None
        return arg.value
    return None


def _dependencies(source: str) -> Iterator[str]:
    """Track imported aliases and module calls, not AuthorizationService.accessible_ids."""
    tree = ast.parse(source)
    names: dict[str, str] = {}
    modules = {"access", MODULE}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == MODULE:
            for alias in node.names:
                if alias.name in LEGACY or alias.name == "*":
                    names[alias.asname or alias.name] = alias.name
                    yield f"import {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module == "app.services":
            modules.update(a.asname or a.name for a in node.names if a.name == "access")
        elif isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == MODULE)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if target := _mock_target(node):
            yield f"patch {target}"
        func = node.func
        if isinstance(func, ast.Name):
            helper = names.get(func.id, func.id)
        elif (
            isinstance(func, ast.Attribute)
            and func.attr in LEGACY
            and ast.unparse(func.value) in modules
        ):
            helper = func.attr
        else:
            continue
        if helper in LEGACY:
            kind = _argument(node, "resource_type")
            perm = _argument(node, "perm", 3)
            yield f"{helper} {kind} {perm}"


def _inventory() -> Counter[str]:
    sites: Counter[str] = Counter()
    this_file = Path(__file__).resolve()
    for directory in ("backend/app", "backend/tests", "backend/cli", "backend/scripts", "scripts"):
        for path in (ROOT / directory).rglob("*.py"):
            if path == this_file:
                continue
            source = path.read_text()
            if any(name in source for name in LEGACY):
                sites.update(f"{path.relative_to(ROOT)} {item}" for item in _dependencies(source))
    return sites


def _baseline() -> Counter[str]:
    result: Counter[str] = Counter()
    for line in BASELINE.read_text().splitlines():
        count, site = line.split(" ", 1)
        result[site] = int(count)
    return result


@pytest.mark.security
def test_legacy_dependencies_only_shrink() -> None:
    current = _inventory()
    baseline = _baseline()
    assert not current - baseline, f"Use AuthorizationService for new sites: {current - baseline}"
    assert not baseline - current, "Refresh M8 with uv run python tests/test_authz_legacy_access.py"


def test_inventory_distinguishes_engine_method_and_legacy_aliases() -> None:
    source = """
from app.services import access as old
from app.services.access import accessible_ids as batch
batch(db, ctx, rows, Perm.AGENTS_VIEW, resource_type=AGENT)
old.resolve_access(db, ctx, row, perm=perm, resource_type=kind)
authz.accessible_ids(principal, action, rows)
patch.object(AuthorizationService, "accessible_ids")
assert "resolve_access" not in entry_point
patch("app.services.example.resolve_access")
"""
    assert sorted(_dependencies(source)) == [
        "accessible_ids AGENT Perm.AGENTS_VIEW",
        "import accessible_ids",
        "patch app.services.example.resolve_access",
        "resolve_access kind perm",
    ]


if __name__ == "__main__":
    sites = _inventory()
    if BASELINE.exists() and (added := sites - _baseline()):
        raise SystemExit(f"New legacy access dependencies: {added}")
    BASELINE.parent.mkdir(exist_ok=True)
    BASELINE.write_text("".join(f"{count} {site}\n" for site, count in sorted(sites.items())))
