"""Opt-in Linux Docker proof: real PostgreSQL, HTTPS gateway, NFS and private skill bytes.

Run with PROJECTFS_LIVE=1 and a locally built PROJECTFS_SANDBOXD_IMAGE. No model
provider is substituted: this proof exercises the deterministic command boundary,
not a model's choice of tools. The ordinary integration suite skips Docker work.
"""

import asyncio
import hashlib
import os
import secrets
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from openpyxl import Workbook, load_workbook
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.audience import RunAudience
from app.agents.capabilities.sandbox._identity import WorkspaceIdentity
from app.agents.spec import AgentSpec, CapabilityBindingSpec, SkillBindingSpec
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.core.secret_kinds import ApiKeySecret
from app.db.models.agent import Agent
from app.db.models.conversation import Conversation
from app.db.models.project import Project
from app.db.models.project_filesystem import ProjectFilesystemLease
from app.db.models.resource_grant import ResourceGrant
from app.db.session import get_db_context
from app.schemas.conversation import MessageCreate
from app.schemas.project import ProjectCreate
from app.schemas.sandbox_connection import SandboxConnectionCreate
from app.services.attachments import AttachmentRouter, workspace_path
from app.services.conversation import ConversationService
from app.services.file_upload import FileUploadService
from app.services.organization_secret import OrganizationSecretService
from app.services.project import ProjectService
from app.services.run_project_workspace import RunProjectWorkspace
from app.services.sandbox_connection import SandboxConnectionService
from app.services.sandbox_workspace import SandboxWorkspaceService, close_sandboxd_client
from app.services.skill_package import SkillPackageService
from app.services.skill_workspace import materialise
from app.services.skills import SkillService
from tests.integration.test_agent_attention import _publish, _run
from tests.integration.test_authoring import _member, _owner

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.security,
    pytest.mark.skipif(
        os.environ.get("PROJECTFS_LIVE") != "1", reason="explicit Linux Docker acceptance only"
    ),
]

INPUT_NAME = "Żółć 📊.xlsx"


def workbook_bytes() -> bytes:
    workbook = Workbook()
    workbook.active["A1"] = 21
    workbook.active["B1"] = 2
    workbook.active["C1"] = "=A1*B1"
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


async def command(*args: str, cwd: Path | None = None) -> str:
    process = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=120)
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    if process.returncode != 0:
        raise RuntimeError(f"{args[0]} failed: {stderr.decode()}")
    return stdout.decode().strip()


async def wait_for(url: str, *, ca: Path | None = None) -> None:
    import ssl

    context = ssl.create_default_context(cafile=str(ca)) if ca else True
    async with httpx.AsyncClient(verify=context, trust_env=False, timeout=1) as client:
        for _ in range(200):
            try:
                if (await client.get(url)).status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
    raise AssertionError(f"Acceptance service failed to start: {url}")


@asynccontextmanager
async def live_host(tmp_path: Path) -> AsyncIterator[tuple[str, str]]:
    """Own every service process and Docker resource, including interrupted tests."""
    image = os.environ["PROJECTFS_SANDBOXD_IMAGE"]
    name = f"issue3512-{uuid4().hex[:12]}"
    gateway_port = int(os.environ.get("PROJECTFS_GATEWAY_PORT", "18441"))
    sandbox_port = int(os.environ.get("PROJECTFS_SANDBOX_PORT", "18081"))
    bridge = await command(
        "docker", "network", "inspect", "bridge", "--format", "{{(index .IPAM.Config 0).Gateway}}"
    )
    ca, key = tmp_path / "ca.pem", tmp_path / "ca-key.pem"
    certificate, server_key = tmp_path / "server.pem", tmp_path / "server-key.pem"
    await command(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(key),
        "-out",
        str(ca),
        "-subj",
        "/CN=Disposable project CA",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
        "-days",
        "1",
    )
    csr = tmp_path / "server.csr"
    await command(
        "openssl",
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(server_key),
        "-out",
        str(csr),
        "-subj",
        "/CN=project-gateway",
        "-addext",
        f"subjectAltName=IP:{bridge},DNS:localhost",
        "-addext",
        "extendedKeyUsage=serverAuth",
    )
    await command(
        "openssl",
        "x509",
        "-req",
        "-in",
        str(csr),
        "-CA",
        str(ca),
        "-CAkey",
        str(key),
        "-CAcreateserial",
        "-out",
        str(certificate),
        "-days",
        "1",
        "-copy_extensions",
        "copy",
    )
    server_key.chmod(0o600)
    key.chmod(0o600)
    module = tmp_path / "live_gateway.py"
    module.write_text(
        "from fastapi import FastAPI\nfrom app.api.exception_handlers import register_exception_handlers\nfrom app.api.routes.v1.project_filesystem import router\napp = FastAPI()\nregister_exception_handlers(app)\napp.include_router(router, prefix='/api/v1/project-filesystem')\n"
    )
    environment = dict(os.environ, PYTHONPATH=f"{tmp_path}:{Path.cwd()}")
    log = (tmp_path / "gateway.log").open("w")
    gateway = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "uvicorn",
        "live_gateway:app",
        "--host",
        "0.0.0.0",
        "--port",
        str(gateway_port),
        "--ssl-certfile",
        str(certificate),
        "--ssl-keyfile",
        str(server_key),
        env=environment,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    token = secrets.token_urlsafe(32)
    root = tmp_path / "workspaces"
    root.mkdir()
    # Only disposable storage/public CA paths are mounted; no host credentials.
    root.chmod(0o777)
    url = f"http://127.0.0.1:{sandbox_port}"
    started = False
    try:
        await wait_for(f"https://localhost:{gateway_port}/missing", ca=ca)
        await command(
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "--user",
            "0",
            "-p",
            f"127.0.0.1:{sandbox_port}:8080",
            "-v",
            "/var/run/docker.sock:/var/run/docker.sock",
            "-v",
            f"{root}:{root}",
            "-v",
            f"{ca}:/operator/ca.pem:ro",
            "-e",
            f"SANDBOXD_TOKEN={token}",
            "-e",
            f"SANDBOXD_WORKSPACE_ROOT={root}",
            "-e",
            "SANDBOXD_PERSIST_CONTAINERS=true",
            "-e",
            "SANDBOXD_PREWARM=false",
            "-e",
            "SANDBOXD_SANDBOX_UID=10001",
            "-e",
            f"SANDBOXD_FILESYSTEM_GATEWAY_URL=https://{bridge}:{gateway_port}/api/v1/project-filesystem",
            "-e",
            f"SANDBOXD_FILESYSTEM_EXPORT_IMAGE={image}",
            "-e",
            "SANDBOXD_FILESYSTEM_CA_BUNDLE=/operator/ca.pem",
            "-e",
            'SANDBOXD_RUNTIMES={"project-skill":{"image":"agenticos-issue3512-agent:local"}}',
            "-e",
            "SANDBOXD_DEFAULT_RUNTIME=project-skill",
            image,
        )
        started = True
        await wait_for(f"{url}/healthz")
        yield url, token
    finally:
        try:
            if started:
                try:
                    async with httpx.AsyncClient(timeout=30) as client:
                        response = await client.get(
                            f"{url}/sessions", headers={"X-Sandbox-Token": token}
                        )
                        response.raise_for_status()
                        for item in response.json()["sessions"]:
                            purged = await client.delete(
                                f"{url}/sessions/{item['session_id']}?purge=true",
                                headers={"X-Sandbox-Token": token},
                            )
                            purged.raise_for_status()
                finally:
                    await command("docker", "rm", "-f", name)
        finally:
            try:
                if gateway.returncode is None:
                    gateway.terminate()
                try:
                    await asyncio.wait_for(gateway.wait(), timeout=10)
                except TimeoutError:
                    gateway.kill()
                    await asyncio.wait_for(gateway.wait(), timeout=5)
            finally:
                log.close()
                await close_sandboxd_client()


async def test_imported_private_skill_uses_live_shared_project_files(
    db: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await _owner(db)
    colleague = await _member(db, owner, OrgRoleName.MEMBER)
    outsider = await _member(db, owner, OrgRoleName.MEMBER)
    packages = SkillPackageService(db)
    package = Path(__file__).resolve().parents[3] / "examples/project-workbook/quote-builder"
    files = [
        (f"quote-builder/{path.relative_to(package).as_posix()}", path.read_bytes())
        for path in sorted(package.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    ]
    preview = await packages.preview(owner, files, archive=False)
    imported = await packages.apply(
        owner, files, archive=False, expected_fingerprint=preview.fingerprint
    )
    skills = await SkillService(db).resolve_for_agent(
        owner,
        [imported.skill_id],
        bindings=[SkillBindingSpec(skill_id=imported.skill_id, version=1)],
    )
    with pytest.raises(NotFoundError):
        await SkillService(db).get(colleague, imported.skill_id)
    project_read = await ProjectService(db).create(
        owner, ProjectCreate(name="Shared workbook", user_ids=[colleague.user_id], backend="state")
    )
    project = await db.get(Project, project_read.id)
    assert project is not None
    original = workbook_bytes()
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "FILE_STORAGE_BACKEND", "local")
    attachment = await FileUploadService(db).upload(
        user_id=owner.user_id,
        file_data=original,
        filename=INPUT_NAME,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    input_path = workspace_path(attachment)
    assert attachment.filename == INPUT_NAME
    await db.commit()
    async with live_host(tmp_path) as (url, token):
        secret = await OrganizationSecretService(db).create(
            owner,
            name="Acceptance sandbox",
            value=ApiKeySecret(api_key=SecretStr(token)),
            endpoints=[url],
        )
        connection = await SandboxConnectionService(db).create(
            owner,
            SandboxConnectionCreate(
                name="Acceptance host",
                kind="docker",
                base_url=url,
                secret_id=secret.id,
                default_runtime="project-skill",
            ),
        )
        spec = AgentSpec(
            name="Workbook generator",
            skill_ids=[imported.skill_id],
            skill_bindings=[SkillBindingSpec(skill_id=imported.skill_id, version=1)],
            capabilities=[
                CapabilityBindingSpec(
                    id="sandbox",
                    config={
                        "backend": "service",
                        "session_scope": "conversation",
                        "connection_id": str(connection.id),
                        "runtime": "project-skill",
                    },
                )
            ],
        )
        agent = Agent(
            organization_id=owner.organization_id,
            owner_user_id=owner.user_id,
            name=spec.name,
            slug=f"live-{uuid4().hex}",
            draft_spec=spec.model_dump(mode="json"),
            visibility="org",
            status="published",
        )
        db.add(agent)
        await db.flush()
        await _publish(db, agent)
        await db.commit()
        scopes = frozenset({"projects:read", "projects:write"})
        results = []
        for actor, output in [
            (owner, "Wyniki/Oferta v1.xlsx"),
            (colleague, "Wyniki/Oferta v2.xlsx"),
        ]:
            conversation = Conversation(
                organization_id=owner.organization_id, user_id=actor.user_id, project_id=project.id
            )
            db.add(conversation)
            await db.flush()
            if actor is owner:
                prompt = "Generate a workbook and save Wyniki/Oferta v1.xlsx."
                conversations = ConversationService(db)
                message = await conversations.add_message(
                    conversation.id,
                    MessageCreate(role="user", content=prompt),
                    organization_id=owner.organization_id,
                    user_id=owner.user_id,
                )
                await conversations.link_files_to_message(
                    message.id, [str(attachment.id)], user_id=owner.user_id
                )
                staging_service = SandboxWorkspaceService(db)
                staging = await staging_service.open_project(owner, project)
                reference = await AttachmentRouter(
                    staging.workspace, can_parse=staging.parses_documents
                ).build_prompt(prompt, [attachment])
                assert (
                    isinstance(reference, str)
                    and INPUT_NAME in reference
                    and input_path in reference
                )
                await staging_service.close(staging)
                await db.commit()
            run = await _run(
                db,
                agent,
                status="running",
                user_id=actor.user_id,
                conversation_id=conversation.id,
                started_at=datetime.now(UTC),
            )
            identity = WorkspaceIdentity(
                organization_id=owner.organization_id,
                agent_id=agent.id,
                run_id=run.id,
                conversation_id=conversation.id,
                user_id=str(actor.user_id),
            )
            opened = await SandboxWorkspaceService(db).open(spec, ctx=actor, identity=identity)
            assert opened is not None and opened.filesystem_binding_id is not None
            await db.commit()
            await materialise(opened.workspace, skills)
            await opened.workspace.write_text("/workspace/private-scratch.txt", str(actor.user_id))
            if actor is owner:
                await opened.workspace.write_text("/workspace/owner-only-private.txt", "private A")
            else:
                private_read = await opened.workspace.run(
                    [
                        "python",
                        "-c",
                        "from pathlib import Path;Path('/workspace/owner-only-private.txt').read_bytes()",
                    ],
                    timeout=10,
                )
                assert private_read.exit_code != 0 and "FileNotFoundError" in private_read.stderr
            environment_check = await opened.workspace.run(
                [
                    "python",
                    "-c",
                    "import os;assert 'PROJECTFS_TOKEN' not in os.environ;assert 'PROJECTFS_CA_CERTS' not in os.environ",
                ],
                timeout=10,
            )
            assert environment_check.exit_code == 0
            port = RunProjectWorkspace(
                opened.workspace,
                actor,
                audience=RunAudience(user_id=actor.user_id),
                granted_scopes=scopes,
                run_id=run.id,
                conversation_id=conversation.id,
                conversation_project_id=project.id,
                agent_execution_available=True,
            )
            port.agent_workspace = opened
            await port.select(project.id)
            try:
                result = await port.run(
                    [
                        "python",
                        "/workspace/skills/quote-builder/scripts/build.py",
                        input_path if actor is owner else "Wyniki/Oferta v1.xlsx",
                        output,
                        "2" if actor is owner else "3",
                    ],
                    timeout=30,
                )
                assert result.exit_code == 0, result.stderr
                assert output in result.stdout
                async with get_db_context() as reader:
                    downloaded = await ProjectService(reader).file_bytes(
                        actor, project.id, path=output
                    )
                    workbook = load_workbook(BytesIO(downloaded), data_only=False)
                    assert workbook.active["B1"].value == 42 and workbook.active["B2"].value == (
                        "=B1*2" if actor is owner else "=B1*3"
                    )
                    results.append(hashlib.sha256(downloaded).hexdigest())
                    assert (
                        hashlib.sha256(
                            await ProjectService(reader).file_bytes(
                                actor, project.id, path=input_path
                            )
                        ).digest()
                        == hashlib.sha256(original).digest()
                    )
                    _, _, listing = await ProjectService(reader).files(actor, project.id)
                    assert not any(
                        "skills/" in str(entry["path"]) or "private" in str(entry["path"])
                        for entry in listing.entries
                    )
                await db.commit()
                if actor is colleague:
                    async with get_db_context() as reader:
                        previous = await ProjectService(reader).file_bytes(
                            actor, project.id, path="Wyniki/Oferta v1.xlsx"
                        )
                        assert hashlib.sha256(previous).hexdigest() == results[0]
                    # A live open mount loses access when its resource grant is revoked.
                    await db.execute(
                        delete(ResourceGrant).where(
                            ResourceGrant.organization_id == owner.organization_id,
                            ResourceGrant.resource_id == project.id,
                            ResourceGrant.subject_user_id == colleague.user_id,
                        )
                    )
                    await db.commit()
                    refused = await opened.workspace.run(
                        [
                            "python",
                            "-c",
                            "import os;from pathlib import Path;(Path(os.environ['P']) / os.environ['INPUT']).read_bytes()",
                        ],
                        env={"P": port._project_mount._lease.path, "INPUT": input_path},
                        timeout=10,
                    )
                    assert refused.exit_code != 0
                else:
                    again = await port.run(
                        [
                            "python",
                            "/workspace/skills/quote-builder/scripts/build.py",
                            input_path,
                            output,
                        ],
                        timeout=30,
                    )
                    assert again.exit_code != 0 and "FileExistsError" in again.stderr
                    assert (
                        port._project_mount is not None and port._project_mount._lease is not None
                    )
                    lease = await db.get(ProjectFilesystemLease, port._project_mount._lease.id)
                    assert lease is not None
                    lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
                    await db.commit()
                    expired = await opened.workspace.run(
                        [
                            "python",
                            "-c",
                            "import os;from pathlib import Path;(Path(os.environ['P']) / os.environ['INPUT']).read_bytes()",
                        ],
                        env={"P": port._project_mount._lease.path, "INPUT": input_path},
                        timeout=10,
                    )
                    assert expired.exit_code != 0

            finally:
                await port.close_agent(keep_spills=False)
        assert len(results) == 2
        with pytest.raises(NotFoundError):
            await ProjectService(db).files(outsider, project.id)
        with pytest.raises(NotFoundError):
            await ProjectService(db).file_bytes(outsider, project.id, path=input_path)

    denied = RunProjectWorkspace(
        None,
        outsider,
        audience=RunAudience(user_id=outsider.user_id),
        granted_scopes=scopes,
        agent_execution_available=False,
    )
    with pytest.raises(NotFoundError):
        await denied.select(project.id)
