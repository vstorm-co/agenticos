"""Authenticated authoring. Draft revisions and public versions have separate lifecycles."""

from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.db.models.artifact import Artifact, ArtifactMediaType, ArtifactVersion
from app.db.models.artifact_workspace import ArtifactRevision
from app.repositories import artifact_repo, member_repo
from app.repositories import artifact_workspace as repo
from app.schemas.artifact import ArtifactDetail
from app.schemas.artifact_workspace import (
    AppFileRead,
    ChangeRead,
    DraftCreate,
    DraftRead,
    DraftWrite,
    PresenceInput,
    PublishDraft,
    RevisionRef,
    TemplateCreate,
    WorkspaceRead,
)
from app.services import artifact_files
from app.services.artifact import ArtifactService, version_source_text
from app.services.authz import PrincipalService

MAX_DRAFT_APPS_PER_ORG = 10_000
MAX_DRAFT_BYTES_PER_ORG = 1024 * 1024 * 1024


def editor_id(ctx: Principal) -> UUID:
    if ctx.user_id is None or ctx.api_key_id is not None:
        raise AuthorizationError(message="Open this App with a member account", details={})
    return ctx.user_id


def validate_source(source: str) -> None:
    if "\x00" in source or len(source.encode()) > settings.ARTIFACT_MAX_BYTES:
        raise BadRequestError(message="Invalid App source or App size limit exceeded", details={})


def _conflict() -> ConflictError:
    return ConflictError(
        message="The App changed. Reload the latest draft or keep your changes in a private copy.",
        details={},
    )


def _span(before: str, after: str) -> tuple[int, int, str]:
    """One exact replacement, including insertion and deletion at the ends."""
    start = 0
    size = min(len(before), len(after))
    while start < size and before[start] == after[start]:
        start += 1
    end = 0
    while end < size - start and before[-end - 1] == after[-end - 1]:
        end += 1
    return start, len(before) - end, after[start : len(after) - end]


def merge_edits(base: str, current: str, proposed: str) -> str:
    """Rebase independent edits. Never guess an order for overlapping replacements."""
    if proposed == current or base == proposed:
        return current
    if base == current:
        return proposed
    a, b, first = _span(base, current)
    c, d, second = _span(base, proposed)
    if a == c or (a < d and c < b):
        raise _conflict()
    if a < c:
        return base[:a] + first + base[b:c] + second + base[d:]
    return base[:c] + second + base[d:a] + first + base[b:]


def _snapshot(item: ArtifactRevision, latest_id: UUID | None) -> DraftRead:
    return DraftRead(
        revision=item.revision,
        base_version_id=item.base_version_id,
        media_type=ArtifactMediaType(item.media_type).value,
        content=item.content,
        published=item.published,
        outdated=item.base_version_id != latest_id,
    )


class ArtifactWorkspace:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.apps = ArtifactService(db)

    async def editable(
        self, ctx: Principal, artifact_id: UUID, *, lock: bool = False
    ) -> Artifact:
        editor_id(ctx)
        if lock:
            # Always check grants and the archive flag after acquiring the publication lock.
            await self.apps.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
            if not await artifact_repo.lock(self.db, artifact_id):
                raise NotFoundError(message="App not found", details={})
        return await self.apps.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)

    async def add_file(
        self, ctx: Principal, artifact_id: UUID, name: str, data: bytes
    ) -> AppFileRead:
        await self.editable(ctx, artifact_id)
        mime, cover = await artifact_files.prepare(name, data)
        app = await self.editable(ctx, artifact_id, lock=True)
        return await artifact_files.store(self.db, app, name, data, mime, cover)

    async def file(
        self, ctx: Principal, artifact_id: UUID, file_id: UUID, *, cover: bool
    ) -> artifact_files.Download:
        app = await self.editable(ctx, artifact_id)
        return await artifact_files.read(self.db, app, file_id, cover=cover, public=False)

    async def _admit_revision(
        self, organization_id: UUID, artifact_id: UUID | None, content: str
    ) -> int | None:
        usage = await repo.locked_draft_usage(
            self.db, organization_id, artifact_id, len(content.encode())
        )
        if usage.apps > MAX_DRAFT_APPS_PER_ORG or usage.size > MAX_DRAFT_BYTES_PER_ORG:
            raise BadRequestError(
                message="Organization App draft storage limit exceeded",
                details={"reason": "organization_draft_quota"},
            )
        return usage.prune_through

    async def _append_existing(self, item: ArtifactRevision) -> None:
        cutoff = await self._admit_revision(item.organization_id, item.artifact_id, item.content)
        await repo.append(self.db, item, prune_through=cutoff)

    async def create(self, ctx: Principal, data: DraftCreate | TemplateCreate) -> ArtifactDetail:
        user = editor_id(ctx)
        if isinstance(data, TemplateCreate):
            source_id = data.template_id
            data = await self.template(ctx, source_id)
        else:
            source_id = data.copy_files_from
            if source_id is not None:
                # A reader must never be able to request unpublished file IDs.
                await self.editable(ctx, source_id)
        validate_source(data.content)
        cutoff = await self._admit_revision(ctx.organization_id, None, data.content)
        app = await artifact_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            owner_user_id=user,
            agent_id=None,
            environment_id=None,
            name=f"app-{uuid4().hex}",
            title=data.title,
        )
        # The replacement UUIDs have the same encoded length as the originals.
        content = data.content
        if source_id is not None:
            content = await artifact_files.copy_references(self.db, source_id, app, content)
        await repo.append(
            self.db,
            ArtifactRevision(
                organization_id=ctx.organization_id,
                artifact_id=app.id,
                revision=1,
                author_id=user,
                base_version_id=None,
                content=content,
                media_type=data.media_type,
            ),
            prune_through=cutoff,
        )
        return await self.apps.detail(ctx, app)

    async def template(self, ctx: Principal, artifact_id: UUID) -> DraftCreate:
        """Only published source visible to this reader. No draft, comments, bindings or action grants."""
        editor_id(ctx)
        app = await self.apps.get(ctx, artifact_id)
        detail = await self.apps.detail(ctx, app)
        if detail.current_version is None:
            raise NotFoundError(message="No published version", details={})
        version = await self.apps.kept(app, detail.current_version.id)
        return DraftCreate(
            title=app.title,
            content=await version_source_text(version),
            media_type=detail.current_version.media_type,
        )

    async def current(
        self, app: Artifact, latest: ArtifactVersion | None, known: RevisionRef | None = None
    ) -> DraftRead | None:
        latest_id = latest.id if latest else None
        if (
            known
            and known.base_version_id == latest_id
            and (latest_id or known.revision)
            and known.revision == await repo.head_number(self.db, app, latest_id)
        ):
            return None
        row = await repo.revision(self.db, app)
        # A restore or an agent publication starts a new base. Keep the prior editor's
        # work in history, and reject writes based on that revision in save_locked.
        if row and row.base_version_id == latest_id:
            return _snapshot(row, latest_id)
        if not latest:
            raise NotFoundError(message="No App content", details={})
        return DraftRead(
            revision=0,
            base_version_id=latest.id,
            content=await version_source_text(latest),
            media_type=ArtifactMediaType(latest.media_type).value,
            published=True,
        )

    async def poll(self, ctx: Principal, artifact_id: UUID, data: PresenceInput) -> WorkspaceRead:
        app = await self.editable(ctx, artifact_id)
        latest = await artifact_repo.latest_version(self.db, app.id)
        draft = await self.current(app, latest, data.known)
        editors = await repo.heartbeat(
            self.db,
            app,
            editor_id(ctx),
            data.position,
            show_members=PrincipalService.holds(ctx, Perm.MEMBERS_VIEW),
        )
        return WorkspaceRead(draft=draft, editors=editors)

    async def save(self, ctx: Principal, artifact_id: UUID, data: DraftWrite) -> DraftRead:
        app = await self.editable(ctx, artifact_id, lock=True)
        return await self.save_locked(ctx, app, data)

    async def save_locked(self, ctx: Principal, app: Artifact, data: DraftWrite) -> DraftRead:
        validate_source(data.content)
        latest = await artifact_repo.latest_version(self.db, app.id)
        current = await self.current(app, latest)
        if not current or current.outdated or current.base_version_id != data.base_version_id:
            raise _conflict()
        text = data.content
        if data.revision != current.revision:
            if current.published:
                raise _conflict()
            if data.revision:
                base = await repo.revision(self.db, app, data.revision)
                if base is None or base.base_version_id != data.base_version_id:
                    raise _conflict()
                original = base.content
            elif latest:
                original = await version_source_text(latest)
            else:
                raise _conflict()
            text = merge_edits(original, current.content, text)
            validate_source(text)
        if text == current.content:
            return current
        last = await repo.revision(self.db, app)
        item = ArtifactRevision(
            organization_id=ctx.organization_id,
            artifact_id=app.id,
            author_id=editor_id(ctx),
            revision=last.revision + 1 if last else 1,
            media_type=current.media_type,
            published=False,
            content=text,
            base_version_id=data.base_version_id,
        )
        await self._append_existing(item)
        return _snapshot(item, data.base_version_id)

    async def publish(
        self, ctx: Principal, artifact_id: UUID, data: PublishDraft
    ) -> ArtifactDetail:
        app = await self.editable(ctx, artifact_id, lock=True)
        item = await repo.revision(self.db, app)
        latest = await artifact_repo.latest_version(self.db, app.id)
        if (
            not item
            or (item.published and data.rendered is None)
            or item.revision != data.revision
            or item.base_version_id != data.base_version_id
            or (latest.id if latest else None) != item.base_version_id
        ):
            raise _conflict()
        source = data.rendered if data.rendered is not None else item.content
        validate_source(source)
        if item.published:
            if not latest or source == await version_source_text(latest):
                raise _conflict()
            item = ArtifactRevision(
                organization_id=ctx.organization_id,
                artifact_id=app.id,
                author_id=editor_id(ctx),
                revision=item.revision + 1,
                media_type=item.media_type,
                content=item.content,
                base_version_id=latest.id,
            )
            await self._append_existing(item)
        published = await self.apps.publish_draft(
            ctx, app, latest, ArtifactMediaType(item.media_type), source
        )
        item.base_version_id = published.id
        item.published = True
        await self.db.flush()
        return await self.apps.detail(ctx, app)

    async def author_names(self, ctx: Principal, authors: set[UUID]) -> dict[UUID, str]:
        # The member directory falls back to email for accounts without a display name.
        if not PrincipalService.holds(ctx, Perm.MEMBERS_VIEW):
            return {}
        return await member_repo.get_names_for_users(
            self.db, organization_id=ctx.organization_id, user_ids=list(authors)
        )

    async def history(self, ctx: Principal, artifact_id: UUID) -> list[ChangeRead]:
        app = await self.editable(ctx, artifact_id)
        rows = await repo.history(self.db, app)
        names = await self.author_names(ctx, {row.author_id for row in rows if row.author_id})
        return [
            ChangeRead(
                revision=r.revision,
                author=names.get(r.author_id, "") if r.author_id else "",
                created_at=r.created_at,
                published=r.published,
            )
            for r in rows
        ]

    async def revision(self, ctx: Principal, artifact_id: UUID, number: int) -> DraftRead:
        app = await self.editable(ctx, artifact_id)
        item = await repo.revision(self.db, app, number)
        if item is None:
            raise NotFoundError(message="Working copy no longer available", details={})
        return _snapshot(item, item.base_version_id)
