"""`outlook.message.mark`: give a message in the organization's Outlook mailbox a status.

Adds categories, sets the read state and moves it into a folder, through the same Outlook
grant `trigger.outlook` reads with - once that grant holds the portal's write scopes,
which a reconnect asks for. See `OutlookPortalAdapter.mark_message` and `README.md`.
"""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.permissions import Perm
from app.db.session import get_worker_db_context
from app.services.authz import PrincipalService
from app.services.mcp_connection import McpConnectionService
from app.services.portals import MailFolderNotFound, PortalUnreachable, PortalWriteNotGranted
from app.services.portals.outlook import OutlookPortalAdapter
from app.services.workflow_execution import context
from app.workflows import files
from app.workflows.contracts.results import Completed, Failed, NodeResult, WorkflowError

_PORTAL = "microsoft"

Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class OutlookMessageMarkInput(BaseModel):
    """Which message, and what to do to it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    message_id: str = Field(
        min_length=1,
        max_length=1024,
        title="Message",
        description="The message_id the Outlook trigger handed on",
    )
    mailbox: str = Field(
        default="",
        max_length=254,
        pattern=r"^([^@\s/]+@[^@\s/]+)?$",
        title="Shared mailbox",
        description="The mailbox the trigger read it from, its mailbox output; empty for the "
        "connected account's own",
    )
    categories: list[Category] = Field(
        default_factory=list,
        max_length=25,
        title="Categories to add",
        description="Added beside the ones it already has. Create them in Outlook first to "
        "give them a colour; one Outlook does not know shows without one",
    )
    mark_read: bool = Field(default=False, title="Mark as read")
    mark_unread: bool = Field(
        default=False,
        title="Mark as unread",
        description="Turn off Mark as read first. Leave both off to preserve the current state.",
    )
    move_to_folder: str = Field(
        default="",
        max_length=255,
        title="Move to folder",
        description="A well-known folder (archive, deleteditems) or a path of display names "
        "(Inbox/Done), as the trigger names one; empty leaves it where it is",
    )

    @model_validator(mode="after")
    def check_read_state(self) -> Self:
        if self.mark_read and self.mark_unread:
            raise ValueError("Choose either Mark as read or Mark as unread")
        return self


class OutlookMessageMarkOutput(BaseModel):
    """The message after the change, as later steps address it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    message_id: str = Field(description="The message's id after any move; later steps use this")
    mailbox: str = Field(description="The shared mailbox, as given; empty for the account's own")
    categories: list[str] = Field(description="The message's categories now")


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    """Mark the message with the organization's Outlook grant and hand on its id."""
    if not isinstance(node_input, OutlookMessageMarkInput):
        return files.failed("OUTLOOK_MARK_NOT_CONFIGURED", "This step needs a message to mark")
    run = context.current()
    # Writing spends the reach of the account that consented, so it takes the
    # permission that connected it - checked for the run's principal on every run.
    if not PrincipalService.holds(run.auth, Perm.MCP_MANAGE):
        return files.failed(
            "OUTLOOK_MARK_NOT_ALLOWED",
            "Changing mail in the organization's Outlook mailbox needs mcp:manage, the "
            "permission to manage connections",
        )
    try:
        async with get_worker_db_context() as db:
            token = await McpConnectionService(db).portal_write_token(
                organization_id=run.organization_id, portal_key=_PORTAL
            )
    except PortalWriteNotGranted:
        return files.failed(
            "OUTLOOK_WRITE_NOT_GRANTED",
            "The Outlook connection only allows reading mail. Reconnect it and accept the "
            "permission to change mail; its triggers keep working meanwhile",
        )
    if token is None:
        return files.failed(
            "OUTLOOK_NOT_CONNECTED",
            "The organization's Outlook mailbox is not connected, is switched off, or needs "
            "a new consent",
        )
    try:
        message_id, categories = await OutlookPortalAdapter().mark_message(
            access_token=token,
            mailbox=node_input.mailbox or None,
            message_id=node_input.message_id,
            categories=node_input.categories,
            read_state=node_input.mark_read
            if node_input.mark_read or node_input.mark_unread
            else None,
            folder=node_input.move_to_folder or None,
        )
    except MailFolderNotFound:
        return files.failed(
            "OUTLOOK_FOLDER_NOT_FOUND",
            "The mailbox has no folder by that name, or the account may not open it",
        )
    except PortalUnreachable as exc:
        return _refused(exc)
    return Completed[OutlookMessageMarkOutput](
        output=OutlookMessageMarkOutput(
            message_id=message_id, mailbox=node_input.mailbox, categories=categories
        )
    )


def _refused(exc: PortalUnreachable) -> Failed:
    """What Graph's status means for the step: only its status and codes, never its text.

    A move refused after the categories or read state changed names those in
    `applied`, so the run says what the message already carries (#3959 review).
    """
    status = (exc.details or {}).get("status")
    codes = (exc.details or {}).get("codes", [])
    applied = (exc.details or {}).get("applied")
    shown: dict[str, object] = {"status": status}
    if applied:
        shown["applied"] = applied
    if status == 404:
        return _failed(
            "OUTLOOK_MESSAGE_NOT_FOUND",
            "The message is no longer in this mailbox: it was deleted, or moved out of reach",
            shown,
        )
    if status == 403:
        return _failed(
            "OUTLOOK_ACCESS_DENIED",
            "Outlook refused the change: the connected account may not change mail in this mailbox",
            {**shown, "codes": codes},
        )
    if status is None or status == 429 or status >= 500:
        return _failed(
            "OUTLOOK_UNREACHABLE",
            "Outlook could not be reached or is busy; the step will be retried",
            shown,
            retryable=True,
        )
    return _failed("OUTLOOK_CALL_FAILED", "Outlook refused the change", {**shown, "codes": codes})


def _failed(
    code: str, message: str, details: dict[str, object], *, retryable: bool = False
) -> Failed:
    return Failed(
        error=WorkflowError(code=code, message=message, details=details, retryable=retryable)
    )
