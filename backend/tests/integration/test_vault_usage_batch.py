"""Which agents bind each secret, resolved for a whole page in one query (#953).

The vault listing used to ask this once per secret. Batched, it is one grouped
JSONB read - which only a real database exercises: the query unnests each agent's
draft-spec capabilities and matches the bound `secret_id`, and the guard that
keeps `jsonb_array_elements` off a spec whose `capabilities` is not an array is
exactly the kind of thing a mock cannot show.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.core.secret_kinds import SecretKind
from app.db.models.agent import Agent
from app.db.models.channel_bot import ChannelBot
from app.db.models.credential import ModelProfile
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.user import User
from app.repositories import organization_secret as organization_secret_repo

pytestmark = pytest.mark.anyio


async def _org(db: Any) -> Organization:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
    )
    db.add(org)
    await db.flush()
    return org


async def _agent(db: Any, org: Organization, *, name: str, capabilities: Any) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        name=name,
        draft_spec={"capabilities": capabilities} if capabilities is not None else {},
    )
    db.add(agent)
    await db.flush()
    return agent


def _binds(*secret_ids: uuid.UUID) -> list[dict[str, str]]:
    return [{"key": "knowledge", "secret_id": str(s)} for s in secret_ids]


async def test_it_groups_agents_by_the_secret_their_draft_binds(db: Any) -> None:
    org = await _org(db)
    s1, s2, s3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    beta = await _agent(db, org, name="Beta", capabilities=_binds(s1, s2))
    alfa = await _agent(db, org, name="Alfa", capabilities=_binds(s1))

    usage = await organization_secret_repo.agents_using_for_secrets(
        db, organization_id=org.id, secret_ids=[s1, s2, s3]
    )

    # Name order, and every requested id is a key - one nothing binds included.
    assert usage[s1] == [(alfa.id, "Alfa"), (beta.id, "Beta")]
    assert usage[s2] == [(beta.id, "Beta")]
    assert usage[s3] == []


async def test_an_agent_in_another_organization_is_not_counted(db: Any) -> None:
    org = await _org(db)
    other = await _org(db)
    secret = uuid.uuid4()
    mine = await _agent(db, org, name="Mine", capabilities=_binds(secret))
    await _agent(db, other, name="Theirs", capabilities=_binds(secret))

    usage = await organization_secret_repo.agents_using_for_secrets(
        db, organization_id=org.id, secret_ids=[secret]
    )

    assert usage[secret] == [(mine.id, "Mine")]


async def test_a_spec_whose_capabilities_are_not_a_list_is_skipped(db: Any) -> None:
    """`jsonb_array_elements` errors on a non-array; the query's `CASE` guard
    hands it an empty one instead, so these agents are simply absent."""
    org = await _org(db)
    secret = uuid.uuid4()
    binder = await _agent(db, org, name="Binder", capabilities=_binds(secret))
    await _agent(db, org, name="NoCapsKey", capabilities=None)
    await _agent(db, org, name="CapsNotAList", capabilities={"not": "a list"})

    usage = await organization_secret_repo.agents_using_for_secrets(
        db, organization_id=org.id, secret_ids=[secret]
    )

    assert usage[secret] == [(binder.id, "Binder")]


async def test_the_same_secret_bound_twice_counts_the_agent_once(db: Any) -> None:
    org = await _org(db)
    secret = uuid.uuid4()
    agent = await _agent(
        db,
        org,
        name="Twice",
        capabilities=[
            {"key": "knowledge", "secret_id": str(secret)},
            {"key": "mcp", "secret_id": str(secret)},
        ],
    )

    usage = await organization_secret_repo.agents_using_for_secrets(
        db, organization_id=org.id, secret_ids=[secret]
    )

    assert usage[secret] == [(agent.id, "Twice")]


async def test_no_secret_ids_asks_nothing(db: Any) -> None:
    org = await _org(db)
    assert (
        await organization_secret_repo.agents_using_for_secrets(
            db, organization_id=org.id, secret_ids=[]
        )
        == {}
    )


async def _secret(
    db: Any, org: Organization, kind: SecretKind, **fields: Any
) -> OrganizationSecret:
    secret = OrganizationSecret(
        organization_id=org.id,
        name=f"key-{uuid.uuid4().hex[:8]}",
        kind=kind.value,
        sealed_secret="sealed",
        **fields,
    )
    db.add(secret)
    await db.flush()
    return secret


async def _profile(db: Any, org: Organization, secret: OrganizationSecret) -> ModelProfile:
    profile = ModelProfile(
        organization_id=org.id,
        label=f"profile-{uuid.uuid4().hex[:8]}",
        provider="openai",
        model="gpt-4.1",
        secret_id=secret.id,
    )
    db.add(profile)
    await db.flush()
    return profile


async def _named(db: Any, org: Organization, name: str, spec: dict[str, Any]) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        name=name,
        draft_spec=spec,
    )
    db.add(agent)
    await db.flush()
    return agent


def _connection(org: Organization, name: str, url: str, **fields: Any) -> McpConnection:
    values: dict[str, Any] = {
        "organization_id": org.id,
        "scope": "org",
        "purpose": "mcp",
        "name": name,
        "url": url,
        "auth_type": "oauth",
    }
    values.update(fields)
    return McpConnection(**values)


async def test_an_agent_counts_wherever_its_draft_names_a_profile_paid_with_the_key(
    db: Any,
) -> None:
    org = await _org(db)
    key = await _secret(db, org, SecretKind.API_KEY)
    profile = await _profile(db, org, key)
    own = await _named(db, org, "Own", {"model_profile_id": str(profile.id)})
    reviewer = await _named(
        db, org, "Reviewed", {"reviewers": [{"name": "r", "model_profile_id": str(profile.id)}]}
    )
    await _named(db, org, "Quoting", {"instructions": f"Never use {profile.id} here"})
    other = await _org(db)
    await _named(db, other, "Theirs", {"model_profile_id": str(profile.id)})

    users = await organization_secret_repo.other_users_of_secrets(
        db, organization_id=org.id, secret_ids=[key.id]
    )

    assert users[key.id] == [("agent", own.id, "Own"), ("agent", reviewer.id, "Reviewed")]


async def test_a_channel_bot_counts_for_the_key_it_transcribes_with(db: Any) -> None:
    org = await _org(db)
    key = await _secret(db, org, SecretKind.API_KEY)
    unused = await _secret(db, org, SecretKind.API_KEY)
    bot = ChannelBot(
        organization_id=org.id,
        platform="telegram",
        name="Support",
        token_encrypted="sealed",
        secret_key_version=1,
        speech_to_text_provider="openai",
        speech_to_text_model="whisper-1",
        speech_to_text_secret_id=key.id,
    )
    db.add(bot)
    await db.flush()

    users = await organization_secret_repo.other_users_of_secrets(
        db, organization_id=org.id, secret_ids=[key.id, unused.id]
    )

    assert users == {key.id: [("channel_bot", bot.id, "Support")], unused.id: []}


async def test_an_oauth_client_counts_the_organization_connections_signing_in_to_its_server(
    db: Any,
) -> None:
    org = await _org(db)
    other = await _org(db)
    client = await _secret(
        db, org, SecretKind.MCP_OAUTH_CLIENT, mcp_oauth_server="https://linear.example/mcp"
    )
    owner = (await db.get(Organization, org.id)).created_by_user_id
    labelled = _connection(org, "linear", "https://linear.example/mcp", label="Linear (eng)")
    plain = _connection(org, "linear-2", "https://LINEAR.example/mcp")
    db.add_all(
        [
            labelled,
            plain,
            _connection(org, "bearer", "https://linear.example/mcp", auth_type="bearer"),
            _connection(org, "elsewhere", "https://notion.example/mcp"),
            _connection(org, "broken", "not a url"),
            _connection(org, "gone", "https://linear.example/mcp", archived_at=datetime.now(UTC)),
            _connection(
                org,
                "mine",
                "https://linear.example/mcp",
                scope="user",
                organization_id=None,
                user_id=owner,
            ),
            _connection(other, "theirs", "https://linear.example/mcp"),
        ]
    )
    personal = _connection(
        org, "my-linear", "https://linear.example/mcp", scope="user", user_id=owner
    )
    db.add(personal)
    await db.flush()

    users = await organization_secret_repo.other_users_of_secrets(
        db, organization_id=org.id, secret_ids=[client.id]
    )

    assert users[client.id] == [
        ("mcp_connection", labelled.id, "Linear (eng)"),
        ("mcp_connection", plain.id, "linear-2"),
        ("mcp_connection", None, None),
    ]


async def test_no_secret_ids_asks_nothing_of_other_users(db: Any) -> None:
    org = await _org(db)
    assert (
        await organization_secret_repo.other_users_of_secrets(
            db, organization_id=org.id, secret_ids=[]
        )
        == {}
    )
