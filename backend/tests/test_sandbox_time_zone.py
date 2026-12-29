"""A sandbox's commands keep the clock of the person the run is for."""

from pathlib import Path

import pytest
from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

from app.agents.capabilities.sandbox._time_zone import TimeZoneWorkspace, zoned

pytestmark = pytest.mark.anyio

_PRINT_TZ = ["sh", "-c", 'printf %s "$TZ"']


def _local(root: Path) -> Workspace:
    return Workspace(LocalWorkspaceBackend(root))


async def test_every_command_runs_in_the_zone(tmp_path: Path) -> None:
    workspace = TimeZoneWorkspace(_local(tmp_path), zone="Asia/Ho_Chi_Minh")

    result = await workspace.run(_PRINT_TZ)

    assert result.stdout == "Asia/Ho_Chi_Minh"


async def test_the_zone_reaches_the_clock_a_program_reads(tmp_path: Path) -> None:
    """Not only the variable: `date` prints the person's offset, not UTC's."""
    workspace = TimeZoneWorkspace(_local(tmp_path), zone="Asia/Ho_Chi_Minh")

    result = await workspace.run(["date", "+%z"])

    assert result.stdout.strip() == "+0700"


async def test_a_command_s_own_environment_is_kept_and_its_own_zone_wins(tmp_path: Path) -> None:
    """A coding harness's credential travels in `env`; a command may ask for UTC itself."""
    workspace = TimeZoneWorkspace(_local(tmp_path), zone="Asia/Ho_Chi_Minh")

    kept = await workspace.run(
        ["sh", "-c", 'printf "%s %s" "$TZ" "$KEY"'], env={"KEY": "from-the-call"}
    )
    overridden = await workspace.run(_PRINT_TZ, env={"TZ": "UTC"})

    assert kept.stdout == "Asia/Ho_Chi_Minh from-the-call"
    assert overridden.stdout == "UTC"


async def test_a_shell_line_and_a_working_directory_pass_through(tmp_path: Path) -> None:
    (tmp_path / "inner").mkdir()
    workspace = TimeZoneWorkspace(_local(tmp_path), zone="Europe/Warsaw")

    result = await workspace.run(  # noqa: S604 - a fixed line, in a temporary directory
        'printf "%s %s" "$TZ" "$(basename "$PWD")"', shell=True, cwd="inner"
    )

    assert result.stdout == "Europe/Warsaw inner"


@pytest.mark.security
@pytest.mark.parametrize(
    "zone", ["Mars/Olympus", "asia/ho_chi_minh", "../etc/passwd", "UTC\nLD_PRELOAD=/tmp/x", ""]
)
def test_only_a_zone_reaches_a_command_s_environment(tmp_path: Path, zone: str) -> None:
    with pytest.raises(ValueError, match="not an IANA time zone"):
        TimeZoneWorkspace(_local(tmp_path), zone=zone)


async def test_no_zone_leaves_the_workspace_as_it_was(tmp_path: Path) -> None:
    workspace = _local(tmp_path)

    assert zoned(workspace, None) is workspace
    wrapped = zoned(workspace, "Asia/Ho_Chi_Minh")
    assert isinstance(wrapped, TimeZoneWorkspace)
    assert wrapped.wrapped is workspace
    assert wrapped.zone == "Asia/Ho_Chi_Minh"
    # The provider underneath every wrapper, which tools test for, is unchanged.
    assert wrapped.backend is workspace.backend
