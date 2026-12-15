"""The fastmcp override holds only while no MCP server is reached over stdio.

`pydantic-ai-slim` caps `fastmcp-slim` below 4.2.6 because, from that release, a
dropped kept-alive stdio client leaves its server process running.
`backend/pyproject.toml` overrides the cap. That is safe only while every MCP
server here is reached over HTTP, and needed only while slim still caps it.
These tests fail when either stops being true.
"""

import ast
import json
import tomllib
from importlib.metadata import requires, version
from pathlib import Path
from urllib.parse import urlparse

import pytest
from packaging.requirements import Requirement
from packaging.version import Version
from pydantic import BaseModel, ValidationError

from app.agents.mcp import McpServerSpec, validate_mcp_url
from app.agents.spec import OrgMcpServerRef, PersonalMcpServerRef, PlatformMcpServerRef
from app.core.sanitize import SSRFBlockedError

pytestmark = pytest.mark.anyio

_BACKEND = Path(__file__).parents[1]
_CATALOG = _BACKEND / "app" / "core" / "catalog"
_LEAKING_RELEASE = Version("4.2.6")
_LAUNCH_FIELDS = frozenset({"command", "args", "env", "cwd", "transport"})


def _names(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def _slim_caps() -> list[Requirement]:
    return [
        requirement
        for line in requires("pydantic-ai-slim") or []
        if (requirement := Requirement(line)).name == "fastmcp-slim"
        and requirement.marker is not None
        and requirement.marker.evaluate({"extra": "mcp"})
    ]


def test_no_module_reaches_an_mcp_server_over_stdio() -> None:
    """No stdio transport, client or server parameters anywhere in the application."""
    offenders = {
        f"{path.relative_to(_BACKEND)}: {name}"
        for path in sorted((_BACKEND / "app").rglob("*.py"))
        for name in _names(ast.parse(path.read_text(), filename=str(path)))
        if "stdio" in name.lower()
    }

    assert not offenders, (
        "A stdio MCP transport would leak its server process under the fastmcp "
        "override in backend/pyproject.toml: remove the override before adding one."
    )


@pytest.mark.parametrize("catalog", ["mcp_servers.json", "mcp_registry.json"])
def test_every_catalog_server_is_reached_over_https(catalog: str) -> None:
    """An empty address is one the person connecting fills in, and that is checked too."""
    entries = json.loads((_CATALOG / catalog).read_text())

    assert entries
    assert {urlparse(entry["url"]).scheme for entry in entries} <= {"https", ""}


@pytest.mark.security
@pytest.mark.parametrize(
    "address",
    [
        "stdio://server",
        "npx -y @scope/server",
        "uvx mcp-server",
        "file:///usr/local/bin/server",
    ],
)
async def test_a_connection_cannot_name_a_local_command(address: str) -> None:
    with pytest.raises(SSRFBlockedError):
        await validate_mcp_url(address, honour_allowlist=True)


@pytest.mark.parametrize("ref", [OrgMcpServerRef, PersonalMcpServerRef, PlatformMcpServerRef])
def test_a_spec_names_an_mcp_server_only_by_its_connection(ref: type[BaseModel]) -> None:
    assert not _LAUNCH_FIELDS & set(ref.model_fields)
    with pytest.raises(ValidationError):
        ref.model_validate({"command": "npx", "args": ["-y", "@scope/server"]})


def test_the_server_a_run_attaches_is_an_address() -> None:
    fields = set(McpServerSpec.__dataclass_fields__)

    assert "url" in fields
    assert not _LAUNCH_FIELDS & fields


def test_fastmcp_and_the_slim_package_it_wraps_stay_on_one_release() -> None:
    """`fastmcp` holds no code and pins `fastmcp-slim` to its own version.

    The override replaces that pin, so a bump of `fastmcp` alone would leave the
    code serving our MCP server behind.
    """
    assert version("fastmcp-slim") == version("fastmcp"), (
        "fastmcp and fastmcp-slim are on different releases. Run "
        "`uv lock --upgrade-package fastmcp --upgrade-package fastmcp-slim` in backend/."
    )


def test_the_override_is_dropped_once_slim_no_longer_caps_fastmcp() -> None:
    """While slim refuses 4.2.6, the override is what lets the lock carry it.

    When this fails, slim has dropped the cap (pydantic/pydantic-ai#15175): remove
    `fastmcp-slim` from `override-dependencies` in backend/pyproject.toml.
    """
    overrides = tomllib.loads((_BACKEND / "pyproject.toml").read_text())["tool"]["uv"][
        "override-dependencies"
    ]
    caps = _slim_caps()

    assert any(Requirement(line).name == "fastmcp-slim" for line in overrides)
    assert caps
    assert all(not cap.specifier.contains(_LEAKING_RELEASE) for cap in caps), (
        "pydantic-ai-slim no longer caps fastmcp-slim below 4.2.6: remove the override."
    )
    assert Version(version("fastmcp-slim")) >= _LEAKING_RELEASE
