"""Exercise the real host state machine with a Docker/Git boundary double.

No test installs a service, modifies this checkout or runs a Docker update.
"""

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

from app.schemas.updates import AgentUpdateRead


@pytest.fixture(scope="module")
def host():
    path = Path(__file__).resolve().parents[2] / "deploy/updater/agent.py"
    spec = importlib.util.spec_from_file_location("agenticos_host_updater", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def instance(host, tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "backend").mkdir(parents=True)
    (app / "backend/.env").write_text(
        "SECRET_KEY=must-not-appear-in-status\nFILE_STORAGE_BACKEND=local\n"
    )
    (app / "backend/pyproject.toml").write_text('version = "1.32.0"\n')

    class Connection:
        def __init__(self, *args, **kwargs):
            self.tag = ""

        def request(self, method, path, headers):
            self.tag = path.rsplit("/", 1)[1]

        def getresponse(self):
            return self

        @property
        def status(self):
            return 200

        def read(self, limit):
            return json.dumps({"tag_name": self.tag, "draft": False, "prerelease": False}).encode()

        def close(self):
            pass

    class Commands(host.Commands):
        def __init__(self):
            self.calls = []
            self.head = "a" * 40
            self.fail = None
            self.workers = ["local-worker"]
            self.healthy = True
            self.installed, self.release = {}, {}
            self.client: str | None = "0.3.0"
            self.sandbox_digest: str | None = None

        def run(self, args, *, cwd, env=None, output=None, timeout=1200, user=None, group=None):
            self.calls.append(tuple(args))
            if self.fail and self.fail(args):
                raise host.Refused("command_failed")
            if output is not None:
                output.write(b"PGDMP-test-backup")
                return ""
            if args[0] == "git":
                if "status" in args:
                    return ""
                if "HEAD" in args:
                    return self.head
                if "rev-parse" in args:
                    return "b" * 40
                if "worktree" in args:
                    checkout = Path(args[-2])
                    (checkout / "backend").mkdir(parents=True)
                    (checkout / "docker-compose-prod.updater.yml").write_text("services: {}")
                    if self.client is not None:
                        (checkout / "backend/uv.lock").write_text(
                            f'[[package]]\nname = "pydantic-ai-backend"\nversion = "{self.client}"\n'
                        )
                if "checkout" in args:
                    self.head = args[-1]
                return ""
            if args[1:3] == ["image", "inspect"]:
                if args[-1].startswith(f"{SANDBOXD}:") and self.sandbox_digest is not None:
                    return self.sandbox_digest
                return args[-1].split(":")[0] + "@sha256:" + "f" * 64
            if args[1] == "cp":
                Path(args[-1]).mkdir()
                return ""
            if args[1] == "inspect":
                return (
                    "local-worker"
                    if "{{.Config.Hostname}}" in args
                    else "healthy"
                    if self.healthy
                    else "unhealthy"
                )
            if "{{.Server.Version}}" in args:
                return "28.0.0"
            if "version" in args and "--short" in args:
                return "2.39.0"
            if "config" in args:
                frontend = "agenticos-frontend" in args
                tag = (env or {}).get("AGENTICOS_VERSION", "1.32.0")
                services = (
                    {"frontend": {"image": f"ghcr.io/vstorm-co/agenticos-frontend:{tag}"}}
                    if frontend
                    else {
                        "app": {"image": f"ghcr.io/vstorm-co/agenticos-backend:{tag}"},
                        "worker": {"image": f"ghcr.io/vstorm-co/agenticos-backend:{tag}"},
                        "migrate": {"image": f"ghcr.io/vstorm-co/agenticos-backend:{tag}"},
                        "db": {"image": "postgres:16"},
                        "browser": {"image": "optional:1", "profiles": ["browser"]},
                    }
                )
                if not frontend:
                    services |= self.release if tag.startswith("sha-") else self.installed
                return json.dumps({"services": services})
            if "ps" in args:
                return "c" * 64
            if any("background_workers" in item for item in args):
                return json.dumps(self.workers)
            if any("pg_database_size" in item for item in args):
                return "4096"
            if "du" in args:
                return "1024 /app/media"
            if any("SELECT (SELECT count" in item for item in args):
                return "0"
            return ""

    monkeypatch.setattr(host, "HTTPSConnection", Connection)
    config = host.Config(
        app,
        tmp_path / "state",
        tmp_path / "runtime",
        "agenticos",
        proxy="nginx",
        api_gid=os.getgid(),
    )
    commands = Commands()
    updater = host.Updater(config, commands)
    monkeypatch.setattr(updater.stop, "wait", lambda seconds: False)
    return updater, commands


def test_prepare_pins_images_backs_up_and_does_not_deploy(host, instance):
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    state = AgentUpdateRead.model_validate(updater.status())
    assert state.operation is not None
    assert state.operation.phase == "ready"
    assert state.operation.commit == "b" * 40
    assert all("@sha256:" in image for image in state.operation.images.values())
    assert state.operation.backup_id is not None
    assert state.operation.backup_id.endswith("/prepared")
    assert "must-not-appear" not in json.dumps(updater.status())
    assert not any("up" in call or "checkout" in call for call in commands.calls)
    assert any("refs/agenticos-updater/main" in call for call in commands.calls)
    assert all("optional:1" not in call for call in commands.calls)
    reloaded = host.Updater(updater.config, commands)
    assert reloaded.operation.phase == "ready"


SANDBOXD = "ghcr.io/vstorm-co/sandboxd"
REFUSED = "infrastructure_change_requires_pipeline"


@pytest.mark.parametrize(
    "name,installed,release,reason",
    [
        ("sandboxd", f"{SANDBOXD}:0.2.40", f"{SANDBOXD}:0.3.0", None),
        ("db", "postgres:16", "postgres:17", REFUSED),
        ("db", "postgres:16", f"{SANDBOXD}:0.3.0", REFUSED),
        ("sandboxd", None, f"{SANDBOXD}:0.3.0", REFUSED),
        ("sandboxd", f"{SANDBOXD}:0.2.40", f"{SANDBOXD}:latest", REFUSED),
        ("sandboxd", f"{SANDBOXD}:0.2.40", "ghcr.io/elsewhere/sandboxd:0.3.0", REFUSED),
        ("sandboxd", f"{SANDBOXD}:0.2.40", "ghcr.io/vstorm-co/agenticos-backend:1.33.0", REFUSED),
        ("sandboxd", f"{SANDBOXD}:0.3.0", f"{SANDBOXD}:0.3.1", REFUSED),
        ("sandboxd", f"{SANDBOXD}:0.3.0", f"{SANDBOXD}:0.2.40", REFUSED),
    ],
    ids=[
        "the-pinned-client-version",
        "a-database-image",
        "a-database-switched-to-sandboxd",
        "a-new-sandboxd-service",
        "a-moving-tag",
        "another-repository",
        "application-image-instead-of-sandboxd",
        "a-version-the-client-does-not-pin",
        "an-older-version-than-the-client",
    ],
)
def test_prepare_carries_only_the_sandboxd_version_its_client_pins(
    instance, name: str, installed: str | None, release: str, reason: str | None
) -> None:
    updater, commands = instance
    commands.installed = {name: {"image": installed}} if installed else {}
    commands.release = {name: {"image": release}}
    updater.prepare("1.33.0")
    updater.tick()
    assert updater.operation.reason == reason
    assert updater.operation.phase == ("failed" if reason else "ready")
    if reason:
        assert not any("pull" in call or "run" in call for call in commands.calls)


@pytest.mark.parametrize(
    "client", [None, "0.4.0"], ids=["a-release-without-a-lock", "a-client-the-image-lags"]
)
def test_an_unchanged_sandboxd_still_has_to_match_the_releases_client(
    instance, client: str | None
) -> None:
    updater, commands = instance
    commands.client = client
    commands.installed = commands.release = {"sandboxd": {"image": f"{SANDBOXD}:0.3.0"}}
    updater.prepare("1.33.0")
    updater.tick()
    assert (updater.operation.phase, updater.operation.reason) == ("failed", REFUSED)


VOLUMES = [{"type": "bind", "source": "/srv/workspaces", "target": "/srv/workspaces"}]


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"volumes": [{"type": "bind", "source": "/srv/other", "target": "/srv/other"}]}, REFUSED),
        ({"ports": [{"target": 8080, "published": "8080"}]}, REFUSED),
        ({"user": "0"}, REFUSED),
        (
            {
                "environment": {"SANDBOXD_PERSIST_BROWSER_PROFILES": "true"},
                "depends_on": {"browser-egress": {"condition": "service_healthy"}},
                "networks": {"default": None, "browser_sessions": None},
            },
            None,
        ),
    ],
    ids=["moved-workspaces", "a-published-port", "another-user", "its-configuration"],
)
def test_a_sandboxd_bump_keeps_where_its_state_lives_and_who_owns_it(
    instance, change: dict[str, object], reason: str | None
) -> None:
    updater, commands = instance
    installed = {"image": f"{SANDBOXD}:0.2.40", "volumes": VOLUMES, "user": "10001"}
    commands.installed = {"sandboxd": installed}
    commands.release = {"sandboxd": installed | change | {"image": f"{SANDBOXD}:0.3.0"}}
    updater.prepare("1.33.0")
    updater.tick()
    assert updater.operation.reason == reason
    assert updater.operation.phase == ("failed" if reason else "ready")


def _live_project_files(updater, **values: str) -> None:
    env = updater.config.app_dir / "backend/.env"
    env.write_text(env.read_text() + "".join(f"{k}={v}\n" for k, v in values.items()))


@pytest.mark.parametrize(
    "exporter,reason",
    [(f"{SANDBOXD}:0.3.0", None), (f"{SANDBOXD}:0.2.40", REFUSED)],
    ids=["the-new-sandboxd", "the-old-sandboxd"],
)
def test_live_project_files_keep_their_network_and_an_exporter_on_the_new_sandboxd(
    instance, exporter: str, reason: str | None
) -> None:
    updater, commands = instance
    _live_project_files(
        updater,
        SANDBOXD_FILESYSTEM_GATEWAY_URL="https://agents.example.com/api/v1/project-filesystem",
        SANDBOXD_FILESYSTEM_EXPORT_IMAGE=exporter,
    )
    commands.installed = {"sandboxd": {"image": f"{SANDBOXD}:0.2.40"}}
    commands.release = {"sandboxd": {"image": f"{SANDBOXD}:0.3.0"}}
    updater.prepare("1.33.0")
    updater.tick()
    assert updater.operation.reason == reason
    overlay = str(updater.config.state_dir / "project-filesystem.json")
    backend = [call for call in commands.calls if "config" in call or "pull" in call]
    assert backend and all(overlay in call for call in backend if "agenticos-frontend" not in call)
    assert not any(overlay in call for call in backend if "agenticos-frontend" in call)


def test_scheduled_update_rejects_an_exporter_changed_since_prepare(instance) -> None:
    updater, commands = instance
    _live_project_files(
        updater,
        SANDBOXD_FILESYSTEM_GATEWAY_URL="https://agents.example.com/api/v1/project-filesystem",
        SANDBOXD_FILESYSTEM_EXPORT_IMAGE=f"{SANDBOXD}:0.3.0",
    )
    commands.installed = {"sandboxd": {"image": f"{SANDBOXD}:0.2.40"}}
    commands.release = {"sandboxd": {"image": f"{SANDBOXD}:0.3.0"}}
    updater.prepare("1.33.0")
    updater.tick()
    updater.apply(updater.operation.id, None)
    env = updater.config.app_dir / "backend/.env"
    env.write_text(env.read_text().replace("sandboxd:0.3.0", "sandboxd:0.2.40"))
    commands.calls.clear()
    updater.tick()
    assert (updater.operation.phase, updater.operation.reason) == ("failed", "checkout_changed")
    assert not any("stop" in call or "checkout" in call or "up" in call for call in commands.calls)


def test_live_project_files_configured_by_half_are_refused(instance) -> None:
    updater, _commands = instance
    _live_project_files(updater, SANDBOXD_FILESYSTEM_EXPORT_IMAGE=f"{SANDBOXD}:0.3.0")
    updater.prepare("1.33.0")
    updater.tick()
    assert (updater.operation.phase, updater.operation.reason) == (
        "failed",
        "unsupported_configuration",
    )


def test_the_updaters_project_filesystem_overlay_is_the_repositorys(host) -> None:
    yaml = pytest.importorskip("yaml")
    shipped = Path(__file__).resolve().parents[2] / "docker-compose.project-filesystem.yml"
    assert yaml.safe_load(shipped.read_text()) == host.PROJECT_FILESYSTEM


@pytest.mark.parametrize("live_files", [False, True])
def test_prepare_only_pins_sandboxd_and_apply_uses_that_digest(instance, live_files: bool) -> None:
    updater, commands = instance
    if live_files:
        _live_project_files(
            updater,
            SANDBOXD_FILESYSTEM_GATEWAY_URL="https://agents.example.com/api/v1/project-filesystem",
            SANDBOXD_FILESYSTEM_EXPORT_IMAGE=f"{SANDBOXD}:0.3.0",
        )
    commands.installed = {"sandboxd": {"image": f"{SANDBOXD}:0.2.40"}}
    commands.release = {"sandboxd": {"image": f"{SANDBOXD}:0.3.0"}}
    digest = f"{SANDBOXD}@sha256:" + "b" * 64
    commands.sandbox_digest = digest
    updater.prepare("1.33.0")
    updater.tick()
    assert updater.operation.phase == "ready"
    assert not any("up" in call or "run" in call for call in commands.calls)
    assert updater.operation.images["sandboxd"] == digest
    override = updater.config.state_dir / f"{updater.operation.id}-backend.json"
    expected: dict[str, object] = {"image": digest}
    if live_files:
        expected["environment"] = {"SANDBOXD_FILESYSTEM_EXPORT_IMAGE": digest}
    assert json.loads(override.read_text())["services"]["sandboxd"] == expected

    commands.sandbox_digest = f"{SANDBOXD}@sha256:" + "c" * 64
    commands.calls.clear()
    updater.apply(updater.operation.id, None)
    updater.tick()
    assert updater.operation.phase == "succeeded"
    [start] = [call for call in commands.calls if "up" in call and "agenticos-frontend" not in call]
    assert str(override) in start and start[start.index("--pull") + 1] == "never"
    assert json.loads(override.read_text())["services"]["sandboxd"] == expected


@pytest.mark.parametrize(
    "digest",
    ["", f"{SANDBOXD}@sha256:abc", "ghcr.io/vstorm-co/agenticos-backend@sha256:" + "a" * 64],
)
def test_prepare_refuses_a_missing_malformed_or_unrelated_sandbox_digest(
    instance, digest: str
) -> None:
    updater, commands = instance
    commands.installed = commands.release = {"sandboxd": {"image": f"{SANDBOXD}:0.3.0"}}
    commands.sandbox_digest = digest
    updater.prepare("1.33.0")
    updater.tick()
    assert (updater.operation.phase, updater.operation.reason) == ("failed", "invalid_image")
    assert not any("up" in call or "run" in call for call in commands.calls)


def test_scheduled_sandbox_update_from_an_older_helper_requires_new_preparation(instance) -> None:
    updater, commands = instance
    _live_project_files(updater, SANDBOXD_TOKEN="test-only", DOCKER_GID="123")
    commands.installed = commands.release = {"sandboxd": {"image": f"{SANDBOXD}:0.3.0"}}
    updater.prepare("1.33.0")
    updater.tick()
    updater.operation.images.pop("sandboxd")
    updater.apply(updater.operation.id, None)
    commands.calls.clear()
    updater.tick()
    assert (updater.operation.phase, updater.operation.reason) == ("failed", "checkout_changed")
    assert not any("stop" in call or "up" in call for call in commands.calls)


def test_update_drains_then_refreshes_backup_before_migration_and_health_checks(host, instance):
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    identifier = updater.operation.id
    updater.apply(identifier, None)
    updater.tick()
    assert updater.operation.phase == "succeeded"
    assert updater.operation.backup_id.endswith("/final")
    assert json.loads((updater.config.runtime_dir / "control.json").read_text()) == {
        "draining": False
    }
    stop = next(i for i, call in enumerate(commands.calls) if "stop" in call)
    final_backup = next(
        i
        for i, call in enumerate(commands.calls[stop:], stop)
        if any("pg_dump" in item for item in call)
    )
    migrate = next(
        i for i, call in enumerate(commands.calls) if "run" in call and "migrate" in call
    )
    deploy = next(i for i, call in enumerate(commands.calls) if "up" in call)
    assert stop < final_backup < migrate < deploy
    assert "AGENTICOS_VERSION=1.33.0" in (updater.config.app_dir / "backend/.env").read_text()
    assert (
        updater.config.app_dir.stat().st_uid
        == (updater.config.app_dir / "backend/.env").stat().st_uid
    )


def test_schedule_and_cancel_survive_a_restart_without_starting_deployment(host, instance):
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    updater.apply(updater.operation.id, host.time.time() + 3600)
    reloaded = host.Updater(updater.config, commands)
    reloaded.tick()
    assert reloaded.operation.phase == "scheduled"
    reloaded.cancel(reloaded.operation.id)
    assert reloaded.operation.phase == "cancelled"
    assert not any("up" in call for call in commands.calls)


@pytest.mark.parametrize("phase", ["migrate", "health"])
def test_failure_after_migration_stays_closed_and_prevents_another_update(host, instance, phase):
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    if phase == "migrate":
        commands.fail = lambda args: "migrate" in args and "run" in args
    else:
        commands.healthy = False
    updater.apply(updater.operation.id, None)
    updater.tick()
    assert updater.operation.phase == "failed"
    assert json.loads((updater.config.runtime_dir / "control.json").read_text())["draining"] is True
    with pytest.raises(host.Refused, match="manual_recovery_required"):
        updater.prepare("1.34.0")


def test_environment_drift_during_final_backup_restarts_the_previous_release(instance) -> None:
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    updater.apply(updater.operation.id, None)

    def edit_while_backing_up(args: list[str]) -> bool:
        if any("pg_dump" in item for item in args):
            _live_project_files(
                updater,
                SANDBOXD_FILESYSTEM_GATEWAY_URL="https://agents.example.com/api/v1/project-filesystem",
                SANDBOXD_FILESYSTEM_EXPORT_IMAGE=f"{SANDBOXD}:0.2.40",
            )
        return False

    commands.fail = edit_while_backing_up
    updater.tick()
    assert (updater.operation.phase, updater.operation.reason) == ("failed", "checkout_changed")
    assert commands.head == "a" * 40
    assert any("start" in call and "worker" in call for call in commands.calls)
    assert not json.loads((updater.config.runtime_dir / "control.json").read_text())["draining"]


def test_backup_failure_before_migration_restarts_the_existing_services(host, instance):
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    commands.fail = lambda args: any("pg_dump" in item for item in args)
    updater.apply(updater.operation.id, None)
    updater.tick()
    assert updater.operation.phase == "failed"
    assert commands.head == "a" * 40
    assert any("start" in call and "app" in call and "worker" in call for call in commands.calls)
    assert (
        json.loads((updater.config.runtime_dir / "control.json").read_text())["draining"] is False
    )


def test_remote_workers_require_a_pipeline_and_versions_cannot_be_commands(host, instance):
    updater, commands = instance
    for value in ["main", "1.33.0;touch /tmp/evil", "../1.33.0", "2.0.0", "1.33.0-beta"]:
        with pytest.raises(host.Refused):
            updater.prepare(value)
    assert commands.calls == []
    commands.workers.append("another-server")
    updater.prepare("1.33.0")
    updater.tick()
    assert updater.operation.phase == "failed"
    assert updater.operation.reason == "multi_host_requires_pipeline"


def test_restart_restores_maintenance_even_when_runtime_directory_was_lost(host, instance):
    updater, commands = instance
    updater.prepare("1.33.0")
    updater.tick()
    updater.drain(on=True)
    updater.update("applying")
    (updater.config.runtime_dir / "control.json").unlink()
    recovered = host.Updater(updater.config, commands)
    assert recovered.operation.phase == "failed"
    assert recovered.operation.reason == "interrupted"
    assert json.loads((updater.config.runtime_dir / "control.json").read_text())["draining"]
    with pytest.raises(host.Refused, match="manual_recovery_required"):
        recovered.prepare("1.34.0")
    (updater.config.runtime_dir / "control.json").unlink()
    host.Updater(updater.config, commands)
    assert json.loads((updater.config.runtime_dir / "control.json").read_text())["draining"]


@pytest.fixture
def socket_path():
    # macOS limits Unix socket paths to 104 bytes; pytest test names exceed it.
    with tempfile.TemporaryDirectory(prefix="aos-", dir="/tmp") as directory:
        yield Path(directory) / "agent.sock"


def test_unix_protocol_rejects_extra_fields_before_auditing_and_preserves_actor(
    host, instance, socket_path
):
    import threading

    import httpx

    updater, _ = instance
    socket = socket_path
    with host.UnixHTTPServer(str(socket), host.Handler) as server:
        server.updater = updater
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with httpx.Client(transport=httpx.HTTPTransport(uds=str(socket)), timeout=2) as client:
                payload = {"actor_id": "a" * 32, "version": "1.33.0", "secret": "never-audit"}
                assert client.post("http://updater/v1/prepare", json=payload).status_code == 409
                assert not (updater.config.state_dir / "audit.jsonl").exists()
                del payload["secret"]
                response = client.post("http://updater/v1/prepare", json=payload)
                assert response.status_code == 202
                assert response.json()["operation"]["phase"] == "preparing"
                assert client.get("http://updater/v1/status").json() == response.json()
                assert client.get("http://updater/elsewhere").status_code == 404
                assert (
                    client.post("http://updater/v1/apply", json={"actor_id": "bad"}).status_code
                    == 409
                )
                assert (
                    client.post("http://updater/v1/apply", content=b"x" * 5000).status_code == 409
                )
            audit = (updater.config.state_dir / "audit.jsonl").read_text()
            assert "never-audit" not in audit
            assert json.loads(audit)["parameters"] == {"version": "1.33.0"}
        finally:
            server.shutdown()
            thread.join()


def test_proxy_choice_is_explicit_and_preserves_traefik_overlays(host, instance):
    from dataclasses import replace

    updater, commands = instance
    env_file = updater.config.app_dir / "backend/.env"
    compose = host.Compose(replace(updater.config, proxy="traefik"), commands)
    with pytest.raises(host.Refused, match="proxy_mismatch"):
        compose.args()
    env_file.write_text(env_file.read_text() + "PROXY=traefik\n")
    assert any(arg.endswith("docker-compose-prod.traefik.yml") for arg in compose.args())
    assert any(
        arg.endswith("docker-compose-prod.frontend.traefik.yml")
        for arg in compose.args(frontend=True)
    )
    with pytest.raises(host.Refused, match="unsupported_configuration"):
        host.Compose(replace(updater.config, proxy=""), commands).args()


def test_sandbox_compose_receives_the_host_docker_socket_group(host, instance, monkeypatch):
    from types import SimpleNamespace

    updater, _ = instance
    (updater.config.app_dir / "backend/.env").write_text("SANDBOXD_TOKEN=local-test\n")
    monkeypatch.delenv("DOCKER_GID", raising=False)
    original = Path.stat

    def stat(path, *args, **kwargs):
        return (
            SimpleNamespace(st_gid=998)
            if str(path) == "/var/run/docker.sock"
            else original(path, *args, **kwargs)
        )

    monkeypatch.setattr(Path, "stat", stat)
    assert updater.compose.env()["DOCKER_GID"] == "998"
    monkeypatch.setenv("DOCKER_GID", "123")
    assert updater.compose.env()["DOCKER_GID"] == "123"
    monkeypatch.setenv("DOCKER_GID", "invalid")
    with pytest.raises(host.Refused, match="unsupported_configuration"):
        updater.compose.env()


def test_a_gateway_token_keeps_the_subscription_gateway_running(host, instance, monkeypatch):
    updater, _ = instance
    env_file = updater.config.app_dir / "backend/.env"
    monkeypatch.delenv("SUBSCRIPTION_GATEWAY_URL", raising=False)
    env_file.write_text("POSTGRES_PASSWORD=x\n")
    assert "subscriptions" not in updater.compose.args()
    assert "SUBSCRIPTION_GATEWAY_URL" not in updater.compose.env()

    env_file.write_text("SUBSCRIPTION_GATEWAY_TOKEN=" + "t" * 64 + "\n")
    args = updater.compose.args()
    assert args[args.index("subscriptions") - 1] == "--profile"
    assert "subscriptions" not in updater.compose.args(frontend=True)
    assert updater.compose.env()["SUBSCRIPTION_GATEWAY_URL"] == "http://subscription-gateway:8400"

    env_file.write_text(
        "SUBSCRIPTION_GATEWAY_TOKEN="
        + "t" * 64
        + "\nSUBSCRIPTION_GATEWAY_URL=http://elsewhere:8400\n"
    )
    assert updater.compose.env()["SUBSCRIPTION_GATEWAY_URL"] == "http://elsewhere:8400"


def test_stale_dependency_health_is_retried_once_but_other_failures_are_not(
    host, instance, monkeypatch
):
    updater, _ = instance
    attempts = []

    def run(*args, **kwargs):
        attempts.append(args)
        if len(attempts) == 1:
            raise host.Refused("stale_health")
        return ""

    monkeypatch.setattr(updater.compose, "run", run)
    updater.start_services(frontend=False, override=Path("pin.json"), release="1.33.0")
    assert len(attempts) == 2

    def fail(*args, **kwargs):
        attempts.append(args)
        raise host.Refused("command_failed")

    monkeypatch.setattr(updater.compose, "run", fail)
    with pytest.raises(host.Refused, match="command_failed"):
        updater.start_services(frontend=False, override=Path("pin.json"), release="1.33.0")
    assert len(attempts) == 3


def test_drain_counts_only_live_heartbeats_and_unexpired_leases(host, instance):
    updater, commands = instance
    assert updater.active_work() == 0
    query = commands.calls[-1][-1]
    assert "COALESCE(GREATEST(heartbeat_at, updated_at, started_at), created_at)" in query
    assert "make_interval(secs => 120.0)" in query
    assert "modality != 'voice'" in query
    assert "lease_until >= now()" in query
    assert "heartbeat_at >= now() - interval '45 seconds'" in query


def test_runtime_directory_is_preserved_across_service_restarts():
    source = (Path(__file__).resolve().parents[2] / "deploy/updater/install.py").read_text()
    assert "RuntimeDirectoryPreserve=yes" in source


@pytest.mark.parametrize(
    "message,expected",
    [(b"container db is unhealthy", "stale_health"), (b"permission denied", "command_failed")],
)
def test_commands_classifies_only_compose_health_failures(
    host, tmp_path, monkeypatch, message, expected
):
    import subprocess

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0], stderr=message)

    monkeypatch.setattr(host.subprocess, "run", fail)
    with pytest.raises(host.Refused, match=expected):
        host.Commands().run(["docker", "compose", "up", "-d"], cwd=tmp_path)
    with pytest.raises(host.Refused, match="command_failed"):
        host.Commands().run(["git", "status"], cwd=tmp_path)


@pytest.mark.parametrize("stopped", [False, True])
def test_stale_health_retry_is_bounded_and_interruptible(host, instance, monkeypatch, stopped):
    updater, _ = instance
    from unittest.mock import Mock

    run = Mock(side_effect=host.Refused("stale_health"))
    monkeypatch.setattr(updater.compose, "run", run)
    monkeypatch.setattr(updater.stop, "wait", lambda seconds: stopped)
    with pytest.raises(host.Refused, match="interrupted" if stopped else "stale_health"):
        updater.start_services(frontend=True, override=Path("pin.json"), release="1.33.0")
    assert run.call_count == (1 if stopped else 2)


def test_installer_refuses_a_proxy_the_env_file_does_not_select(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[2] / "deploy/updater/install.py"
    spec = importlib.util.spec_from_file_location("agenticos_updater_install", path)
    assert spec and spec.loader
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend/.env").write_text("PROXY=traefik\n")
    (tmp_path / "docker-compose-prod.updater.yml").write_text("services: {}\n")
    monkeypatch.setattr(installer.os, "geteuid", lambda: 0)
    monkeypatch.setattr(installer.shutil, "which", lambda name: "/usr/bin/" + name)
    with pytest.raises(SystemExit, match="pass --proxy traefik"):
        installer.install(
            app_dir=tmp_path, backend_project="agenticos", api_gid=1000, proxy="nginx"
        )


def test_every_production_restart_path_keeps_the_updater_overlay():
    root = Path(__file__).resolve().parents[2]
    deploy = (root / "scripts/deploy.sh").read_text()
    assert "BACKEND+=(-f docker-compose-prod.updater.yml)" in deploy
    assert "/run/agenticos-updater/agent.sock" in deploy
    makefile = (root / "Makefile").read_text()
    assert "$(UPDATER_FILES)" in makefile.split("PROD_FILES :=", 1)[1].splitlines()[0]
