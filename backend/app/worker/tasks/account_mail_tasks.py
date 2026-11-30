"""Mail sent to an account's own address about the account itself."""

import logging

from app.core.config import settings
from app.db.session import get_db_context
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.service import get_email_service
from app.services.user import UserService
from app.worker.jobs import AddressProof

logger = logging.getLogger(__name__)


async def send_address_proof(job: AddressProof) -> None:
    """Mail a sign-in link that confirms the address, unless it no longer needs one."""
    async with get_db_context() as db:
        issued = await UserService(db).issue_address_proof(job.user_id)
        app_name = await DeploymentSettingsService(db).effective_app_name()
    if issued is None:
        return
    user, token = issued
    await get_email_service().send_email_verification(
        to=user.email,
        name=user.full_name or user.email,
        verify_url=f"{settings.FRONTEND_URL.rstrip('/')}/auth/magic-link?token={token}",
        app_name=app_name,
    )
