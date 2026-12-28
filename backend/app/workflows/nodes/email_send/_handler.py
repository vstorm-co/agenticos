"""`email.send`: send an email through a vault SMTP account or the platform sender.

`notification.send` reaches members, through their preferences. This step is for
everybody else - the lead who filled in a form, the customer whose order
shipped: up to ten addresses, each sent its own copy, so no recipient sees
another's address. With no SMTP account, it uses the deployment's provider,
like every mail the platform sends, with the workflow's subject and text in a
plain template. A reply goes to `reply_to` when the step sets one.

Files of the run - a PDF an earlier step rendered, a form's upload - go with
every copy as attachments. They are read before anything is reserved or sent,
through the same check as every file step, so a file the run may not read, or
more than the step carries, fails it with nobody mailed.

`Completed` means the provider accepted every copy. A provider that only logs
mail - the development default - accepts it too, and `delivered` says so rather
than letting a run claim it reached anyone. A copy the provider refuses fails the
step with the addresses already sent named, since a retry sends to all of them
again: mail has no idempotency key, so the step is at least once.
"""

import asyncio
import logging
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core.config import settings
from app.core.permissions import AuthContext
from app.db.session import get_worker_db_context
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.providers.base import EmailAttachment
from app.services.email.service import EmailKey, get_email_service
from app.services.organization_secret import OrganizationSecretService
from app.services.workflow_execution import context
from app.workflows import files
from app.workflows.contracts.io import FileRef
from app.workflows.contracts.results import Completed, Failed, NodeResult, WorkflowError

logger = logging.getLogger(__name__)

MAX_RECIPIENTS = 10
MAX_ATTACHMENTS = 5
# All attachments together, below what common mail servers accept once the
# bytes are base64-encoded (about a third more).
MAX_ATTACHMENT_BYTES = 10_000_000
_ALLOWANCE_SECONDS = 3600
_ALLOWANCE_KEY_PREFIX = "workflow-email:v1"


class EmailSendConfig(BaseModel):
    """Which SMTP account sends it, and where replies go."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    smtp_secret_id: UUID | None = Field(
        default=None,
        title="SMTP account",
        description="Choose a vault SMTP account, or leave empty to use the platform sender.",
        json_schema_extra={"x-resource": "secret", "x-secret-kind": "smtp_account"},
    )

    reply_to: EmailStr | None = Field(
        default=None,
        title="Reply to",
        description="Where a reply goes. The sender's default reply address when empty.",
    )


class EmailSendInput(BaseModel):
    """Who it goes to, and what it says - typed in or bound from earlier steps."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    to: list[EmailStr] = Field(
        min_length=1,
        max_length=MAX_RECIPIENTS,
        description="Up to ten addresses. Each gets its own copy.",
    )
    subject: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    body: str = Field(min_length=1, max_length=50_000, description="Plain text.")
    attachments: tuple[FileRef, ...] = Field(
        default=(),
        max_length=MAX_ATTACHMENTS,
        description="Up to five files from this run, 10 MB in total. Each recipient gets the same attachments.",
    )


class EmailSendOutput(BaseModel):
    """Who the provider accepted the mail for, and whether it actually leaves."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sent_to: tuple[str, ...]
    delivered: bool = Field(description="False when the deployment's email provider only logs mail")


async def _reserve_deliveries(ctx: AuthContext, count: int) -> WorkflowError | None:
    """Reserve the whole batch before SMTP; unused/ambiguous attempts are not refunded.

    Atomic shared counters prevent concurrent runs exceeding each allowance.
    Reservations across buckets are conservative: a later refusal keeps earlier
    increments until their fixed window expires. Redis failure closes this door.
    """
    windows = (
        ("principal", str(ctx.subject_id), settings.WORKFLOW_EMAIL_MAX_PER_PRINCIPAL_PER_HOUR),
        ("organization", str(ctx.organization_id), settings.WORKFLOW_EMAIL_MAX_PER_ORG_PER_HOUR),
        ("deployment", "all", settings.WORKFLOW_EMAIL_MAX_PER_DEPLOYMENT_PER_HOUR),
    )
    client = RedisClient()
    try:
        try:
            async with asyncio.timeout(5):
                await client.connect()
                for _ in range(count):
                    for scope, principal, allowance in windows:
                        used = await client.count_in_window(
                            f"{_ALLOWANCE_KEY_PREFIX}:{scope}:{principal}", ttl=_ALLOWANCE_SECONDS
                        )
                        if used > allowance:
                            return WorkflowError(
                                code="EMAIL_DELIVERY_LIMIT",
                                message="The workflow email delivery allowance is exhausted",
                                details={"scope": scope, "retry_after_seconds": _ALLOWANCE_SECONDS},
                                bypassable=False,
                            )
        finally:
            await client.close()
    except RedisError, OSError, TimeoutError:
        logger.warning("workflow_email_allowance_unavailable")
        return WorkflowError(
            code="EMAIL_ALLOWANCE_UNAVAILABLE",
            message="The workflow email delivery allowance could not be reserved",
            bypassable=False,
        )
    return None


async def _attachments(refs: tuple[FileRef, ...]) -> list[EmailAttachment] | Failed:
    """Each file's bytes, under one budget for all of them, named as the run stored it."""
    remaining = MAX_ATTACHMENT_BYTES
    loaded: list[EmailAttachment] = []
    for number, ref in enumerate(refs, start=1):
        stored = await files.load(ref, max_bytes=remaining)
        if isinstance(stored, Failed):
            return stored
        remaining -= len(stored.data)
        loaded.append(
            EmailAttachment(
                filename=stored.filename or f"attachment-{number}",
                content=stored.data,
                mime_type=stored.content_type,
            )
        )
    return loaded


async def check_resources(
    db: AsyncSession, ctx: AuthContext, config: BaseModel
) -> list[tuple[str, str]]:
    """Check the chosen SMTP account before publication without opening it."""
    if not isinstance(config, EmailSendConfig) or config.smtp_secret_id is None:
        return []
    if (
        await OrganizationSecretService(db).usable_smtp_account(ctx, config.smtp_secret_id)
        is not None
    ):
        return []
    return [("smtp_secret_id", "Choose an SMTP account you can use from the vault")]


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    """Send one copy to each address, stopping at the first the provider refuses."""
    if not isinstance(node_input, EmailSendInput):
        return Failed(
            error=WorkflowError(
                code="EMAIL_NOT_CONFIGURED", message="This step needs addresses, a subject and text"
            )
        )
    addresses = tuple(dict.fromkeys(node_input.to))
    attachments = await _attachments(node_input.attachments)
    if isinstance(attachments, Failed):
        return attachments
    if isinstance(config, EmailSendConfig) and config.smtp_secret_id is not None:
        async with get_worker_db_context() as db:
            smtp_service = await OrganizationSecretService(db).smtp_email_service(
                context.current().auth, config.smtp_secret_id
            )
        if smtp_service is None:
            return Failed(
                error=WorkflowError(
                    code="SMTP_ACCOUNT_NOT_USABLE",
                    message="The SMTP account is gone, of the wrong kind, or no longer available",
                    bypassable=False,
                )
            )
        service = smtp_service
    else:
        service = get_email_service()
    if service.delivers:
        refusal = await _reserve_deliveries(context.current().auth, len(addresses))
        if refusal is not None:
            return Failed(error=refusal)
    reply_to = config.reply_to if isinstance(config, EmailSendConfig) else None
    async with get_worker_db_context() as db:
        app_name = await DeploymentSettingsService(db).effective_app_name()
    sent: list[str] = []
    for address in addresses:
        result = await service.send(
            key=EmailKey.WORKFLOW_MESSAGE,
            to=address,
            context={"subject": node_input.subject, "body": node_input.body, "app_name": app_name},
            reply_to=reply_to,
            attachments=attachments,
        )
        if not result.accepted:
            return Failed(
                error=WorkflowError(
                    code="EMAIL_NOT_SENT",
                    message="The email provider refused a message",
                    details={"refused": address, "sent_to": sent},
                )
            )
        sent.append(address)
    return Completed[EmailSendOutput](
        output=EmailSendOutput(sent_to=tuple(sent), delivered=service.delivers)
    )
