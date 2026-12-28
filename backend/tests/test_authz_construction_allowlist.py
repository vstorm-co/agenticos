"""M6 Phase 4: hand-built AuthContext / direct _context sites stay on an allowlist."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = ROOT / "docs/plans/authz/m6/construction_allowlist.yaml"
APP = ROOT / "backend/app"


def _allowlisted_paths() -> set[str]:
    data = yaml.safe_load(ALLOWLIST.read_text())
    return {entry["path"] for entry in data["entries"]}


def _hand_built_sites(*, needle: str) -> dict[str, list[int]]:
    """Sites matching `needle` outside services/authz and the AuthContext dataclass."""
    sites: dict[str, list[int]] = {}
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if "/services/authz/" in rel or rel.endswith("core/permissions.py"):
            continue
        lines = []
        for i, line in enumerate(path.read_text().splitlines(), 1):
            if needle in line:
                lines.append(i)
        if lines:
            sites[rel] = lines
    return sites


@pytest.mark.security
def test_hand_built_auth_context_sites_are_allowlisted() -> None:
    allowlisted = _allowlisted_paths()
    sites = _hand_built_sites(needle="AuthContext(")
    unexpected = sorted(set(sites) - allowlisted)
    stale = sorted(allowlisted - set(sites))
    assert not unexpected, (
        "new hand-built AuthContext sites; migrate to PrincipalService or add "
        f"allowlist entries with reasons: {unexpected}"
    )
    assert not stale, f"allowlist entries with no AuthContext( left; drop them: {stale}"


@pytest.mark.security
def test_direct_context_construction_stays_in_authz() -> None:
    """Named facts methods wrap `_context`; call sites outside authz must not use it."""
    sites = _hand_built_sites(needle="PrincipalService._context(")
    assert not sites, (
        "direct PrincipalService._context outside services/authz; migrate to a named "
        f"facts method (for_member, for_socket_member, …): {sites}"
    )


@pytest.mark.security
def test_allowlist_entries_name_a_reason() -> None:
    data = yaml.safe_load(ALLOWLIST.read_text())
    bare = [e["path"] for e in data["entries"] if not str(e.get("reason", "")).strip()]
    assert not bare
