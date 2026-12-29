"""Guarantees only the database can make about a service connection's key."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.service_connection import ServiceConnection
from app.db.models.user import User
from app.repositories import organization_repo

pytestmark = pytest.mark.anyio


async def _org(db) -> Organization:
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
    db.add(
        OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role="owner")
    )
    await db.flush()
    return org


async def _secret(db, org: Organization) -> OrganizationSecret:
    secret = OrganizationSecret(
        id=uuid.uuid4(),
        organization_id=org.id,
        name="gateway",
        purpose="openai_compatible",
        visibility="org",
        kind="api_key",
        sealed_secret="{}",
        hint="1234",
    )
    db.add(secret)
    await db.flush()
    return secret


def _connection(
    *, organization_id: uuid.UUID | None, secret_id: uuid.UUID | None = None, requires_key=False
) -> ServiceConnection:
    return ServiceConnection(
        id=uuid.uuid4(),
        organization_id=organization_id,
        kind="embedding",
        provider="openai_compatible",
        name=f"gw-{uuid.uuid4().hex[:6]}",
        base_url="https://gateway.example.com/v1",
        secret_id=secret_id,
        requires_key=requires_key,
    )


@pytest.mark.security
async def test_a_deployment_owned_connection_cannot_hold_a_key(db):
    org = await _org(db)
    secret = await _secret(db, org)
    db.add(_connection(organization_id=None, secret_id=secret.id, requires_key=True))
    with pytest.raises(IntegrityError) as raised:
        await db.flush()
    assert "service_connections_ck_service_connections_deployment_k_44ad" in str(raised.value)


async def test_only_an_embedding_connection_holds_a_price(db):
    org = await _org(db)
    priced = _connection(organization_id=org.id)
    priced.price_per_million_tokens = Decimal("0.02")
    db.add(priced)
    await db.flush()
    await db.refresh(priced)
    assert priced.price_per_million_tokens == Decimal("0.020000")

    ocr = _connection(organization_id=org.id)
    ocr.kind = "ocr"
    ocr.provider = "liteparse"
    ocr.price_per_million_tokens = Decimal(1)
    db.add(ocr)
    with pytest.raises(IntegrityError) as raised:
        await db.flush()
    assert "service_connections_price_embedding_check" in str(raised.value)


@pytest.mark.security
async def test_deleting_the_key_nulls_secret_id_and_keeps_requires_key(db):
    org = await _org(db)
    secret = await _secret(db, org)
    connection = _connection(organization_id=org.id, secret_id=secret.id, requires_key=True)
    db.add(connection)
    await db.flush()

    await db.delete(secret)
    await db.flush()
    await db.refresh(connection)

    assert connection.secret_id is None
    assert connection.requires_key is True


async def test_deleting_the_connection_nulls_the_knowledge_bases_endpoint(db):
    org = await _org(db)
    connection = _connection(organization_id=org.id)
    db.add(connection)
    await db.flush()
    kb = KnowledgeBase(
        id=uuid.uuid4(),
        name="Docs",
        scope=KBScope.ORG.value,
        organization_id=org.id,
        collection_name=f"c_{uuid.uuid4().hex[:12]}",
        embedding_model="my-embed",
        embedding_dim=1024,
        embedding_provider="openai_compatible",
        embedding_endpoint_id=connection.id,
        visibility="org",
    )
    db.add(kb)
    await db.flush()

    await db.delete(connection)
    await db.flush()
    await db.refresh(kb)

    assert kb.embedding_endpoint_id is None


@pytest.mark.security
async def test_connection_probe_excludes_legacy_references_from_other_providers(db):
    from app.repositories import knowledge_base_repo

    org = await _org(db)
    connection = _connection(organization_id=org.id)
    db.add(connection)
    await db.flush()
    rows = [
        KnowledgeBase(
            id=uuid.uuid4(),
            name=provider,
            scope="org",
            organization_id=org.id,
            collection_name=f"c_{uuid.uuid4().hex[:12]}",
            embedding_model="my-embed",
            embedding_dim=1024,
            embedding_provider=provider,
            embedding_endpoint_id=connection.id,
        )
        for provider in ("openai_compatible", "openrouter", "ollama")
    ]
    db.add_all(rows)
    await db.flush()
    affected = await knowledge_base_repo.list_by_endpoint(
        db, connection.id, provider=connection.provider
    )
    assert [kb.id for kb in affected] == [rows[0].id]
    await knowledge_base_repo.update(db, db_kb=rows[0], clear_embedding_endpoint=True)
    assert rows[0].embedding_endpoint_id is None
    assert (
        await knowledge_base_repo.list_by_endpoint(db, connection.id, provider=connection.provider)
        == []
    )


@pytest.mark.security
async def test_unnaming_a_transcription_server_keeps_each_organizations_pair(db):
    """What a moved server leaves behind: the pair, waiting for a server to be chosen."""
    org, bystander = await _org(db), await _org(db)
    server = _connection(organization_id=None)
    server.kind = "speech"
    db.add(server)
    await db.flush()
    org.speech_to_text_provider = "openai_compatible"
    org.speech_to_text_model = "whisper-large-v3"
    org.speech_to_text_service_id = server.id
    await db.flush()

    unnamed = await organization_repo.forget_speech_server(db, server.id)

    assert unnamed == [org.id]
    await db.refresh(org)
    assert org.speech_to_text_service_id is None
    assert (org.speech_to_text_provider, org.speech_to_text_model) == (
        "openai_compatible",
        "whisper-large-v3",
    )
    await db.refresh(bystander)
    assert bystander.speech_to_text_service_id is None
