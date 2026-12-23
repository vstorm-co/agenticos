"""M10: the second identity type and its conversions stay gone."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "backend/app"
TESTS = ROOT / "backend/tests"


def _sites(*, root: Path, needle: str) -> dict[str, list[int]]:
    sites: dict[str, list[int]] = {}
    for path in sorted(root.rglob("*.py")):
        lines = [i for i, line in enumerate(path.read_text().splitlines(), 1) if needle in line]
        if lines and path.name != "test_authz_construction_allowlist.py":
            sites[path.relative_to(ROOT).as_posix()] = lines
    return sites


@pytest.mark.security
def test_auth_context_is_not_a_second_identity_type() -> None:
    app_hits = _sites(root=APP, needle="AuthContext")
    test_hits = _sites(root=TESTS, needle="AuthContext")
    assert not app_hits, f"AuthContext remains in backend/app: {app_hits}"
    assert not test_hits, f"AuthContext remains in backend/tests: {test_hits}"


@pytest.mark.security
def test_identity_conversions_are_gone() -> None:
    for needle in ("context_facts", "as_auth_context"):
        app_hits = _sites(root=APP, needle=needle)
        test_hits = _sites(root=TESTS, needle=needle)
        assert not app_hits, f"{needle} remains in backend/app: {app_hits}"
        assert not test_hits, f"{needle} remains in backend/tests: {test_hits}"


@pytest.mark.security
def test_direct_context_construction_stays_in_authz() -> None:
    """Named facts methods build Principal; call sites outside authz must not use `_context`."""
    sites = _sites(root=APP, needle="PrincipalService._context(")
    outside = {path: lines for path, lines in sites.items() if "/services/authz/" not in path}
    assert not outside, (
        "direct PrincipalService._context outside services/authz; migrate to a named "
        f"facts method (for_member, for_socket_member, …): {outside}"
    )
