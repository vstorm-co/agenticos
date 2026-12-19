"""Retiring a Dropbox grant AgenticOS stopped using, and telling the admins when it cannot."""

from app.db.session import get_worker_db_context
from app.services.organization_secret import OrganizationSecretService
from app.worker.jobs import DropboxGrantRetired, RetireDropboxGrant


async def retire_dropbox_grant(job: RetireDropboxGrant) -> DropboxGrantRetired:
    """Revoke the grant at Dropbox unless a credential holds it now."""
    async with get_worker_db_context() as db:
        return await OrganizationSecretService(db).retire_dropbox_grant(job)


async def settle_dropbox_grant(job: RetireDropboxGrant, why: str) -> None:
    """The retirement ended for good: tell the organization's admins to end it in Dropbox.

    `why` is the job row's own error, already on the panel. Runs at least once: a
    failed settlement is retried, so the admins can get the notice twice.
    """
    async with get_worker_db_context() as db:
        await OrganizationSecretService(db).report_unretired_dropbox_grant(job)
