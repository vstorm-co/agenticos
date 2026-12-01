"""Private profile keys and cleanup receipts against PostgreSQL and the real Vault."""

import importlib.util
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.vault import VaultScope, seal
from app.db.base import Base
from app.db.models.agent import Agent
from app.db.models.browser_profile import BrowserProfile
from app.db.models.conversation import Conversation
from app.db.models.sandbox_connection import SandboxConnection
from app.repositories import browser_profile as repository
from app.services.browser_profile import ProfileState, state
from tests.integration.test_browser_sign_ins import _organization, _person

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def profile(db: AsyncSession) -> BrowserProfile:
    user = await _person(db)
    org = await _organization(db, user)
    connection = SandboxConnection(
        organization_id=org.id, name="profile-test", kind="sandboxd", base_url="http://sandbox:8080"
    )
    agent = Agent(organization_id=org.id, name="Browser", slug=uuid4().hex)
    conversation = Conversation(organization_id=org.id, user_id=user.id)
    db.add_all([connection, agent, conversation])
    await db.flush()
    identity = uuid4()
    payload = ProfileState(
        profile_id=identity,
        organization_id=org.id,
        user_id=user.id,
        connection_id=connection.id,
        logical_key="a" * 64,
        session_id=f"browser-{identity.hex}",
        profile_key="k" * 43 + "=",
        service_url="http://sandbox:8080",
        credential="private-service-token",
    )
    sealed = seal(payload.model_dump_json(), scope=VaultScope.user(user.id))
    row = BrowserProfile(
        id=identity,
        organization_id=org.id,
        user_id=user.id,
        connection_id=connection.id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        vault_organization_id=org.id,
        vault_user_id=user.id,
        scope="conversation",
        logical_key=payload.logical_key,
        sealed_state=sealed.ciphertext,
        secret_key_version=sealed.key_version,
        invalidated=False,
    )
    await repository.add(db, row)
    return row


async def test_active_key_is_unique_but_revocation_allows_new_generation(db, profile):
    values = {
        column.name: getattr(profile, column.name)
        for column in BrowserProfile.__table__.columns
        if column.name not in ("id", "created_at", "updated_at")
    }
    async with db.begin_nested():
        db.add(BrowserProfile(id=uuid4(), **values))
        with pytest.raises(IntegrityError):
            await db.flush()
    await repository.invalidate_person(
        db, organization_id=profile.organization_id, user_id=profile.user_id
    )
    second = BrowserProfile(id=uuid4(), **values)
    db.add(second)
    await db.flush()
    assert second.id != profile.id


async def test_actual_queries_refuse_cross_person_and_tenant(db, profile):
    assert (
        await repository.get(db, profile.id, organization_id=uuid4(), user_id=profile.user_id)
        is None
    )
    assert (
        await repository.get(
            db, profile.id, organization_id=profile.organization_id, user_id=uuid4()
        )
        is None
    )
    assert (
        await repository.get(
            db, profile.id, organization_id=profile.organization_id, user_id=profile.user_id
        )
        is profile
    )
    assert (
        await repository.active(
            db,
            organization_id=profile.organization_id,
            user_id=profile.user_id,
            connection_id=profile.connection_id,
            logical_key=profile.logical_key,
        )
        is profile
    )


async def test_parent_deletion_keeps_encrypted_cleanup_receipt(db, profile):
    original = state(profile)
    await db.execute(delete(Conversation).where(Conversation.id == profile.conversation_id))
    await db.refresh(profile)
    assert profile.conversation_id is None
    assert state(profile) == original
    assert profile in await repository.cleanup_candidates(db)
    assert (
        await repository.get(
            db, profile.id, organization_id=profile.organization_id, user_id=profile.user_id
        )
        is None
    )
    await repository.delete(db, profile)


async def test_profile_scope_check_is_enforced_by_postgres(db, profile):
    async with db.begin_nested():
        profile.scope = "arbitrary"
        with pytest.raises(IntegrityError):
            await db.flush()


async def test_new_migration_roundtrip_matches_model_columns_indexes_and_checks(db: AsyncSession):
    path = Path(__file__).parents[2] / "alembic/versions/0387_private_browser_profiles.py"
    spec = importlib.util.spec_from_file_location("browser_profiles_migration", path)
    assert spec and spec.loader
    revision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(revision)
    connection = await db.connection()

    def exercise(sync):
        BrowserProfile.__table__.drop(sync)
        operations = Operations(
            MigrationContext.configure(sync, opts={"target_metadata": Base.metadata})
        )
        with patch.object(revision, "op", operations):
            revision.upgrade()
            actual = inspect(sync)
            assert {column["name"] for column in actual.get_columns("browser_profiles")} == set(
                BrowserProfile.__table__.columns.keys()
            )
            assert {index["name"] for index in actual.get_indexes("browser_profiles")} == {
                "browser_profiles_active_scope_idx"
            }
            assert {item["name"] for item in actual.get_check_constraints("browser_profiles")} == {
                "browser_profiles_scope_check",
                "browser_profiles_vault_organization_check",
                "browser_profiles_vault_user_check",
            }
            drift_context = MigrationContext.configure(
                sync,
                opts={
                    "target_metadata": Base.metadata,
                    "include_object": lambda _object, name, kind, _reflected, _compared: (
                        kind != "table" or name == "browser_profiles"
                    ),
                    "compare_server_default": True,
                },
            )
            assert compare_metadata(drift_context, Base.metadata) == []
            revision.downgrade()
            assert not inspect(sync).has_table("browser_profiles")
            revision.upgrade()

    await connection.run_sync(exercise)


@pytest.mark.parametrize("column", ["vault_organization_id", "vault_user_id"])
async def test_crypto_owner_columns_cannot_disagree_with_live_parent(db, profile, column):
    async with db.begin_nested():
        setattr(profile, column, uuid4())
        with pytest.raises(IntegrityError):
            await db.flush()


async def test_user_profile_outlives_initial_conversation_but_agent_deletion_keeps_purge_receipt(
    db, profile
):
    conversation_id = profile.conversation_id
    profile.scope, profile.conversation_id = "user", None
    await db.flush()
    await db.execute(delete(Conversation).where(Conversation.id == conversation_id))
    assert (
        await repository.get(
            db, profile.id, organization_id=profile.organization_id, user_id=profile.user_id
        )
        is profile
    )
    await db.execute(delete(Agent).where(Agent.id == profile.agent_id))
    await db.refresh(profile)
    assert profile.agent_id is None
    assert state(profile).user_id == profile.vault_user_id
    assert profile in await repository.cleanup_candidates(db)
