"""Project links and explicitly selected workspace files in a resource bundle."""

from hashlib import sha256
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.blocking import run_blocking_settled
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.project_resource import ProjectResourceKind
from app.schemas.project import ProjectCreate
from app.schemas.project_resource import ProjectResourceRef
from app.schemas.resource_bundle import BundleAsset, BundleContentLayer, BundleResource
from app.services.portability.content import ProjectContent
from app.services.project import ProjectService, project_path
from app.services.project_resources import ProjectResourceService


async def create_project(
    db: AsyncSession, ctx: AuthContext, content: ProjectContent, *, new_default: bool
) -> UUID:
    # Stored files keep restore transactional and never start a sandbox.
    project = await ProjectService(db).create(
        ctx,
        ProjectCreate(
            name=content.name,
            description=content.description,
            instructions=content.instructions,
            backend="state",
            default_agent_id=None if new_default else content.default_agent_id,
        ),
    )
    if new_default:
        # Only a draft created by this import may wait for publication. ProjectService
        # hides its default until the reader can run it. Reused agents go through
        # the ordinary runnable check above.
        project.default_agent_id = content.default_agent_id
        await db.flush()
    links = [
        ProjectResourceRef(kind=kind, resource_id=identity)
        for kind, ids in (
            (ProjectResourceKind.AGENT, content.agents),
            (ProjectResourceKind.WORKFLOW, content.workflows),
            (ProjectResourceKind.TABLE, content.tables),
            (ProjectResourceKind.APP, content.apps),
        )
        for identity in dict.fromkeys(ids)
    ]
    resources = ProjectResourceService(db)
    if links:
        await resources.add(ctx, project.id, links)
    if content.main_workflow_id is not None:
        await resources.set_entrypoint(ctx, project.id, content.main_workflow_id)
    return project.id


def _check_path(name: str) -> None:
    if (
        project_path(name) != name
        or ":" in name
        or "\\" in name
        or len(name) > 512
        or any(part.startswith(".") for part in name.split("/"))
    ):
        raise BadRequestError(
            message="Select ordinary files inside the project, without hidden paths"
        )


async def export_files(
    db: AsyncSession,
    ctx: AuthContext,
    resource: BundleResource,
    paths: tuple[str, ...],
    directory: Path,
    *,
    budget: int,
) -> tuple[list[BundleAsset], dict[str, Path]]:
    if not paths or len(set(paths)) != len(paths) or resource.source_id is None:
        raise BadRequestError(message="Choose distinct project files to export")
    service = ProjectService(db)
    assets: list[BundleAsset] = []
    files: dict[str, Path] = {}
    for name in paths:
        _check_path(name)
        data = await service.file_bytes(ctx, resource.source_id, path=name)
        budget -= len(data)
        if budget < 0 or len(data) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
            raise BadRequestError(message="The selected project files exceed the transfer limits")
        digest = sha256(data).hexdigest()
        target = directory / digest
        await run_blocking_settled(target.write_bytes, data)
        files[digest] = target
        assets.append(
            BundleAsset(
                resource=resource.key,
                layer=BundleContentLayer.PROJECT_FILES,
                name=name,
                size_bytes=len(data),
                sha256=digest,
                media_type="application/octet-stream",
            )
        )
    return assets, files


def check_files(assets: tuple[BundleAsset, ...], budget: int) -> int:
    if len(assets) > 500:
        raise BadRequestError(message="Import at most 500 files per project")
    for asset in assets:
        _check_path(asset.name)
        budget -= asset.size_bytes
        if (
            asset.layer != BundleContentLayer.PROJECT_FILES
            or budget < 0
            or asset.size_bytes > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        ):
            raise BadRequestError(message="Invalid project file layer or transfer limit exceeded")
    return budget


async def restore_files(
    db: AsyncSession,
    ctx: AuthContext,
    identity: UUID,
    assets: tuple[BundleAsset, ...],
    files: dict[str, Path],
) -> None:
    service = ProjectService(db)
    for asset in assets:
        data = await run_blocking_settled(files[asset.sha256].read_bytes)
        await service.add_file(ctx, identity, path=asset.name, data=data)
