"""Opening, listing, entering and closing sandbox previews (#3184).

Access to a preview is access to its conversation: whoever may take a turn in
the chat may look at the app the agent runs there, and nobody else. A preview
is never shared on its own, so there is no grant to check besides that one.

The preview host takes no console cookie. `entry` mints a one-minute token for
one preview, its own host exchanges it for a cookie of that host alone, and
`authorize` rechecks the member, their sign-in, the conversation, the preview
and the workspace on every request the proxy relays.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppException,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext
from app.core.security import SandboxPreviewClaim, create_sandbox_preview_token
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.sandbox_preview import SandboxPreview, SandboxPreviewState
from app.repositories import agent_workspace as agent_workspace_repo
from app.repositories import sandbox_preview as preview_repo
from app.schemas.sandbox_preview import (
    SandboxPreviewEntry,
    SandboxPreviewList,
    SandboxPreviewRead,
)
from app.services.conversation import ConversationService
from app.services.conversation_environment_policy import current_actor
from app.services.impersonation import current_impersonation
from app.services.mfa import deployment_requires_mfa, require_organization_session
from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
from app.services.sandbox_preview import remote
from app.services.sandbox_preview.origin import ENTRY_PATH, preview_origin
from app.services.sandbox_preview.remote import (
    PreviewsUnsupportedError,
    PreviewUpstream,
    RemotePreview,
)
from app.services.session import SessionService

logger = logging.getLogger(__name__)

ENTRY_LIFETIME = timedelta(minutes=1)
READY_WAIT_SECONDS = 20.0
# The newest previews a conversation lists; each open one is asked of sandboxd,
# and a long chat opens many over its life.
LIST_LIMIT = 50
_POLL_SECONDS = 0.5
_EXPIRED = "This preview's time ran out. Ask the agent to open it again."
_CONTAINER_GONE = (
    "The sandbox container this preview ran in has stopped. Ask the agent to start "
    "the app again and open a new preview."
)
_ENDED: frozenset[SandboxPreviewState] = frozenset({"closed", "expired"})


def effective_state(row: SandboxPreview, now: datetime) -> tuple[SandboxPreviewState, str | None]:
    """The state to show: closed and expired win over the last one sandboxd reported."""
    if row.closed_at is not None:
        return "closed", row.reason
    if row.expires_at <= now:
        return "expired", _EXPIRED
    return row.state, row.reason


def to_read(row: SandboxPreview, now: datetime) -> SandboxPreviewRead:
    state, reason = effective_state(row, now)
    return SandboxPreviewRead(
        id=row.id,
        conversation_id=row.conversation_id,
        title=row.title,
        port=row.port,
        path=row.path,
        state=state,
        reason=reason,
        expires_at=row.expires_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@dataclass(frozen=True)
class PreviewTarget:
    """The container a preview is about to be registered on, resolved and checked."""

    connection: ResolvedConnection
    agent_workspace_id: UUID
    session_id: str


@dataclass(frozen=True)
class AuthorizedPreview:
    """What one relayed request may reach, and until when."""

    upstream: PreviewUpstream
    path: str
    port: int
    expires_at: datetime


@dataclass(frozen=True)
class _Container:
    """Where a usable workspace's container is: its connection and sandboxd session."""

    connection_id: UUID
    session_id: str
    recorded_session_id: str | None
    scope_key: str


def _usable_workspace(
    workspace: AgentWorkspace | None, conversation_id: UUID, *, live_session_id: str | None = None
) -> _Container:
    """The conversation's own sandboxd container, or a refusal the agent can act on.

    `live_session_id` is the session the run holds open, which wins over the
    row's: the row only learns a new session when the run that opened it ends.
    """
    if (
        workspace is None
        or workspace.scope != "conversation"
        or workspace.backend != "service"
        or workspace.project_id is not None
        or workspace.conversation_id != conversation_id
        or workspace.connection_id is None
    ):
        raise BadRequestError(
            message=(
                "Live previews show a server running in this conversation's own sandbox "
                "container, and this run has none."
            ),
            details={"conversation_id": str(conversation_id)},
        )
    session_id = live_session_id or workspace.session_id
    if session_id is None:
        raise BadRequestError(
            message="The sandbox container has not started yet. Start the server with execute first.",
            details={"conversation_id": str(conversation_id)},
        )
    return _Container(
        connection_id=workspace.connection_id,
        session_id=session_id,
        recorded_session_id=workspace.session_id,
        scope_key=workspace.scope_key,
    )


async def settle(target: PreviewTarget, registered: RemotePreview) -> RemotePreview:
    """Wait a bounded time for a starting server to answer, without holding a session."""
    deadline = monotonic() + READY_WAIT_SECONDS
    current = registered
    while current.state == "starting" and monotonic() < deadline:
        await anyio.sleep(_POLL_SECONDS)
        inspected = await remote.inspect(
            target.connection, session_id=target.session_id, remote_id=registered.id
        )
        if inspected is None:
            return RemotePreview(
                id=registered.id, state="stopped", reason="The sandbox ended the preview."
            )
        current = inspected
    return current


class SandboxPreviewService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def prepare(
        self,
        ctx: AuthContext,
        *,
        conversation_id: UUID,
        agent_workspace_id: UUID,
        live_session_id: str | None,
    ) -> PreviewTarget:
        """Check the run's workspace can preview, and say where to register it.

        The preview the workspace has open stays open until `record`: sandboxd
        replaces a session's registration only when the new one succeeds, so a
        refused port leaves the working preview as it was.

        The run's live session is written to the workspace row when the row does
        not have it yet: the proxy finds the container through the row, and a
        run records the session it started only when it ends.

        Raises:
            BadRequestError: The workspace is not this conversation's own container,
                or its container has not started.
            ConflictError: The row changed to another session while this ran.
            PreviewsUnsupportedError: The container is not on a sandboxd connection.
        """
        container = _usable_workspace(
            await agent_workspace_repo.get(
                self.db, agent_workspace_id, organization_id=ctx.organization_id
            ),
            conversation_id,
            live_session_id=live_session_id,
        )
        connection = await SandboxConnectionService(self.db).resolve(
            ctx, container.connection_id, ensure_default=False
        )
        if connection.kind != "docker":
            raise PreviewsUnsupportedError(
                message=(
                    "Live previews need a sandboxd connection. This conversation's sandbox "
                    f"runs on {connection.kind}, which cannot show one yet."
                ),
                details={"connection_id": str(connection.row.id)},
            )
        if container.session_id != container.recorded_session_id:
            published = await agent_workspace_repo.record_live_session(
                self.db,
                workspace_id=agent_workspace_id,
                organization_id=ctx.organization_id,
                scope_key=container.scope_key,
                connection_id=container.connection_id,
                initial_session_id=container.recorded_session_id,
                session_id=container.session_id,
            )
            if not published:
                raise ConflictError(
                    message="The sandbox container changed while the preview opened. Call open_preview again.",
                    details={"conversation_id": str(conversation_id)},
                )
        return PreviewTarget(
            connection=connection,
            agent_workspace_id=agent_workspace_id,
            session_id=container.session_id,
        )

    async def record(
        self,
        ctx: AuthContext,
        target: PreviewTarget,
        registered: RemotePreview,
        *,
        conversation_id: UUID,
        created_by_id: UUID | None,
        port: int,
        path: str,
        title: str,
        ttl: timedelta,
    ) -> SandboxPreviewRead:
        """Record a registration sandboxd made, closing the row of the one it replaced."""
        now = datetime.now(UTC)
        for previous in await preview_repo.open_for_workspace(self.db, target.agent_workspace_id):
            await preview_repo.set_state(
                self.db,
                previous,
                state="closed",
                reason="The agent opened another preview.",
                closed_at=now,
            )
        row = await preview_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=conversation_id,
            agent_workspace_id=target.agent_workspace_id,
            created_by_id=created_by_id,
            remote_id=registered.id,
            port=port,
            path=path,
            title=title,
            state=registered.state,
            reason=registered.reason,
            expires_at=datetime.now(UTC) + ttl,
        )
        return to_read(row, datetime.now(UTC))

    async def list(self, ctx: AuthContext, conversation_id: UUID) -> SandboxPreviewList:
        """The conversation's newest `LIST_LIMIT` previews, newest first.

        A preview still running is asked of sandboxd, so a server that started
        after the tool stopped waiting shows as ready, and one that stopped shows
        its reason. This is what the console polls while a preview starts. When
        sandboxd cannot be asked, the last reported state stands.
        """
        await self._conversation(ctx, conversation_id)
        rows = await preview_repo.list_for_conversation(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=conversation_id,
            limit=LIST_LIMIT,
        )
        refreshed: list[SandboxPreview] = []
        for row in rows:
            if effective_state(row, datetime.now(UTC))[0] not in _ENDED:
                try:
                    row = await self._refresh(ctx, row)
                except AppException as error:
                    logger.info("sandbox preview %s state not refreshed: %s", row.id, error.message)
            refreshed.append(row)
        now = datetime.now(UTC)
        return SandboxPreviewList(
            items=[to_read(row, now) for row in refreshed], total=len(refreshed)
        )

    async def _refresh(self, ctx: AuthContext, row: SandboxPreview) -> SandboxPreview:
        """The row with what sandboxd says now about its registration.

        A workspace that no longer has the container is known, not an outage of
        sandboxd, so the preview is stopped rather than left as it last was.
        """
        workspace = await agent_workspace_repo.get(
            self.db, row.agent_workspace_id, organization_id=ctx.organization_id
        )
        try:
            container = _usable_workspace(workspace, row.conversation_id)
        except BadRequestError:
            if (row.state, row.reason) != ("stopped", _CONTAINER_GONE):
                row = await preview_repo.set_state(
                    self.db, row, state="stopped", reason=_CONTAINER_GONE
                )
            return row
        connection = await SandboxConnectionService(self.db).resolve(
            ctx, container.connection_id, ensure_default=False
        )
        inspected = await remote.inspect(
            connection, session_id=container.session_id, remote_id=row.remote_id
        )
        if inspected is None:
            inspected = RemotePreview(
                id=row.remote_id, state="stopped", reason="The sandbox ended the preview."
            )
        if (inspected.state, inspected.reason) != (row.state, row.reason):
            row = await preview_repo.set_state(
                self.db, row, state=inspected.state, reason=inspected.reason
            )
        return row

    async def entry(
        self,
        ctx: AuthContext,
        conversation_id: UUID,
        preview_id: UUID,
        *,
        session_id: UUID | None,
        mfa_verified: bool,
    ) -> SandboxPreviewEntry:
        """A one-minute address that signs this person in to one preview's host.

        The state is asked of sandboxd first, so a server that stopped is reported
        here, with its reason, rather than as a blank frame.

        Raises:
            NotFoundError: No such conversation or preview for this person.
            ConflictError: The preview is closed, expired, stopped or failed.
        """
        user_id = self._person(ctx)
        await self._conversation(ctx, conversation_id)
        row = await self._row(ctx, conversation_id, preview_id)
        state, reason = effective_state(row, datetime.now(UTC))
        if state not in _ENDED:
            row = await self._refresh(ctx, row)
            state, reason = effective_state(row, datetime.now(UTC))
        if state not in ("starting", "ready"):
            raise ConflictError(
                message=reason or "This preview is not running. Ask the agent to open it again.",
                details={"preview_id": str(preview_id), "state": state},
            )
        expires_at = datetime.now(UTC) + ENTRY_LIFETIME
        token = create_sandbox_preview_token(
            SandboxPreviewClaim(
                preview_id=row.id,
                user_id=user_id,
                organization_id=ctx.organization_id,
                session_id=session_id,
                mfa_verified=mfa_verified,
            ),
            kind="entry",
            expires_at=expires_at,
        )
        return SandboxPreviewEntry(
            url=f"{preview_origin(row.id)}{ENTRY_PATH}?token={token}", expires_at=expires_at
        )

    async def close(self, ctx: AuthContext, conversation_id: UUID, preview_id: UUID) -> None:
        """Close the preview here and in sandboxd. Closing a closed one changes nothing."""
        await self._conversation(ctx, conversation_id)
        row = await self._row(ctx, conversation_id, preview_id)
        if row.closed_at is not None:
            return
        workspace = await agent_workspace_repo.get(
            self.db, row.agent_workspace_id, organization_id=ctx.organization_id
        )
        if workspace is not None and workspace.connection_id and workspace.session_id:
            try:
                connection = await SandboxConnectionService(self.db).resolve_for_teardown(
                    ctx, workspace.connection_id
                )
            except AppException as error:
                # The row closes anyway; the proxy reads it before every request.
                logger.warning(
                    "sandbox preview %s close skipped sandboxd: %s", row.id, error.message
                )
            else:
                await self._close_remote(connection, workspace.session_id, row)
        await preview_repo.set_state(
            self.db,
            row,
            state="closed",
            reason="Closed from the chat.",
            closed_at=datetime.now(UTC),
        )

    async def authorize(self, claim: SandboxPreviewClaim) -> AuthorizedPreview:
        """Recheck everything a preview request rides on, from the claim in its cookie.

        Raises:
            AuthenticationError: The member, their sign-in or its second factor no
                longer holds.
            NotFoundError: The preview or its conversation is gone for this member.
            ConflictError: The preview is closed or expired.
            BadRequestError: Its workspace or connection no longer serves it.
        """
        ctx = await current_actor(self.db, claim.organization_id, claim.user_id)
        if not claim.mfa_verified and await deployment_requires_mfa(self.db):
            raise AuthenticationError(
                message="Two-step verification is required for access.",
                details={"preview_id": str(claim.preview_id)},
            )
        await require_organization_session(
            self.db, claim.organization_id, verified=claim.mfa_verified
        )
        if claim.session_id is not None:
            await SessionService(self.db).verify_access_session(
                payload={"sid": str(claim.session_id)}, subject=str(claim.user_id)
            )
        row = await preview_repo.get(
            self.db, claim.preview_id, organization_id=claim.organization_id
        )
        if row is None:
            raise NotFoundError(
                message="This preview is gone.", details={"preview_id": str(claim.preview_id)}
            )
        state, reason = effective_state(row, datetime.now(UTC))
        if state in _ENDED:
            raise ConflictError(
                message=reason or "This preview is closed.",
                details={"preview_id": str(claim.preview_id), "state": state},
            )
        await self._conversation(ctx, row.conversation_id)
        container = _usable_workspace(
            await agent_workspace_repo.get(
                self.db, row.agent_workspace_id, organization_id=claim.organization_id
            ),
            row.conversation_id,
        )
        connection = await SandboxConnectionService(self.db).resolve(
            ctx, container.connection_id, ensure_default=False
        )
        return AuthorizedPreview(
            upstream=PreviewUpstream.of(
                connection, session_id=container.session_id, remote_id=row.remote_id
            ),
            path=row.path,
            port=row.port,
            expires_at=row.expires_at,
        )

    @staticmethod
    def _person(ctx: AuthContext) -> UUID:
        if (
            ctx.user_id is None
            or ctx.api_key_id is not None
            or ctx.key_scopes is not None
            or ctx.subject_is_publisher_fallback
        ):
            raise AuthorizationError(
                message="A live preview is opened by a signed-in person.",
                details={"organization_id": str(ctx.organization_id)},
            )
        if current_impersonation() is not None:
            # The preview host checks an ordinary sign-in on every request, and an
            # administrator acting as someone is not one; listing or closing that
            # person's previews is not part of acting as them either.
            raise AuthorizationError(
                message="Live previews are used under your own sign-in, not while acting as another member.",
                details={"organization_id": str(ctx.organization_id)},
            )
        return ctx.user_id

    async def _conversation(self, ctx: AuthContext, conversation_id: UUID) -> None:
        """Refuse anyone who may not take a turn in the conversation, as missing."""
        user_id = self._person(ctx)
        await ConversationService(self.db).get_conversation(
            conversation_id,
            organization_id=ctx.organization_id,
            user_id=user_id,
            for_write=True,
            turn=True,
            include_favourite=False,
            ctx=ctx,
        )

    async def _row(
        self, ctx: AuthContext, conversation_id: UUID, preview_id: UUID
    ) -> SandboxPreview:
        row = await preview_repo.get(
            self.db,
            preview_id,
            organization_id=ctx.organization_id,
            conversation_id=conversation_id,
        )
        if row is None:
            raise NotFoundError(
                message="Preview not found", details={"preview_id": str(preview_id)}
            )
        return row

    @staticmethod
    async def _close_remote(
        connection: ResolvedConnection, session_id: str, row: SandboxPreview
    ) -> None:
        try:
            await remote.close(connection, session_id=session_id, remote_id=row.remote_id)
        except AppException as error:
            # sandboxd ends a registration with its session anyway; the row is
            # what the proxy reads, and it closes regardless.
            logger.warning("sandbox preview %s close failed in sandboxd: %s", row.id, error.message)
