"""Exercise probe startup and cleanup without connecting to a Docker daemon."""

import os
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "evals/stale_file_check/run.sh"


@pytest.mark.parametrize("failure", ["network", "sandbox", "stopped", "none"])
def test_probe_removes_only_resources_it_created(tmp_path: Path, failure: str) -> None:
    commands = {
        "uname": "echo Linux",
        "stat": "echo 987",
        "openssl": "echo test-token",
        "curl": "exit 0",
        "uv": 'echo measured >> "$LOG"',
        "docker": """
echo "$*" >> "$LOG"
case "$1 $2" in
    "network create") [ "$FAIL" != network ] || exit 1; echo net-id ;;
    "create --name")
        case "$3" in
            *-db) echo db-id ;;
            *-sandboxd) [ "$FAIL" != sandbox ] || exit 1; echo sandbox-id ;;
        esac ;;
    "exec db-id") [ "$FAIL" != stopped ] ;;
    "inspect --format") echo false ;;
esac
""",
    }
    for name, body in commands.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o700)
    log = tmp_path / "commands"
    result = subprocess.run(
        ["/bin/bash", str(SCRIPT)],
        env={
            "PATH": f"{tmp_path}{os.pathsep}/usr/bin:/bin",
            "LOG": str(log),
            "FAIL": failure,
            "PROBE_PREFIX": "team.probe",
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    calls = log.read_text().splitlines()
    assert re.fullmatch(r"network create team\.probe-[a-zA-Z0-9]{6}-net", calls[0])
    assert (result.returncode == 0) == (failure == "none")
    assert ("measured" in calls) == (failure == "none")
    if failure == "network":
        assert len(calls) == 1
        return
    assert any("--group-add 987 " in call for call in calls)
    assert calls[-1] == "network rm net-id"
    removed = [call for call in calls if call.startswith("rm -f ")]
    assert removed == (
        ["rm -f db-id"] if failure == "sandbox" else ["rm -f db-id", "rm -f sandbox-id"]
    )
    if failure == "stopped":
        assert "did not become ready" in result.stderr
