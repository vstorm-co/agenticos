"""Authorize a Dropbox app from the vault: the browser leg and what it stores.

The flow ends in one `dropbox_app` vault secret. A renewal replaces the token of an
existing credential at the callback. A new credential does not exist yet at the
callback: the grant is held, sealed, until the person names it and saves, or discards
it. The person approves the app at Dropbox; Dropbox redirects the browser to the
console's own callback route, which hands the code back here.

Three things bind a callback to the person who started it. The `state` is single
use (`GETDEL`), expires after fifteen minutes and names the user and organization.
A browser nonce, held in an HttpOnly cookie and kept here only as a digest, must be
presented again. And the code is useless without the PKCE verifier, which stays
here, sealed with the app secret under the organization's vault scope.

A new credential's grant is held in Redis for fifteen minutes. `_hold` also queues a
job, in the callback's own transaction, that revokes the grant five minutes after the
hold expires unless a vault row holds it by then, so a grant nobody saves does not
stay alive at Dropbox. Save and that job take the member's `DROPBOX_HOLD_PER_MEMBER`
lock.

Nothing is logged that could redeem or replay a step: no state, code, verifier or
token. A refusal says what the person can do about it, never Dropbox's own words.
"""

import base64
import hashlib
import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core import vault
from app.core.background import spawn_after_rollback
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.permissions import Perm
from app.core.secret_kinds import DropboxAppSecret, seal_secret, unseal_kind
from app.core.vault import VaultScope
from app.db.locks import LockScope, hold_subject
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import Visibility
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.dropbox_oauth import (
    AUTHORIZE_URL,
    SCOPES,
    DropboxOAuth,
    DropboxTokenRefused,
    DropboxUnavailable,
    PreviousAuthorization,
    revoke_authorization,
)
from app.services.impersonation import refuse_binding_while_impersonating
from app.services.organization_secret import OrganizationSecretService

logger = logging.getLogger(__name__)

PURPOSE = "dropbox"
"""The vault purpose of a Dropbox credential."""

PENDING_KEY = "dropbox:authorize:{state}"
# The ChatGPT sign-in's fifteen minutes: long enough for a second factor.
PENDING_TTL_SECONDS = 900

HELD_KEY = "dropbox:authorize:held:{organization_id}:{user_id}"
# One held grant per member per organization, kept as long as a pending state lives.
HELD_TTL_SECONDS = 900
HELD_REVOKE_GRACE = timedelta(minutes=5)
# A grant nobody saved is revoked by a job that runs this long after the hold's expiry:
# the margin that keeps clock drift between the API host, Redis and Postgres from
# revoking a grant a member is saving at that moment.

_EXPIRED = "This Dropbox authorization has expired or was already used. Start again."


@dataclass(frozen=True)
class DropboxRedirect:
    """The address to register on the Dropbox app, and whether Dropbox will take it."""

    uri: str
    accepted_by_dropbox: bool


@dataclass(frozen=True)
class AuthorizationResult:
    """What a finished authorization left: a renewed credential, or a grant on hold.

    `secret` is the renewed credential; `hold` is the reference to a new credential's
    grant, which only the browser that was sent it can present again.
    """

    secret: OrganizationSecret | None = None
    hold: str | None = None
    previous_authorization: PreviousAuthorization | None = None


@dataclass(frozen=True)
class HeldAuthorization:
    """What the person typed before leaving for Dropbox: nothing secret in it."""

    name: str
    description: str | None
    visibility: Literal["private", "team", "org"]
    app_key: str
    hold_id: str
    expires_at: datetime


class _Waiting(BaseModel):
    """What every pending authorization holds: who started it, and the sealed secrets.

    The app secret (when it is new) and the PKCE verifier are in `sealed`, never
    in the clear; the browser nonce is only a digest.
    """

    user_id: str
    organization_id: str
    nonce_sha256: str
    sealed: str
    key_version: int


class _NewCredential(_Waiting):
    mode: Literal["create"]
    name: str
    description: str | None
    visibility: Literal["private", "team", "org"]
    app_key: str


class _RenewedCredential(_Waiting):
    mode: Literal["reconnect"]
    secret_id: UUID


_PENDING = TypeAdapter(Annotated[_NewCredential | _RenewedCredential, Field(discriminator="mode")])


class _NewSealed(BaseModel):
    app_secret: SecretStr
    code_verifier: str


class _RenewedSealed(BaseModel):
    code_verifier: str


class _Held(BaseModel):
    """The grant waiting for Save. The whole credential is in `sealed`, in one envelope."""

    handle_sha256: str
    hold_id: str
    name: str
    description: str | None
    visibility: Literal["private", "team", "org"]
    app_key: str
    sealed: str
    key_version: int
    expires_at: datetime


def _refusal(message: str, code: str) -> BadRequestError:
    """A refusal the console maps to its own words by `details.code`."""
    return BadRequestError(message=message, details={"code": code})


def _digest(nonce: str) -> str:
    return hashlib.sha256(nonce.encode()).hexdigest()


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class DropboxAuthorizationService:
    """Start and finish authorizing a Dropbox app, storing the result in the vault."""

    def __init__(
        self,
        db: AsyncSession,
        redis: RedisClient,
        *,
        oauth_factory: Callable[[], DropboxOAuth] = DropboxOAuth,
    ) -> None:
        self.db = db
        self.redis = redis
        self._oauth_factory = oauth_factory
        self._secrets = OrganizationSecretService(db, dropbox_oauth=oauth_factory)

    @staticmethod
    def redirect_uri() -> DropboxRedirect:
        """The callback address, built from `FRONTEND_URL` and nothing a caller sent.

        Dropbox redirects only to an address registered exactly on the app, and
        takes `http` only for `localhost`.
        """
        uri = f"{settings.FRONTEND_URL.rstrip('/')}/api/secrets/dropbox/callback"
        parts = urlsplit(uri)
        accepted = parts.scheme == "https" or (
            parts.scheme == "http" and parts.hostname == "localhost"
        )
        return DropboxRedirect(uri=uri, accepted_by_dropbox=accepted)

    async def start_create(
        self,
        ctx: Principal,
        *,
        browser_nonce: str,
        app_key: str,
        app_secret: SecretStr,
        name: str,
        description: str | None,
        visibility: Visibility,
    ) -> str:
        """Begin authorizing a new credential; returns the address to send the person to.

        Raises:
            AuthorizationError: Under an impersonation.
            AlreadyExistsError: If the name is taken - said now, so the callback
                cannot fail on it after the person has consented.
        """
        refuse_binding_while_impersonating("Authorizing Dropbox")
        await self._secrets.refuse_taken_name(ctx, name)
        verifier = secrets.token_urlsafe(64)
        scope = VaultScope.organization(ctx.organization_id)
        sealed = vault.seal(
            json.dumps({"app_secret": app_secret.get_secret_value(), "code_verifier": verifier}),
            scope=scope,
        )
        state = await self._remember(
            {
                "mode": "create",
                "user_id": str(ctx.subject_id),
                "organization_id": str(ctx.organization_id),
                "nonce_sha256": _digest(browser_nonce),
                "name": name,
                "description": description,
                "visibility": visibility.value,
                "app_key": app_key,
                "sealed": sealed.ciphertext,
                "key_version": sealed.key_version,
            }
        )
        return self._authorize_url(app_key, state, verifier)

    async def start_reconnect(self, ctx: Principal, secret_id: UUID, browser_nonce: str) -> str:
        """Begin authorizing an existing credential again, in place.

        The app key and secret are not copied to Redis; the callback reads them again.

        Raises:
            AuthorizationError: Under an impersonation.
            NotFoundError: If the caller may not edit the secret.
            BadRequestError: If it is not a Dropbox credential.
        """
        refuse_binding_while_impersonating("Authorizing Dropbox")
        stored = await self._secrets.dropbox_app_for_authorization(ctx, secret_id)
        verifier = secrets.token_urlsafe(64)
        sealed = vault.seal(
            json.dumps({"code_verifier": verifier}),
            scope=VaultScope.organization(ctx.organization_id),
        )
        state = await self._remember(
            {
                "mode": "reconnect",
                "secret_id": str(secret_id),
                "user_id": str(ctx.subject_id),
                "organization_id": str(ctx.organization_id),
                "nonce_sha256": _digest(browser_nonce),
                "sealed": sealed.ciphertext,
                "key_version": sealed.key_version,
            }
        )
        return self._authorize_url(stored.app_key, state, verifier)

    async def complete(
        self, ctx: Principal, *, state: str, code: str, browser_nonce: str
    ) -> AuthorizationResult:
        """Finish an authorization: exchange the code and store the refresh token.

        The pending state is consumed first, so a code is tried once whatever the
        outcome. A state that is missing, another user's or organization's, or
        presented with the wrong nonce, is refused in one and the same way: which
        states exist is not the caller's to learn.

        Raises:
            BadRequestError: With `details["code"]` naming why - `expired`,
                `refused`, `unreachable`, `no_refresh_token` or `other_account`.
            AuthorizationError: Under an impersonation, or when the permission to
                add credentials was lost (`details["code"] == "permission"`).
            NotFoundError: A renewed credential the caller may no longer edit.
        """
        raw = await self.redis.getdel(PENDING_KEY.format(state=state))
        pending = _PENDING.validate_json(raw) if raw is not None else None
        if not (
            pending is not None
            and pending.user_id == str(ctx.subject_id)
            and pending.organization_id == str(ctx.organization_id)
            and secrets.compare_digest(pending.nonce_sha256, _digest(browser_nonce))
        ):
            raise _refusal(_EXPIRED, "expired")
        refuse_binding_while_impersonating("Authorizing Dropbox")
        plaintext = vault.unseal(
            pending.sealed,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=pending.key_version,
        )
        if isinstance(pending, _NewCredential):
            if not PrincipalService.holds(ctx, Perm.SECRETS_CREATE):
                raise AuthorizationError(
                    message="You can no longer add credentials to this organization's vault.",
                    details={"code": "permission"},
                )
            fresh = _NewSealed.model_validate_json(plaintext)
            app_key, app_secret, verifier = pending.app_key, fresh.app_secret, fresh.code_verifier
            expected_account = None
        else:
            stored = await self._secrets.dropbox_app_for_authorization(ctx, pending.secret_id)
            app_key, app_secret, expected_account = (
                stored.app_key,
                stored.app_secret,
                stored.account_id,
            )
            verifier = _RenewedSealed.model_validate_json(plaintext).code_verifier
        refresh_token, account_id = await self._exchange(
            app_key=app_key, app_secret=app_secret, code=code, verifier=verifier
        )
        try:
            value = DropboxAppSecret(
                app_key=app_key,
                app_secret=app_secret,
                refresh_token=refresh_token,
                account_id=account_id,
            )
        except ValidationError:
            # The validation error would quote the refresh token.
            raise _refusal(
                "Dropbox returned a refresh token that cannot be stored. Start again.",
                "no_refresh_token",
            ) from None
        if isinstance(pending, _NewCredential):
            handle = await self._hold(ctx, pending, value)
            return AuthorizationResult(hold=handle)
        if expected_account not in (None, account_id):
            await self._discard(value)
            raise _refusal(
                "You authorized a different Dropbox account. Authorize the account this "
                "credential reads, or add a new credential for the other account.",
                "other_account",
            )
        try:
            outcome = await self._secrets.update_reporting(ctx, pending.secret_id, value=value)
        except Exception:
            # The grant was minted for a renewal that could not be stored: it must not
            # stay alive at Dropbox with nothing holding it.
            await self._discard(value)
            raise
        return AuthorizationResult(
            secret=outcome.secret, previous_authorization=outcome.previous_authorization
        )

    async def held(self, ctx: Principal, *, handle: str) -> HeldAuthorization:
        """What the caller typed before authorizing, so the form can be filled in again.

        Only the caller's own hold, presented with the handle the browser holds, and
        only its non-secret fields. `hold_id` names this very hold: Save must send it
        back, so a form filled from one hold cannot store another.

        Raises:
            NotFoundError: If nothing is held for this handle.
        """
        waiting = await self._waiting(self._held_key(ctx), handle)
        if waiting is None:
            raise NotFoundError(message="No Dropbox authorization is waiting to be saved.")
        _, held = waiting
        return HeldAuthorization(
            name=held.name,
            description=held.description,
            visibility=held.visibility,
            app_key=held.app_key,
            hold_id=held.hold_id,
            expires_at=held.expires_at,
        )

    async def create_from_hold(
        self,
        ctx: Principal,
        *,
        handle: str,
        hold_id: str,
        name: str,
        description: str | None,
        visibility: Visibility,
    ) -> OrganizationSecret:
        """Store the grant on hold as a new credential, named and shared as chosen now.

        The hold is read, not taken, until the credential exists: a wrong handle
        cannot destroy the member's live grant, and a name that is taken leaves it for
        a second try. The claim comes last and is atomic, so a Save that races another
        Save or a discard fails after the row was written, and the request's
        transaction rolls the row back.

        Takes the member's hold lock first, so the delayed revoke of an unsaved grant
        cannot run between the read and the write.

        Raises:
            BadRequestError: `details["code"] == "expired"` when nothing is held for
                this handle and `hold_id` - it expired, was used, replaced or
                discarded, or the form was filled from another hold.
            AlreadyExistsError: If the name is taken; the grant stays on hold.
            AuthorizationError: Under an impersonation.
        """
        refuse_binding_while_impersonating("Authorizing Dropbox")
        # The delayed revoke of an unsaved grant takes this lock too: whichever comes
        # first decides, and a Save that began earlier is seen by the job as a stored row.
        await hold_subject(self.db, LockScope.DROPBOX_HOLD_PER_MEMBER, ctx.subject_id)
        key = self._held_key(ctx)
        waiting = await self._waiting(key, handle)
        if waiting is None:
            raise _refusal(_EXPIRED, "expired")
        raw, held = waiting
        if not secrets.compare_digest(held.hold_id, hold_id):
            raise _refusal(_EXPIRED, "expired")
        value = unseal_kind(
            held.sealed,
            model=DropboxAppSecret,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=held.key_version,
        )
        secret = await self._secrets.create(
            ctx,
            name=name,
            value=value,
            description=description,
            purpose=PURPOSE,
            visibility=visibility,
        )
        if not await self.redis.delete_if_equals(key, raw):
            raise _refusal(_EXPIRED, "expired")
        # The hold is gone, and the credential is only as real as this transaction: if
        # the commit fails, the grant would stay alive at Dropbox with nobody to use it.
        spawn_after_rollback(self.db, self._discard(value), name="dropbox-held-revoke")
        return secret

    async def discard_hold(self, ctx: Principal, *, handle: str, hold_id: str) -> None:
        """Drop the grant on hold and ask Dropbox to revoke it.

        Silent for a stale selection or nothing held: which holds exist is not the
        caller's to learn.
        """
        key = self._held_key(ctx)
        waiting = await self._waiting(key, handle)
        if waiting is None:
            return
        raw, held = waiting
        if secrets.compare_digest(held.hold_id, hold_id) and await self.redis.delete_if_equals(
            key, raw
        ):
            await self._revoke_held(ctx, held)

    async def _waiting(self, key: str, handle: str) -> tuple[str, _Held] | None:
        """The stored hold and its raw text, if it is there and `handle` is its own."""
        raw = await self.redis.get(key)
        if raw is None:
            return None
        held = _Held.model_validate_json(raw)
        if not secrets.compare_digest(held.handle_sha256, _digest(handle)):
            return None
        return raw, held

    @staticmethod
    def _held_key(ctx: Principal) -> str:
        return HELD_KEY.format(organization_id=ctx.organization_id, user_id=ctx.subject_id)

    async def _hold(self, ctx: Principal, pending: _NewCredential, value: DropboxAppSecret) -> str:
        """Keep a new grant for Save, replacing and revoking one the member already held.

        Also queues the job that revokes the grant if it is never saved or discarded,
        and an in-process undo for a callback whose transaction does not commit.
        """
        key = self._held_key(ctx)
        # Before anything that can fail, Redis included: a callback that does not
        # commit loses the job and the handle with it, so the hold goes too (a Save
        # on it would store a token already revoked) and the grant is revoked here.
        written: list[str] = []
        spawn_after_rollback(
            self.db, self._undo_hold(key, written, value), name="dropbox-held-revoke"
        )
        earlier = await self.redis.getdel(key)
        if earlier is not None:
            await self._revoke_held(ctx, _Held.model_validate_json(earlier))
        handle = secrets.token_urlsafe(32)
        sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
        held = _Held(
            handle_sha256=_digest(handle),
            hold_id=secrets.token_urlsafe(16),
            name=pending.name,
            description=pending.description,
            visibility=pending.visibility,
            app_key=pending.app_key,
            sealed=sealed.ciphertext,
            key_version=sealed.key_version,
            expires_at=datetime.now(UTC) + timedelta(seconds=HELD_TTL_SECONDS),
        )
        record = held.model_dump_json()
        # The hold lives in Redis only; this job is what revokes the grant if it is never
        # saved or discarded. It sits in the request's transaction, so it exists only if
        # the browser is also told the handle. No dedupe key: a second hold by the same
        # member must not drop its own job.
        await self._secrets.queue_dropbox_retirement(
            organization_id=ctx.organization_id,
            sealed=sealed.ciphertext,
            key_version=sealed.key_version,
            reason="unclaimed",
            name=pending.name,
            member_id=ctx.subject_id,
            run_after=held.expires_at + HELD_REVOKE_GRACE,
        )
        # Before the write: a set that stored the value and then raised must still be undone.
        written.append(record)
        await self.redis.set(key, record, ttl=HELD_TTL_SECONDS)
        return handle

    async def _undo_hold(self, key: str, written: list[str], value: DropboxAppSecret) -> None:
        """Forget the hold a callback wrote, if it did, and revoke the grant it did not keep."""
        for record in written:
            await self.redis.delete_if_equals(key, record)
        await self._discard(value)

    async def _revoke_held(self, ctx: Principal, held: _Held) -> None:
        """Revoke a grant that will not be stored; one that cannot be opened is skipped."""
        try:
            value = unseal_kind(
                held.sealed,
                model=DropboxAppSecret,
                scope=VaultScope.organization(ctx.organization_id),
                key_version=held.key_version,
            )
        except BadRequestError:
            logger.warning("A held Dropbox authorization cannot be opened to revoke it")
            return
        await self._discard(value)

    async def _remember(self, pending: dict[str, object]) -> str:
        state = secrets.token_urlsafe(32)
        await self.redis.set(
            PENDING_KEY.format(state=state), json.dumps(pending), ttl=PENDING_TTL_SECONDS
        )
        return state

    def _authorize_url(self, app_key: str, state: str, verifier: str) -> str:
        query = urlencode(
            {
                "client_id": app_key,
                "response_type": "code",
                "token_access_type": "offline",
                "redirect_uri": self.redirect_uri().uri,
                "state": state,
                "code_challenge": _challenge(verifier),
                "code_challenge_method": "S256",
                "scope": " ".join(SCOPES),
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    async def _exchange(
        self, *, app_key: str, app_secret: SecretStr, code: str, verifier: str
    ) -> tuple[SecretStr, str | None]:
        oauth = self._oauth_factory()
        try:
            grant = await oauth.exchange_code(
                app_key=app_key,
                app_secret=app_secret,
                code=code,
                code_verifier=verifier,
                redirect_uri=self.redirect_uri().uri,
            )
        except DropboxTokenRefused as refused:
            if refused.code == "invalid_grant":
                raise _refusal(_EXPIRED, "expired") from None
            if refused.code == "invalid_client":
                raise _refusal(
                    "Dropbox refused the app key or the app secret (invalid_client). Check "
                    "both against the app's Settings tab in the Dropbox App Console.",
                    "refused",
                ) from None
            raise _refusal(
                f"Dropbox did not accept this authorization ({refused.code}). Start again.",
                "refused",
            ) from None
        except DropboxUnavailable:
            raise _refusal(
                "Dropbox could not be reached to finish the authorization. Start again.",
                "unreachable",
            ) from None
        except ExternalServiceError:
            raise _refusal(
                "Dropbox did not accept this authorization. Start again.", "refused"
            ) from None
        finally:
            await oauth.aclose()
        if grant.refresh_token is None:
            raise _refusal("Dropbox returned no refresh token. Start again.", "no_refresh_token")
        return grant.refresh_token, grant.account_id

    async def _discard(self, value: DropboxAppSecret) -> None:
        """Revoke a grant that is not going to be stored, so it does not stay alive at Dropbox."""
        oauth = self._oauth_factory()
        try:
            await revoke_authorization(oauth, value)
        except ExternalServiceError:
            # Best effort: the grant is in no row, so nothing else depends on this call.
            # A grant that was held also has its delayed retirement job (queued by
            # `_hold`) as a backstop; one refused or never stored has none.
            logger.warning("Dropbox did not confirm the revocation of an unsaved grant")
        finally:
            await oauth.aclose()
