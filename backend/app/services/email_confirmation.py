"""Whether an account with an unconfirmed address may use this deployment.

Off by default: an account registered with a password works from its first
sign-in, whether or not its address was ever shown. A deployment administrator
turns `email_confirmation_required` on, and then an account whose
`email_verified_at` is empty is refused everywhere it authenticates - a password
sign-in, a refresh, an access token, a socket and an API key it issued - until a
sign-in link to its address confirms it. Application administrators are never
refused, so the setting cannot shut the people who manage it out of the console.

The setting is read only for an unconfirmed account. A confirmed one, which is
nearly every request, costs nothing.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import EmailConfirmationRequiredError
from app.db.models.user import User
from app.repositories import deployment_settings_repo


async def confirmation_required(db: AsyncSession) -> bool:
    """Whether the deployment admits only confirmed addresses. No row is no."""
    row = await deployment_settings_repo.get(db)
    return bool(row and row.email_confirmation_required)


async def is_held_back(db: AsyncSession, user: User) -> bool:
    """Whether this account may not use the deployment until its address is confirmed."""
    if user.email_verified_at is not None or user.is_app_admin:
        return False
    return await confirmation_required(db)


async def require_confirmed_address(db: AsyncSession, user: User) -> None:
    """Refuse an account the deployment holds back until its address is confirmed.

    Raises:
        EmailConfirmationRequiredError: The deployment requires a confirmed
            address and this account has none.
    """
    if await is_held_back(db, user):
        raise EmailConfirmationRequiredError(details={"reason": "email_unconfirmed"})
