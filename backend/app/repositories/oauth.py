"""OAuth repository for the platform's MCP authorization server (PostgreSQL async)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.api_key import ApiKey
from app.db.models.oauth import (
    OAuthAuthorizationCode,
    OAuthAuthorizationRequest,
    OAuthClient,
    OAuthGrant,
    OAuthRefreshToken,
)
from app.db.models.organization import Organization
from app.db.models.user import User


async def get_client(db: AsyncSession, client_id: str) -> OAuthClient | None:
    return await db.get(OAuthClient, client_id)


async def create_client(db: AsyncSession, *, client_id: str, info: dict[str, Any]) -> OAuthClient:
    client = OAuthClient(client_id=client_id, info=info)
    db.add(client)
    await db.flush()
    await db.refresh(client)
    return client


async def create_request(
    db: AsyncSession, *, client_id: str, params: dict[str, Any], expires_at: datetime
) -> OAuthAuthorizationRequest:
    row = OAuthAuthorizationRequest(client_id=client_id, params=params, expires_at=expires_at)
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def get_request(db: AsyncSession, request_id: UUID) -> OAuthAuthorizationRequest | None:
    return await db.get(OAuthAuthorizationRequest, request_id)


async def take_request(
    db: AsyncSession, request_id: UUID, *, now: datetime
) -> OAuthAuthorizationRequest | None:
    """Remove an unexpired authorization request and return it - to one caller only.

    One statement, so the row lock decides: a second approval (or a deny racing
    an approval) waits for the first to commit, then deletes nothing and gets
    `None`. Reading the request and deleting it later let both pass the read.
    """
    result = await db.execute(
        delete(OAuthAuthorizationRequest)
        .where(
            OAuthAuthorizationRequest.id == request_id,
            OAuthAuthorizationRequest.expires_at > now,
        )
        .returning(OAuthAuthorizationRequest)
        .execution_options(synchronize_session=False)
    )
    return result.scalar_one_or_none()


async def create_grant(
    db: AsyncSession, *, client_id: str, user_id: UUID, organization_id: UUID, scopes: list[str]
) -> OAuthGrant:
    grant = OAuthGrant(
        client_id=client_id, user_id=user_id, organization_id=organization_id, scopes=scopes
    )
    db.add(grant)
    await db.flush()
    await db.refresh(grant)
    return grant


async def get_grant(db: AsyncSession, grant_id: UUID) -> OAuthGrant | None:
    return await db.get(OAuthGrant, grant_id)


async def lock_grant(db: AsyncSession, grant_id: UUID) -> OAuthGrant | None:
    """The grant, re-read and locked until the transaction ends.

    An exchange holds it while it issues, and a revocation takes the same lock
    when it marks the grant, so neither can slip between the other's check and
    write.
    """
    result = await db.execute(
        select(OAuthGrant)
        .where(OAuthGrant.id == grant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_grant_in_org(
    db: AsyncSession, grant_id: UUID, *, organization_id: UUID
) -> OAuthGrant | None:
    result = await db.execute(
        select(OAuthGrant).where(
            OAuthGrant.id == grant_id, OAuthGrant.organization_id == organization_id
        )
    )
    return result.scalar_one_or_none()


async def list_grants(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID | None
) -> list[tuple[OAuthGrant, OAuthClient, str]]:
    """Live grants with their client and the consenting member's email, newest first."""
    query = (
        select(OAuthGrant, OAuthClient, User.email)
        .join(OAuthClient, OAuthClient.client_id == OAuthGrant.client_id)
        .join(User, User.id == OAuthGrant.user_id)
        .where(OAuthGrant.organization_id == organization_id, OAuthGrant.revoked_at.is_(None))
        .order_by(OAuthGrant.created_at.desc())
    )
    if user_id is not None:
        query = query.where(OAuthGrant.user_id == user_id)
    result = await db.execute(query)
    return [(grant, client, email) for grant, client, email in result.all()]


async def revoke_grant(db: AsyncSession, grant: OAuthGrant, *, at: datetime) -> None:
    """Revoke a grant and every access token issued under it.

    The grant is written first: the row lock that takes waits for an exchange
    holding :func:`lock_grant`, so the keys revoked below include the one it
    issued.
    """
    grant.revoked_at = at
    await db.flush()
    await db.execute(
        sql_update(ApiKey)
        .where(ApiKey.oauth_grant_id == grant.id, ApiKey.revoked_at.is_(None))
        .values(revoked_at=at)
    )
    await db.flush()


async def create_code(
    db: AsyncSession,
    *,
    code_hash: str,
    grant_id: UUID,
    code_challenge: str,
    redirect_uri: str,
    redirect_uri_provided_explicitly: bool,
    resource: str | None,
    expires_at: datetime,
) -> OAuthAuthorizationCode:
    code = OAuthAuthorizationCode(
        code_hash=code_hash,
        grant_id=grant_id,
        code_challenge=code_challenge,
        redirect_uri=redirect_uri,
        redirect_uri_provided_explicitly=redirect_uri_provided_explicitly,
        resource=resource,
        expires_at=expires_at,
    )
    db.add(code)
    await db.flush()
    return code


async def get_code(
    db: AsyncSession, code_hash: str
) -> tuple[OAuthAuthorizationCode, OAuthGrant] | None:
    """A code with the grant it binds - one row, as the foreign key guarantees."""
    result = await db.execute(
        select(OAuthAuthorizationCode, OAuthGrant)
        .join(OAuthGrant, OAuthGrant.id == OAuthAuthorizationCode.grant_id)
        .where(OAuthAuthorizationCode.code_hash == code_hash)
    )
    found = result.first()
    return (found[0], found[1]) if found else None


async def create_refresh_token(
    db: AsyncSession, *, token_hash: str, grant_id: UUID, scopes: list[str], expires_at: datetime
) -> OAuthRefreshToken:
    token = OAuthRefreshToken(
        token_hash=token_hash, grant_id=grant_id, scopes=scopes, expires_at=expires_at
    )
    db.add(token)
    await db.flush()
    return token


async def delete_expired_refresh_tokens(
    db: AsyncSession, *, grant_id: UUID, before: datetime
) -> None:
    """Drop one grant's lapsed refresh tokens.

    Only lapsed ones: a spent token still inside its lifetime is what reuse
    detection recognises when it is presented again, so it has to stay; a lapsed
    one is refused for its age before reuse is ever asked about.
    """
    await db.execute(
        delete(OAuthRefreshToken).where(
            OAuthRefreshToken.grant_id == grant_id, OAuthRefreshToken.expires_at < before
        )
    )


async def get_refresh_token(
    db: AsyncSession, token_hash: str
) -> tuple[OAuthRefreshToken, OAuthGrant] | None:
    """A refresh token with the grant it renews."""
    result = await db.execute(
        select(OAuthRefreshToken, OAuthGrant)
        .join(OAuthGrant, OAuthGrant.id == OAuthRefreshToken.grant_id)
        .where(OAuthRefreshToken.token_hash == token_hash)
    )
    found = result.first()
    return (found[0], found[1]) if found else None


async def consume_code(db: AsyncSession, row: OAuthAuthorizationCode, at: datetime) -> bool:
    """Spend a code, and say whether this call was the one that did.

    One conditional `UPDATE`, so of two exchanges presenting the same code at once
    exactly one finds it unspent: the database decides, not two reads that both
    saw `used_at IS NULL`.
    """
    spent = await db.execute(
        sql_update(OAuthAuthorizationCode)
        .where(
            OAuthAuthorizationCode.code_hash == row.code_hash,
            OAuthAuthorizationCode.used_at.is_(None),
        )
        .values(used_at=at)
        .returning(OAuthAuthorizationCode.code_hash)
    )
    return spent.scalar_one_or_none() is not None


async def consume_refresh_token(db: AsyncSession, row: OAuthRefreshToken, at: datetime) -> bool:
    """:func:`consume_code`, for a refresh token."""
    spent = await db.execute(
        sql_update(OAuthRefreshToken)
        .where(
            OAuthRefreshToken.token_hash == row.token_hash,
            OAuthRefreshToken.used_at.is_(None),
        )
        .values(used_at=at)
        .returning(OAuthRefreshToken.token_hash)
    )
    return spent.scalar_one_or_none() is not None


async def delete_unclaimed_clients(db: AsyncSession, *, before: datetime) -> None:
    """Forget clients registered before `before` that never got a grant.

    Registration is open, so a client nobody completed sign-in for is a row a
    stranger chose to create; once it is older than any sign-in could take, it
    goes. A client with a grant - live or revoked - stays, as its record.
    """
    claimed = select(OAuthGrant.client_id)
    await db.execute(
        delete(OAuthClient).where(
            OAuthClient.created_at < before, OAuthClient.client_id.not_in(claimed)
        )
    )


async def delete_surplus_requests(db: AsyncSession, *, client_id: str, keep: int) -> None:
    """Delete all but the newest `keep` requests still held for `client_id`."""
    newest = (
        select(OAuthAuthorizationRequest.id)
        .where(OAuthAuthorizationRequest.client_id == client_id)
        .order_by(OAuthAuthorizationRequest.created_at.desc())
        .limit(keep)
    )
    await db.execute(
        delete(OAuthAuthorizationRequest).where(
            OAuthAuthorizationRequest.client_id == client_id,
            OAuthAuthorizationRequest.id.not_in(newest),
        )
    )


async def delete_expired_requests(db: AsyncSession, *, before: datetime) -> None:
    await db.execute(
        delete(OAuthAuthorizationRequest).where(OAuthAuthorizationRequest.expires_at < before)
    )


async def revoke_grants_for_member(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, at: datetime
) -> None:
    """Revoke every app one person connected in one organization.

    Grants before their keys, as `revoke_grant` orders it: an exchange in flight
    holds the grant's row, and the keys are revoked once it has issued its own.
    """
    await db.execute(
        sql_update(OAuthGrant)
        .where(
            OAuthGrant.organization_id == organization_id,
            OAuthGrant.user_id == user_id,
            OAuthGrant.revoked_at.is_(None),
        )
        .values(revoked_at=at)
    )
    await db.flush()


async def list_live_grants_of(
    db: AsyncSession, *, user_id: UUID
) -> list[tuple[OAuthGrant, OAuthClient, str]]:
    """Live grants one person gave, in every organization, with the client and the
    organization's name, newest first."""
    result = await db.execute(
        select(OAuthGrant, OAuthClient, Organization.name)
        .join(OAuthClient, OAuthClient.client_id == OAuthGrant.client_id)
        .join(Organization, Organization.id == OAuthGrant.organization_id)
        .where(OAuthGrant.user_id == user_id, OAuthGrant.revoked_at.is_(None))
        .order_by(OAuthGrant.created_at.desc())
    )
    return [(grant, client, name) for grant, client, name in result.all()]


async def revoke_grants_of(db: AsyncSession, *, user_id: UUID, at: datetime) -> list[UUID]:
    """Revoke every grant one person gave, in every organization, and return the
    organization of each. Their tokens are keys, revoked by
    `api_key.revoke_issued_by` after this - grants first, as `revoke_grant` orders it."""
    result = await db.execute(
        sql_update(OAuthGrant)
        .where(OAuthGrant.user_id == user_id, OAuthGrant.revoked_at.is_(None))
        .values(revoked_at=at)
        .returning(OAuthGrant.organization_id)
    )
    revoked = list(result.scalars().all())
    await db.flush()
    return revoked
