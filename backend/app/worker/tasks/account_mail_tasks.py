"""Mail sent to an account's own address about the account itself."""

import logging

from app.core.config import settings
from app.core.exceptions import ExternalServiceError
from app.db.session import get_db_context
from app.repositories import user_repo
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.providers.base import SendResult
from app.services.email.service import get_email_service
from app.services.user import UserService
from app.worker.jobs import AddressProof, SecurityEvent, SecurityNotice

logger = logging.getLogger(__name__)


async def send_address_proof(job: AddressProof) -> None:
    """Mail a sign-in link that confirms the address, unless it no longer needs one."""
    async with get_db_context() as db:
        issued = await UserService(db).issue_address_proof(job.user_id)
        app_name = await DeploymentSettingsService(db).effective_app_name()
    if issued is None:
        return
    user, token = issued
    sent = await get_email_service().send_email_verification(
        to=user.email,
        name=user.full_name or user.email,
        verify_url=f"{settings.FRONTEND_URL.rstrip('/')}/auth/magic-link?token={token}",
        app_name=app_name,
    )
    _raise_unless_accepted(sent)


_NOTICES: dict[SecurityEvent, tuple[str, str]] = {
    "password_changed": (
        "Your password was changed",
        "The password of your account was changed.",
    ),
    "password_reset": (
        "Your password was reset",
        "The password of your account was reset with a link sent to this address.",
    ),
    "api_key_issued": (
        "A new API key acts as you",
        "An API key was issued from your account. It acts as you until it is revoked.",
    ),
    "application_approved": (
        "An application was connected",
        "An application was connected to your account. It acts as you until it is disconnected.",
    ),
    "device_paired": (
        "A device was paired",
        "A device was paired with your account and is now signed in as you.",
    ),
    "earlier_access_ended": (
        "Earlier access to your account was ended",
        "Your email address was confirmed for this account, so what was signed in or acting "
        "as it before - other sessions, API keys, connected applications, chat accounts - was "
        "ended, and a password set before the confirmation no longer works. Set one by "
        "resetting your password.",
    ),
    "credentials_revoked": (
        "Everything acting as you was revoked",
        "The API keys, connected applications, chat accounts and signing secrets that acted "
        "as you were revoked.",
    ),
}


async def send_security_notice(job: SecurityNotice) -> None:
    """Tell the account's address what lasting change was made to the account."""
    async with get_db_context() as db:
        user = await user_repo.get_by_id(db, job.user_id)
        app_name = await DeploymentSettingsService(db).effective_app_name()
    if user is None:
        return
    headline, what_happened = _NOTICES[job.event]
    sent = await get_email_service().send_security_notice(
        to=user.email,
        name=user.full_name or user.email,
        headline=headline,
        what_happened=what_happened,
        settings_url=f"{settings.FRONTEND_URL.rstrip('/')}/settings/account",
        app_name=app_name,
    )
    _raise_unless_accepted(sent)


def _raise_unless_accepted(sent: SendResult) -> None:
    """A provider refusal fails the job, so the worker tries the mail again."""
    if not sent.accepted:
        raise ExternalServiceError(message="The mail provider did not accept the message")
