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


@pytest.mark.security
@pytest.mark.parametrize("source", FILES)
@pytest.mark.parametrize("profile", ["sandbox", "browser"])
def test_each_browser_runtime_profile_selects_its_isolated_egress_proxy(
    compose: str, source: str, profile: str, tmp_path: Path
) -> None:
    document = yaml.safe_load((ROOT / source).read_text())
    # Preserve every service's real selection/dependency/network graph. Replace
    # runtime payloads so a dry run needs no deployment secrets, builds or mounts.
    services = {
        name: {
            "image": "unused:configuration-only",
            **{
                key: spec[key]
                for key in ("profiles", "depends_on", "networks", "healthcheck")
                if key in spec
            },
        }
        for name, spec in document["services"].items()
    }
    path = tmp_path / "compose.yml"
    path.write_text(yaml.safe_dump({"services": services, "networks": document["networks"]}))
    result = subprocess.run(
        [
            compose,
            "compose",
            "--dry-run",
            "--project-name",
            "browser-profile-regression",
            "-f",
            str(path),
            "--profile",
            profile,
            "up",
            "--no-build",
            "--pull",
            "never",
            "--no-start",
        ],
        env={"PATH": os.environ["PATH"], "COMPOSE_DISABLE_ENV_FILE": "1"},
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    plan = result.stdout + result.stderr
    assert "browser-profile-regression-browser-egress-1" in plan
    assert ("browser-profile-regression-sandboxd-1" in plan) is (profile == "sandbox")
    assert ("browser-profile-regression-browser-1" in plan) is (profile == "browser")
    proxy_networks = {"browser", "browser-sessions"}
    if source == "docker-compose-prod.yml":
        proxy_networks.add("browser-egress")
    assert set(services["browser-egress"]["networks"]) == proxy_networks
    assert document["networks"]["browser-sessions"]["internal"] is True
    expected = "service_healthy" if source == "docker-compose-prod.yml" else "service_started"
    assert services["sandboxd"]["depends_on"]["browser-egress"]["condition"] == expected
