"""A sandbox's clock, in the zone of the person the run is for.

A sandbox image keeps UTC, so `date`, a Python `datetime.now()` and a file's
modification time all read seven hours early for somebody in Hanoi, and a report
an agent writes "for today" can be yesterday's. The zone is not something a
sandbox can be created with: `sandboxd` takes no container settings from a
client, deliberately, and one session is shared by every run of its scope -
somebody in Warsaw and somebody in Hanoi may work in the same conversation's
container. So it travels the way per-run facts already do, as `TZ` on each
command, which every program reading the C library's clock honours.
"""

from collections.abc import Mapping

from pydantic_ai.workspaces import CommandResult, Workspace, WorkspaceCommand, WrapperWorkspace

from app.agents.prompt_variables import is_zone_name


class TimeZoneWorkspace(WrapperWorkspace):
    """Runs every command with `TZ` set to one zone, unless the command sets its own."""

    def __init__(self, wrapped: Workspace, *, zone: str) -> None:
        """Wrap `wrapped`.

        Raises:
            ValueError: If `zone` is not an IANA zone name, spelled as the tz
                database spells it - which is also what keeps anything but a zone
                out of a command's environment.
        """
        if not is_zone_name(zone):
            raise ValueError(f"{zone!r} is not an IANA time zone, such as Asia/Ho_Chi_Minh")
        super().__init__(wrapped)
        self.zone = zone

    async def run(
        self,
        command: WorkspaceCommand,
        *,
        shell: bool = False,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        cwd: str | None = None,
    ) -> CommandResult:
        return await super().run(
            command,
            shell=shell,
            env={"TZ": self.zone, **(env or {})},
            timeout=timeout,
            cwd=cwd,
        )


def zoned(workspace: Workspace, zone: str | None) -> Workspace:
    """`workspace`, its commands run in `zone`; as it is when there is no zone to keep."""
    return workspace if zone is None else TimeZoneWorkspace(workspace, zone=zone)
