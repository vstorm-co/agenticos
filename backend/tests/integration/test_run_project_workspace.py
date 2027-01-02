"""Run-local project files persist and lose access on real membership changes."""

from hashlib import sha256
from uuid import uuid4

import pytest
from pydantic_ai_backends import StateBackend
from sqlalchemy import delete, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.audience import RunAudience
from app.agents.capabilities.sandbox._stale import StaleSharedFiles
from app.core.exceptions import NotFoundError
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import ResourceGrant
from app.db.models.user import User
from app.repositories import agent_workspace
from app.services.authz.types import Credential, Execution, Principal
from app.services.run_project_workspace import RunProjectWorkspace
from tests.integration.test_agent_publish_concurrency import _setup
from tests.workspaces import document_workspace

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_stored_digests_of_tracked_paths_match_the_bytes_a_run_reads(
    db: AsyncSession,
) -> None:
    owner, _ = await _setup(db)
    project = Project(
        organization_id=owner.organization_id,
        owner_user_id=owner.user_id,
        name="Stored probes",
        visibility="private",
        backend="state",
    )
    db.add(project)
    await db.flush()
    state = StateBackend()
    state.write_bytes("/text", "ż\na\n".encode())
    state.write_bytes("/binary", b"\xff\xfe")
    state.write_bytes("/empty", b"")
    state.write_bytes("/untracked", b"x" * 8)
    row = await agent_workspace.create(
        db,
        organization_id=owner.organization_id,
        agent_id=None,
        project_id=project.id,
        scope="project",
        scope_key=f"dp-{project.id.hex}",
        backend="state",
        files=dict(state.files),
    )
    paths = ["/missing", "/text", "/binary", "/empty"]
    digests = await agent_workspace.tracked_file_digests(
        db, organization_id=owner.organization_id, project_id=project.id, paths=paths
    )
    assert digests == {
        path: sha256(state.read_bytes(path)).hexdigest() for path in ("/text", "/binary", "/empty")
    }
    assert (
        await agent_workspace.tracked_file_digests(
            db, organization_id=uuid4(), project_id=project.id, paths=paths
        )
        == {}
    )
    # A document last written before digests were kept has to be read instead.
    row.file_digests = None
    await db.flush()
    assert (
        await agent_workspace.tracked_file_digests(
            db, organization_id=owner.organization_id, project_id=project.id, paths=paths
        )
        is None
    )


async def test_selected_files_persist_and_revoked_membership_blocks_the_next_operation(
    db: AsyncSession,
) -> None:
    user = User(id=uuid4(), email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(
        id=uuid4(), name="Workspace test", slug=str(uuid4()), created_by_user_id=user.id
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(id=uuid4(), organization_id=org.id, user_id=user.id, role="owner"))
    project = Project(
        id=uuid4(),
        organization_id=org.id,
        owner_user_id=user.id,
        name="Research",
        instructions="",
        backend="state",
        visibility="private",
    )
    db.add(project)
    await db.commit()
    ctx = Principal(
        user_id=user.id,
        organization_id=org.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    original = document_workspace()
    await original.write_text("private.txt", "keep in conversation")
    selector = RunProjectWorkspace(
        original,
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    await selector.select(project.id)
    await selector.write_file("report.md", "saved in project")
    assert not await original.exists("report.md")
    # A different run opens the persisted document, rather than a cached handle.
    next_run = RunProjectWorkspace(
        document_workspace(),
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    assert next_run.project_id is None
    await next_run.select(project.id)
    assert "saved in project" in await next_run.read_text_file("report.md")
    assert "private.txt" not in await next_run.files()
    await db.execute(delete(OrganizationMember).where(OrganizationMember.organization_id == org.id))
    await db.commit()
    with pytest.raises(PermissionError, match="membership"):
        await selector.write_file("report.md", "must not save")
    await selector.select(None)
    assert await selector.workspace.read_text("private.txt") == "keep in conversation"


async def test_selection_cannot_cross_tenants_or_private_project_grants(db: AsyncSession) -> None:
    person = User(id=uuid4(), email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    owner = User(id=uuid4(), email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add_all([person, owner])
    await db.flush()
    orgs = [
        Organization(id=uuid4(), name="Test", slug=str(uuid4()), created_by_user_id=owner.id)
        for _ in range(2)
    ]
    db.add_all(orgs)
    await db.flush()
    db.add(
        OrganizationMember(id=uuid4(), organization_id=orgs[0].id, user_id=person.id, role="member")
    )
    projects = [
        Project(
            id=uuid4(),
            organization_id=org.id,
            owner_user_id=owner.id,
            name="Private",
            instructions="",
            backend="state",
            visibility="private",
        )
        for org in orgs
    ]
    db.add_all(projects)
    await db.commit()
    selector = RunProjectWorkspace(
        document_workspace(),
        Principal(
            user_id=person.id,
            organization_id=orgs[0].id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        ),
        audience=RunAudience(user_id=person.id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    for project in projects:
        with pytest.raises(NotFoundError):
            await selector.select(project.id)
        assert selector.project_id is None

    grant = ResourceGrant(
        id=uuid4(),
        organization_id=orgs[0].id,
        resource_type="project",
        resource_id=projects[0].id,
        subject_user_id=person.id,
        level="use",
    )
    db.add(grant)
    await db.commit()
    await selector.select(projects[0].id)
    await selector.write_file("notes.md", "shared by grant")
    await db.execute(delete(ResourceGrant).where(ResourceGrant.id == grant.id))
    await db.commit()
    with pytest.raises(PermissionError, match="Project not found"):
        await selector.read_text_file("notes.md")


async def test_project_staged_uploads_are_visible_and_final_close_preserves_later_tool_edits(
    db: AsyncSession,
) -> None:
    from functools import partial

    from app.services.agent_runner import _initialize_project_staging
    from app.services.sandbox_workspace import SandboxWorkspaceService

    user = User(id=uuid4(), email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(
        id=uuid4(), name="Staging test", slug=str(uuid4()), created_by_user_id=user.id
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(id=uuid4(), organization_id=org.id, user_id=user.id, role="owner"))
    project = Project(
        id=uuid4(),
        organization_id=org.id,
        owner_user_id=user.id,
        name="Staged work",
        instructions="",
        backend="state",
        visibility="private",
    )
    db.add(project)
    await db.commit()
    ctx = Principal(
        user_id=user.id,
        organization_id=org.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    service = SandboxWorkspaceService(db)
    staged = await service.open_project(ctx, project)
    await staged.workspace.write_text("uploads/input.txt", "staged upload")
    await staged.workspace.write_text("existing.md", "before tools")
    await db.commit()
    selector = RunProjectWorkspace(
        document_workspace(),
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
        conversation_project_id=project.id,
    )
    selector.initialize(project, execution_target="agent")
    selector.initialize_project = partial(_initialize_project_staging, staged)
    with pytest.raises(FileNotFoundError):
        await selector.read_text_file("missing.txt")
    assert "staged upload" in await selector.read_text_file("uploads/input.txt")
    assert "before tools" in await selector.read_text_file("existing.md")
    await selector.write_file("existing.md", "edited by project tool")
    await selector.write_file("later.md", "added by project tool")
    failure = await service.close(staged)
    assert failure is None
    await db.commit()
    assert "edited by project tool" in await selector.read_text_file("existing.md")
    assert "added by project tool" in await selector.read_text_file("later.md")
    assert "staged upload" in await selector.read_text_file("uploads/input.txt")


async def _stale_after_another_run_edits(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, *, tracked: bytes, untracked: bytes
) -> tuple[StaleSharedFiles | None, list[str]]:
    """What a check reports after another run rewrote a tracked file, and the SQL it sent."""
    from app.services import run_project_workspace

    monkeypatch.setattr(run_project_workspace.settings, "PROJECT_STALE_FILE_NOTICES", True)
    owner, _ = await _setup(db)
    project = Project(
        organization_id=owner.organization_id,
        owner_user_id=owner.user_id,
        name="Large export",
        visibility="private",
        backend="state",
    )
    db.add(project)
    await db.commit()
    scopes = frozenset({"projects:read", "projects:write"})
    writer = RunProjectWorkspace(
        document_workspace(),
        owner,
        audience=RunAudience(user_id=owner.user_id),
        granted_scopes=scopes,
    )
    await writer.select(project.id)
    async with writer._open() as workspace:
        await workspace.write_bytes("notes.md", tracked)
        await workspace.write_bytes("exports/archive.bin", untracked)
    reader = RunProjectWorkspace(
        document_workspace(),
        owner,
        audience=RunAudience(user_id=owner.user_id),
        granted_scopes=scopes,
    )
    await reader.select(project.id)
    # Past the file tools' read limit, so recorded as the project tools record a read.
    async with reader._open() as workspace:
        data = await workspace.read_bytes("notes.md")
        version_path = await workspace.realpath("notes.md")
    reader._remember(project.id, reader.project_generation, version_path, data)
    async with writer._open() as workspace:
        await workspace.write_bytes("notes.md", tracked + b" edited")
    statements: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        stale = await reader.stale_shared_files()
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    return stale, statements


async def test_a_stale_check_beside_a_large_untracked_file_never_reads_the_files_column(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale, statements = await _stale_after_another_run_edits(
        db, monkeypatch, tracked=b"first", untracked=b"\x00" * (4 * 1024 * 1024)
    )

    assert stale is not None
    assert stale.changed == ("notes.md",)
    assert sum("file_digests" in statement for statement in statements) == 1
    assert not any("agent_workspaces.files" in statement for statement in statements)


async def test_a_stored_file_past_the_byte_budget_is_still_reported_changed(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale, _ = await _stale_after_another_run_edits(
        db, monkeypatch, tracked=b"x" * (2 * 1024 * 1024), untracked=b""
    )

    assert stale is not None
    assert stale.changed == ("notes.md",)
