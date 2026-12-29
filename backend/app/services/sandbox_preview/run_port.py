"""The run's side of `open_preview`: register, wait, record (#3184).

Built by the runner only for a web chat run whose workspace is the
conversation's own sandboxd container, so everything here may assume a
conversation and a person. It opens its own sessions because a tool call runs
inside the model call, after the runner committed, and because waiting for a
dev server to answer must not hold a database connection.
"""

import json
import logging
from datetime import timedelta
from typing import Literal, Protocol
from urllib.parse import quote
from uuid import UUID

import anyio
from pydantic_ai.workspaces import Workspace
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.permissions import AuthContext
from app.db.session import get_db_context
from app.schemas.sandbox_preview import SandboxPreviewRead
from app.services.sandbox_preview import remote
from app.services.sandbox_preview.origin import PATH_SAFE
from app.services.sandbox_preview.service import (
    READY_WAIT_SECONDS,
    PreviewTarget,
    SandboxPreviewService,
    settle,
)

logger = logging.getLogger(__name__)

_MAX_PATH = 2048
_MAX_TITLE = 200
# How long a run that is cancelled or failing waits to close the registration
# it made; sandboxd ends it with the session in any case.
_FORGET_SECONDS = 10.0
_ONE_OPEN = "uq_sandbox_preview_open_workspace"


class ExecutionTarget(Protocol):
    """Where the run's commands execute: its own container, or a project's."""

    execution_target: Literal["agent", "project"]


def _constraint(error: IntegrityError) -> str | None:
    """The violated constraint's name, from asyncpg's error or the one it wraps."""
    return getattr(error.orig, "constraint_name", None) or getattr(
        getattr(error.orig, "__cause__", None), "constraint_name", None
    )


def clean_path(path: str) -> str | None:
    """A path on the preview's own host, or `None` for one that could leave it.

    The length is checked once encoded, as stored: one `ą` is six characters then.
    """
    path = path.strip() or "/"
    if not path.startswith("/"):
        path = f"/{path}"
    if (
        path.startswith("//")
        or "\\" in path
        or any(char.isspace() or ord(char) < 32 for char in path)
    ):
        return None
    encoded = quote(path, safe=PATH_SAFE)
    return None if len(encoded) > _MAX_PATH else encoded


async def _forget(target: PreviewTarget, remote_id: str) -> None:
    """Close a registration no row names, even from a cancelled run.

    Shielded so a cancellation cannot skip it, and bounded so it cannot hold the
    cancellation up; the caller raises the cancellation again afterwards.
    """
    with anyio.move_on_after(_FORGET_SECONDS, shield=True) as scope:
        try:
            await remote.close(target.connection, session_id=target.session_id, remote_id=remote_id)
        except AppException as error:
            logger.warning(
                "sandbox preview registration %s left open: %s", remote_id, error.message
            )
    if scope.cancelled_caught:
        logger.warning("sandbox preview registration %s left open: close timed out", remote_id)


def _port_refusal(capabilities: remote.RemoteCapabilities | None, port: int) -> str | None:
    """Why sandboxd would refuse this port, with the ports it takes; `None` to try it.

    Asked first so a refused port leaves the preview already open as it was. A
    service that does not describe itself is left to answer the registration.
    """
    if capabilities is None:
        return None
    if not capabilities.supported:
        return capabilities.reason or "The sandbox service cannot show previews of this sandbox."
    if port in capabilities.allowed_ports:
        return None
    ports = ", ".join(str(allowed) for allowed in sorted(capabilities.allowed_ports))
    if not ports:
        return "The sandbox service previews no ports. An operator sets which ports it serves."
    return (
        f"The sandbox service previews only ports {ports}. Start the server on one of "
        "them and call open_preview again; the preview already open stays as it is."
    )


def _message(preview: SandboxPreviewRead) -> str:
    if preview.state == "ready":
        return (
            "The app is ready. Tell the person to open it with Open on the preview "
            "card in the chat."
        )
    if preview.state == "starting":
        return (
            f"Nothing answered on port {preview.port} within {int(READY_WAIT_SECONDS)} "
            "seconds. Tell the person to open it with Open on the preview card once "
            "the server listens; read the server's log if it does not start."
        )
    return (
        f"{preview.reason or 'The server is not running.'} Read the server's log, start "
        "it again detached, and call open_preview again."
    )


class RunSandboxPreview:
    """Opens previews of this run's conversation workspace."""

    def __init__(
        self,
        ctx: AuthContext,
        *,
        conversation_id: UUID,
        agent_workspace_id: UUID,
        workspace: Workspace,
        created_by_id: UUID | None,
        execution: ExecutionTarget | None = None,
    ) -> None:
        self.ctx = ctx
        self.conversation_id = conversation_id
        self.agent_workspace_id = agent_workspace_id
        self.workspace = workspace
        self.created_by_id = created_by_id
        self.execution = execution
        # sandboxd keeps one registration per session and a new one replaces it,
        # so two calls the model makes in parallel would replace each other's
        # registration between their `prepare` and `record`; one at a time keeps
        # the row and sandboxd agreeing. A conversation takes one turn at a time, so one run's lock is
        # enough.
        self._one_at_a_time = anyio.Lock()

    async def open_preview(self, port: int, *, path: str, title: str | None) -> str:
        if not 1 <= port <= 65535:
            return "The port must be between 1 and 65535."
        cleaned = clean_path(path)
        if cleaned is None:
            return "The path must be a path on the app itself, such as / or /dashboard."
        name = (title or "").strip()[:_MAX_TITLE] or f"App on port {port}"
        if self.execution is not None and self.execution.execution_target == "project":
            return (
                "Commands run in the project's container now, and a preview shows only "
                "this conversation's own container. Choose agent execution, start the "
                "server there, then call open_preview."
            )
        async with self._one_at_a_time:
            return await self._open(port, cleaned, name)

    async def _open(self, port: int, cleaned: str, name: str) -> str:
        try:
            ref = self.workspace.ref
            async with get_db_context() as db:
                target = await SandboxPreviewService(db).prepare(
                    self.ctx,
                    conversation_id=self.conversation_id,
                    agent_workspace_id=self.agent_workspace_id,
                    live_session_id=None if ref is None else ref.id,
                )
            refusal = _port_refusal(
                await remote.capabilities(target.connection, session_id=target.session_id), port
            )
            if refusal is not None:
                return refusal
            registered = await remote.register(
                target.connection, session_id=target.session_id, port=port
            )
            recorded = False
            try:
                settled = await settle(target, registered)
                async with get_db_context() as db:
                    preview = await SandboxPreviewService(db).record(
                        self.ctx,
                        target,
                        settled,
                        conversation_id=self.conversation_id,
                        created_by_id=self.created_by_id,
                        port=port,
                        path=cleaned,
                        title=name,
                        ttl=timedelta(seconds=settings.SANDBOX_PREVIEW_TTL_SECONDS),
                    )
                recorded = True
            finally:
                # No row names this registration, so nothing else could close it;
                # a failure or a cancellation alike, which then goes on as it was.
                if not recorded:
                    await _forget(target, registered.id)
        except AppException as error:
            return error.message
        except IntegrityError as error:
            # Only the one-open-preview index means a race; any other is a defect.
            if _constraint(error) != _ONE_OPEN:
                raise
            return "Another preview opened in this conversation at the same moment. Call open_preview again."
        return json.dumps(
            {
                "sandbox_preview": preview.model_dump(
                    mode="json", include={"id", "title", "state", "reason", "port", "path"}
                ),
                "message": _message(preview),
            }
        )
