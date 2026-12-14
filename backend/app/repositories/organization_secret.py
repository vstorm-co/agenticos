"""Organization secret repository (PostgreSQL async).

`organization_id` is a required keyword on every function here. A secret is
the last thing that should leak across tenants, and a forgotten filter must not
look like an ordinary call (see tests/test_org_scope_regression.py).
"""

from typing import Literal
from uuid import UUID

from sqlalchemy import Text, bindparam, cast, false, func, literal, or_, select, text, type_coerce
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.secret_kinds import SecretKind, normalized_mcp_server
from app.db.models.agent import Agent
from app.db.models.channel_bot import ChannelBot
from app.db.models.credential import ModelProfile
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import Visibility


async def get(
    db: AsyncSession, secret_id: UUID, *, organization_id: UUID
) -> OrganizationSecret | None:
    result = await db.execute(
        select(OrganizationSecret).where(
            OrganizationSecret.id == secret_id,
            OrganizationSecret.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def get_locked(
    db: AsyncSession, secret_id: UUID, *, organization_id: UUID
) -> OrganizationSecret | None:
    """The secret, its row locked to the end of the transaction - for a compare-and-swap."""
    result = await db.execute(
        select(OrganizationSecret)
        .where(
            OrganizationSecret.id == secret_id,
            OrganizationSecret.organization_id == organization_id,
        )
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def get_for_rotation(
    db: AsyncSession, secret_id: UUID, *, organization_id: UUID
) -> OrganizationSecret | None:
    """The secret re-read past the session's cache, its row locked against another rotation.

    `FOR NO KEY UPDATE`: it excludes a second rotation but not an insert that
    references the row, whose foreign-key check takes `FOR KEY SHARE`. The stronger
    lock would deadlock with a model profile created on this secret, which holds
    its own advisory lock first.
    """
    result = await db.execute(
        select(OrganizationSecret)
        .where(
            OrganizationSecret.id == secret_id,
            OrganizationSecret.organization_id == organization_id,
        )
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_by_name(
    db: AsyncSession, name: str, *, organization_id: UUID
) -> OrganizationSecret | None:
    result = await db.execute(
        select(OrganizationSecret).where(
            OrganizationSecret.name == name,
            OrganizationSecret.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def list_org_visible_by_kind(
    db: AsyncSession, *, organization_id: UUID, kind: str
) -> list[OrganizationSecret]:
    """The organization-visible secrets of a given kind, ordered by name.

    For a kind whose credential is *spent by the platform* rather than picked by
    a person - the GitHub OAuth App, read server-side to run a token exchange.
    Only `org`-visible rows qualify: a member's private secret of the same kind
    must never be silently spent for the whole organization's connection, which
    is what an unfiltered by-kind lookup did. All matches are returned so the
    caller can refuse ambiguity instead of taking whichever name sorts first;
    `list_secrets` remains the path for a chooser that shows them all.
    """
    result = await db.execute(
        select(OrganizationSecret)
        .where(
            OrganizationSecret.organization_id == organization_id,
            OrganizationSecret.kind == kind,
            OrganizationSecret.visibility == Visibility.ORG.value,
        )
        .order_by(OrganizationSecret.name.asc())
    )
    return list(result.scalars().all())


async def list_by_kind(
    db: AsyncSession, *, organization_id: UUID, kind: str
) -> list[OrganizationSecret]:
    """Every secret of a kind in the organization, whatever its visibility.

    For a check that must see all holders of a credential - whether another secret
    uses the same token - rather than the ones a caller may pick.
    """
    result = await db.execute(
        select(OrganizationSecret).where(
            OrganizationSecret.organization_id == organization_id,
            OrganizationSecret.kind == kind,
        )
    )
    return list(result.scalars().all())


async def get_many(
    db: AsyncSession, secret_ids: list[UUID], *, organization_id: UUID
) -> dict[UUID, OrganizationSecret]:
    """Fetch several secrets at once - one query per run, not one per binding."""
    if not secret_ids:
        return {}
    result = await db.execute(
        select(OrganizationSecret).where(
            OrganizationSecret.id.in_(secret_ids),
            OrganizationSecret.organization_id == organization_id,
        )
    )
    return {secret.id: secret for secret in result.scalars().all()}


async def list_secrets(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None = None,
    see_all: bool = True,
    shared_ids: list[UUID] | None = None,
    purposes: list[str] | None = None,
) -> list[OrganizationSecret]:
    """Every secret in one organization, before access is resolved.

    `see_all` is the caller's role reaching the whole organization; when it is
    false only the caller's own keys, the organization-wide ones and those in
    `shared_ids` come back.

    `purposes` narrows to the keys a particular slot can use - the Tavily keys
    for a web-search binding, the OpenRouter ones for a model picker. Filtering
    here rather than in the caller keeps "which keys exist for X" one query
    instead of a list comprehension over the whole vault.
    """
    query = select(OrganizationSecret).where(OrganizationSecret.organization_id == organization_id)
    if purposes:
        query = query.where(OrganizationSecret.purpose.in_(purposes))
    if not see_all:
        # The same predicate every shared resource here uses: mine, the
        # organization's, or one explicitly shared with me. A team-visible key
        # nobody granted is deliberately invisible - "team" means named
        # members, not everybody.
        query = query.where(
            or_(
                OrganizationSecret.owner_user_id == user_id,
                OrganizationSecret.visibility == Visibility.ORG.value,
                OrganizationSecret.id.in_(shared_ids) if shared_ids else false(),
            )
        )
    result = await db.execute(query.order_by(OrganizationSecret.name.asc()))
    return list(result.scalars().all())


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    name: str,
    description: str | None,
    kind: str,
    purpose: str,
    visibility: str,
    owner_user_id: UUID | None,
    sealed_secret: str,
    hint: str,
    key_version: int,
    created_by_user_id: UUID | None,
    mcp_oauth_server: str | None = None,
    endpoints: list[str] | None = None,
) -> OrganizationSecret:
    secret = OrganizationSecret(
        organization_id=organization_id,
        name=name,
        description=description,
        kind=kind,
        purpose=purpose,
        visibility=visibility,
        owner_user_id=owner_user_id,
        sealed_secret=sealed_secret,
        hint=hint,
        key_version=key_version,
        created_by_user_id=created_by_user_id,
        mcp_oauth_server=mcp_oauth_server,
        endpoints=endpoints or [],
    )
    db.add(secret)
    await db.flush()
    await db.refresh(secret)
    return secret


async def update(
    db: AsyncSession, *, secret: OrganizationSecret, update_data: dict[str, object]
) -> OrganizationSecret:
    for field, value in update_data.items():
        setattr(secret, field, value)
    db.add(secret)
    await db.flush()
    await db.refresh(secret)
    return secret


async def delete(db: AsyncSession, secret_id: UUID, *, organization_id: UUID) -> bool:
    secret = await get(db, secret_id, organization_id=organization_id)
    if secret is None:
        return False
    await db.delete(secret)
    await db.flush()
    return True


async def promote_owned_private_to_org(db: AsyncSession, *, owner_user_id: UUID) -> int:
    """Make every private secret this user owns org-visible, across all their orgs.

    Deliberately not org-scoped, unlike the rest of this module: it runs when the
    owner's account is deleted, and `owner_user_id` is about to be nulled by the
    `SET NULL` cascade. `ck_secret_private_needs_owner` forbids a private secret
    with no owner, so without this the delete violates the check and 500s (#9).
    Promoting to org visibility is the outcome the column comment names - a
    personal key whose owner leaves "becomes the organization's problem to clean
    up" - and it leaves the row reachable rather than stranded.

    Returns the number of rows promoted.
    """
    result = await db.execute(
        sql_update(OrganizationSecret)
        .where(
            OrganizationSecret.owner_user_id == owner_user_id,
            OrganizationSecret.visibility == Visibility.PRIVATE.value,
        )
        .values(visibility=Visibility.ORG.value)
    )
    await db.flush()
    return result.rowcount  # ty: ignore[missing-attribute]


async def agents_using_for_secrets(
    db: AsyncSession, *, organization_id: UUID, secret_ids: list[UUID]
) -> dict[UUID, list[tuple[UUID, str]]]:
    """For each secret, the agents whose draft spec binds it - in one query.

    The vault listing asks this of every secret on the page, so it is answered
    in one grouped read rather than one per secret (#953). A JSONB match rather
    than a column, because a binding lives inside the spec - which is the right
    place for it: the spec is what gets versioned, exported and reviewed. The
    *draft* is queried rather than the published version because "what breaks if
    I delete this key" includes an agent about to be published with it.

    Every requested id is a key in the result, mapping to its agents in name
    order; a secret nothing binds maps to an empty list.
    """
    usage: dict[UUID, list[tuple[UUID, str]]] = {secret_id: [] for secret_id in secret_ids}
    if not secret_ids:
        return usage
    # `jsonb_array_elements` errors on anything that is not an array, so the
    # `CASE` hands it an empty one for an agent whose spec has no `capabilities`
    # list - the same rows the per-secret `@>` containment quietly skipped.
    query = text(
        """
        SELECT DISTINCT a.id, a.name, cap ->> 'secret_id' AS secret_id
        FROM agents a
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(a.draft_spec -> 'capabilities') = 'array'
                THEN a.draft_spec -> 'capabilities'
                ELSE '[]'::jsonb
            END
        ) AS cap
        WHERE a.organization_id = :organization_id
          AND cap ->> 'secret_id' IN :secret_ids
        ORDER BY a.name
        """
    ).bindparams(
        bindparam("organization_id", type_=PG_UUID(as_uuid=True)),
        bindparam("secret_ids", expanding=True),
    )
    result = await db.execute(
        query,
        {"organization_id": organization_id, "secret_ids": [str(s) for s in secret_ids]},
    )
    for agent_id, name, secret_id in result.all():
        usage[UUID(secret_id)].append((agent_id, name))
    return usage


type SecretUser = tuple[Literal["agent", "mcp_connection", "channel_bot"], UUID | None, str | None]


async def other_users_of_secrets(
    db: AsyncSession, *, organization_id: UUID, secret_ids: list[UUID]
) -> dict[UUID, list[SecretUser]]:
    """For each secret, what uses it other than a capability binding - in three queries.

    - an agent whose draft names, anywhere, a model profile paid with the key;
    - a channel bot that transcribes voice messages with it;
    - an organization MCP connection signing in to the server the key is the
      registered OAuth client of. The connection's own record of which client
      it used is sealed, so this counts every OAuth connection to that server;
      a member's personal connection is counted without its id or name.

    Every requested id is a key in the result; each list is in name order.
    """
    users: dict[UUID, list[SecretUser]] = {secret_id: [] for secret_id in secret_ids}
    if not secret_ids:
        return users
    profile_id = func.jsonb_build_object("id", cast(ModelProfile.id, Text))
    through_profiles = await db.execute(
        select(type_coerce(ModelProfile.secret_id, PG_UUID(as_uuid=True)), Agent.id, Agent.name)
        .join(
            Agent,
            (Agent.organization_id == ModelProfile.organization_id)
            & func.jsonb_path_exists(
                Agent.draft_spec, cast(literal("$.** ? (@ == $id)"), JSONPATH), profile_id
            ),
        )
        .where(
            ModelProfile.organization_id == organization_id,
            ModelProfile.secret_id.in_(secret_ids),
        )
        .distinct()
        .order_by(Agent.name)
    )
    for secret_id, agent_id, name in through_profiles.all():
        users[secret_id].append(("agent", agent_id, name))
    bots = await db.execute(
        select(
            type_coerce(ChannelBot.speech_to_text_secret_id, PG_UUID(as_uuid=True)),
            ChannelBot.id,
            ChannelBot.name,
        )
        .where(
            ChannelBot.organization_id == organization_id,
            ChannelBot.speech_to_text_secret_id.in_(secret_ids),
        )
        .order_by(ChannelBot.name)
    )
    for secret_id, bot_id, name in bots.all():
        users[secret_id].append(("channel_bot", bot_id, name))
    servers = dict(
        (
            await db.execute(
                select(OrganizationSecret.mcp_oauth_server, OrganizationSecret.id).where(
                    OrganizationSecret.organization_id == organization_id,
                    OrganizationSecret.id.in_(secret_ids),
                    OrganizationSecret.kind == SecretKind.MCP_OAUTH_CLIENT.value,
                )
            )
        ).all()
    )
    if servers:
        connections = await db.execute(
            select(
                McpConnection.id,
                func.coalesce(McpConnection.label, McpConnection.name),
                McpConnection.url,
                McpConnection.scope == "org",
            )
            .where(
                McpConnection.organization_id == organization_id,
                McpConnection.auth_type == "oauth",
                McpConnection.archived_at.is_(None),
            )
            .order_by(McpConnection.name)
        )
        for connection_id, name, url, shared in connections.all():
            try:
                secret_id = servers.get(normalized_mcp_server(url))
            except ValueError:
                continue
            if secret_id is not None:
                users[secret_id].append(
                    ("mcp_connection", connection_id, name)
                    if shared
                    else ("mcp_connection", None, None)
                )
    return users


async def authorization_generation(
    db: AsyncSession, secret_id: UUID, *, organization_id: UUID
) -> UUID | None:
    """Read credential identity afresh without unsealing it or using an ORM cache."""
    return await db.scalar(
        select(OrganizationSecret.authorization_generation).where(
            OrganizationSecret.id == secret_id,
            OrganizationSecret.organization_id == organization_id,
        )
    )


async def mcp_oauth_client(
    db: AsyncSession, *, organization_id: UUID, server_url: str
) -> OrganizationSecret | None:
    result = await db.execute(
        select(OrganizationSecret)
        .where(
            OrganizationSecret.organization_id == organization_id,
            OrganizationSecret.kind == "mcp_oauth_client",
            OrganizationSecret.visibility == Visibility.ORG.value,
            OrganizationSecret.mcp_oauth_server == server_url,
        )
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def event_source_secret(
    db: AsyncSession, secret_id: UUID, *, organization_id: UUID, lock: bool = False
) -> OrganizationSecret | None:
    """Fresh ingress authority; optional shared lock keeps verification valid until receipt."""
    query = (
        select(OrganizationSecret)
        .where(
            OrganizationSecret.id == secret_id,
            OrganizationSecret.organization_id == organization_id,
        )
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(read=True)
    return await db.scalar(query)
