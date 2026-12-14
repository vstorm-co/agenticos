"""One organization-owned Google login, available only to Google Meet workers."""

from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import JsonValue, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.browser_sign_ins import SignIn, cookies_for
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError
from app.core.permissions import AuthContext, Perm
from app.core.vault import VaultScope, is_key_version_available, seal, unseal
from app.db.session import get_db_context
from app.repositories import meeting_repo
from app.schemas.meeting import MeetingGoogleAccountRead
from app.services.access import member_context

if TYPE_CHECKING:
    from app.services import browser_sign_in_session

_SIGN_IN_URL = "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fmeet.google.com%2F"
ACCOUNT_UNAVAILABLE = (
    "The organization's Google Meet account is no longer available. Ask an administrator "
    "to reconnect it or explicitly send a guest."
)


def _administrator(ctx: AuthContext) -> UUID:
    from app.services.impersonation import refuse_binding_while_impersonating

    if ctx.user_id is None or ctx.api_key_id is not None or not ctx.has(Perm.ORG_SETTINGS):
        raise AuthorizationError(
            message="Only organization administrators may manage the Meet account"
        )
    refuse_binding_while_impersonating("Managing the organization's Google Meet account")
    return ctx.user_id


class MeetingAccountService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def status(self, ctx: AuthContext) -> MeetingGoogleAccountRead:
        from app.services import browser_sign_in_session

        _administrator(ctx)
        return MeetingGoogleAccountRead(
            account_id=await meeting_repo.google_account_id(
                self.db, organization_id=ctx.organization_id
            ),
            can_connect=browser_sign_in_session.available(),
        )

    async def connect(
        self, ctx: AuthContext, *, holder: str
    ) -> browser_sign_in_session.SignInSession:
        """Open an empty private browser. Only its holder can confirm the organization login."""
        from app.services import browser_sign_in_session

        user_id = _administrator(ctx)
        organization_id = ctx.organization_id
        if (
            await meeting_repo.google_account_id(self.db, organization_id=organization_id)
            is not None
        ):
            raise ConflictError(
                message="Disconnect the current Google Meet account before connecting another"
            )

        async def save(sign_in: SignIn) -> bool:
            # The browser can stay open after the request ends. Recheck the holder's
            # membership and permission in a fresh transaction at confirmation.
            async with get_db_context() as db:
                actor = await member_context(db, organization_id=organization_id, user_id=user_id)
                if actor is None or not actor.has(Perm.ORG_SETTINGS):
                    return False
                return await save_account(db, organization_id=organization_id, sign_in=sign_in)

        return await browser_sign_in_session.begin(
            ctx, _SIGN_IN_URL, holder=holder, save_meeting_account=save
        )

    async def disconnect(self, ctx: AuthContext, account_id: UUID) -> None:
        _administrator(ctx)
        if not await meeting_repo.disconnect_google_account(
            self.db, organization_id=ctx.organization_id, account_id=account_id
        ):
            raise ConflictError(message="The Google Meet account has changed. Reload the page.")


async def save_account(db: AsyncSession, *, organization_id: UUID, sign_in: SignIn) -> bool:
    """Only keep a sign-in confirmed on the Meet landing page, after Google's redirect."""
    if sign_in.origin != "https://meet.google.com" or sign_in.site != "meet.google.com":
        return False
    cookies = cookies_for(sign_in.cookies, "meet.google.com")
    if not cookies:
        return False
    state = sign_in.model_copy(update={"cookies": cookies, "local_storage": {}})
    sealed = seal(state.model_dump_json(), scope=VaultScope.organization(organization_id))
    return await meeting_repo.add_google_account(
        db,
        organization_id=organization_id,
        sealed_state=sealed.ciphertext,
        secret_key_version=sealed.key_version,
    )


async def account_for_bot(
    db: AsyncSession, *, organization_id: UUID, account_id: UUID
) -> list[dict[str, JsonValue]]:
    """Read only the exact generation selected at admission, never another Google account."""
    account = await meeting_repo.google_account(
        db, organization_id=organization_id, account_id=account_id
    )
    if account is None or not is_key_version_available(account.secret_key_version):
        return []
    try:
        state = SignIn.model_validate_json(
            unseal(
                account.sealed_state,
                scope=VaultScope.organization(organization_id),
                key_version=account.secret_key_version,
            )
        )
    except BadRequestError, ValidationError:
        return []
    return state.cookies
