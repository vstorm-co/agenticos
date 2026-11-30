"""Telling an account's own address about a lasting change made to the account."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import background_jobs
from app.worker import jobs


async def queue_security_notice(
    db: AsyncSession, *, user_id: UUID, event: jobs.SecurityEvent
) -> None:
    """Queue the mail in the caller's transaction, so it goes only if the change commits."""
    await background_jobs.enqueue(
        db, jobs.SEND_SECURITY_NOTICE, jobs.SecurityNotice(user_id=user_id, event=event)
    )
