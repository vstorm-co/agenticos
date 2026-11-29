"""Compose must isolate native browsers while keeping the daemon on the same bridge."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
FILES = ("docker-compose.yml", "docker-compose-dev.yml", "docker-compose-prod.yml")


@pytest.fixture(scope="module")
def compose() -> str:
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("Docker Compose CLI is not installed")
    result = subprocess.run([docker, "compose", "version"], capture_output=True, timeout=10)
    if result.returncode:
        pytest.skip("Docker Compose plugin is not installed")
    return docker


def _network(docker: str, source: str, project: str, override: str | None, folder: Path) -> str:
    document = yaml.safe_load((ROOT / source).read_text())
    runtime = document["services"]["sandboxd"]["environment"]["SANDBOXD_RUNTIMES"]
    # Keep the real interpolation and network declaration, without unrelated
    # deployment env files, secrets, images or running containers.
    path = folder / "compose.yml"
    path.write_text(
        yaml.safe_dump(
            {
                "services": {
                    "sandboxd": {
                        "image": "unused:configuration-only",
                        "environment": {"SANDBOXD_RUNTIMES": runtime},
                        "networks": ["browser-sessions"],
                    }
                },
                "networks": {"browser-sessions": document["networks"]["browser-sessions"]},
            }
        )
    )
    env = {"PATH": os.environ["PATH"], "COMPOSE_DISABLE_ENV_FILE": "1"}
    if override is not None:
        env["AGENTICOS_BROWSER_NETWORK"] = override
    result = subprocess.run(
        [
            docker,
            "compose",
            "--project-name",
            project,
            "-f",
            str(path),
            "config",
            "--format",
            "json",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    resolved = json.loads(result.stdout)
    network = resolved["networks"]["browser-sessions"]
    entry = json.loads(resolved["services"]["sandboxd"]["environment"]["SANDBOXD_RUNTIMES"])
    assert entry["browser"]["network_mode"] == network["name"]
    assert network["internal"] is True
    assert isinstance(network["name"], str)
    return network["name"]


@pytest.mark.parametrize("source", FILES)
def test_browser_bridge_is_isolated_between_compose_projects(
    compose: str,
    source: str,
    tmp_path: Path,
) -> None:
    first = _network(compose, source, "alpha", None, tmp_path)
    second = _network(compose, source, "beta", None, tmp_path)
    assert first == "alpha_browser_sessions"
    assert second == "beta_browser_sessions"
    assert first != second


@pytest.mark.parametrize("source", FILES)
def test_explicit_browser_bridge_override_reaches_both_compose_and_daemon(
    compose: str,
    source: str,
    tmp_path: Path,
) -> None:
    assert (
        _network(compose, source, "alpha", "dedicated-browser-bridge", tmp_path)
        == "dedicated-browser-bridge"
    )
