"""What the Vault's Used by names for a key, read from the references Housekeeping counts.

What only Postgres can show: that each binding column and each document naming a
key by id comes back as the resource a person recognises, that a member's own
space comes back without a name, and that another organization's rows never do.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import AgentStatus, AgentVersion
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.sync_source import SyncSource
from app.repositories import secret_references_repo
from app.repositories.secret_references import SecretReferrer
from tests.integration.test_housekeeping import Tenant
from tests.integration.test_housekeeping_access import _paid_run, _secret

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


def _base(tenant: Tenant, secret: OrganizationSecret, *, scope: str = "org") -> KnowledgeBase:
    return KnowledgeBase(
        name="Handbook" if scope == "org" else "My notes",
        scope=scope,
        collection_name=f"kb_{uuid.uuid4().hex[:8]}",
        embedding_model="m",
        embedding_dim=3,
        embedding_provider="openrouter",
        organization_id=tenant.org.id,
        owner_user_id=tenant.owner.user_id,
        visibility="org" if scope == "org" else "private",
        embedding_secret_id=secret.id,
    )


async def _referrers(
    tenant: Tenant, *secrets: OrganizationSecret
) -> dict[uuid.UUID, set[SecretReferrer]]:
    found = await secret_references_repo.referrers(
        tenant.db, organization_id=tenant.org.id, secret_ids=[secret.id for secret in secrets]
    )
    return {secret_id: set(entries) for secret_id, entries in found.items()}


def test_every_reference_the_unreferenced_check_counts_has_a_name_in_used_by() -> None:
    """A binding or document added for Housekeeping must be named in the Vault too."""
    assert set(secret_references_repo.BINDINGS) == set(secret_references_repo.BINDING_REFERRERS)
    assert set(secret_references_repo.DOCUMENT_MODELS) <= set(
        secret_references_repo.DOCUMENT_REFERRERS
    )


class TestSecretReferrers:
    async def test_each_resource_naming_a_key_is_listed_once_by_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        secret = await _secret(tenant)
        bound = {"capabilities": [{"type": "web_search", "secret_id": str(secret.id)}]}
        agent = await tenant.agent(status=AgentStatus.PUBLISHED, published=True)
        agent.draft_spec = bound
        version = await db.get(AgentVersion, agent.current_version_id)
        assert version is not None
        version.spec = bound
        workflow = await tenant.workflow()
        workflow.draft_graph = {"nodes": [{"config": {"smtp_secret_id": str(secret.id)}}]}
        routine = await tenant.routine(
            await tenant.agent(), name="Morning digest", approved_sources={"key": str(secret.id)}
        )
        base = _base(tenant, secret)
        db.add(base)
        environment = AgentEnvironment(
            organization_id=tenant.org.id,
            agent_id=agent.id,
            name="staging",
            version_id=agent.current_version_id,
            logfire_token_secret_id=secret.id,
        )
        db.add(environment)
        tenant.org.speech_to_text_provider = "openai"
        tenant.org.speech_to_text_model = "whisper-1"
        tenant.org.speech_to_text_secret_id = secret.id
        await db.flush()

        found = await _referrers(tenant, secret)

        assert found[secret.id] == {
            SecretReferrer("agent", agent.id, agent.name),
            SecretReferrer("workflow", workflow.id, workflow.name),
            SecretReferrer("routine", routine.id, "Morning digest"),
            SecretReferrer("knowledge_base", base.id, "Handbook"),
            SecretReferrer(
                "agent_environment", environment.id, f"{agent.name} · staging", agent.id
            ),
            SecretReferrer("organization", tenant.org.id, tenant.org.name),
        }

    async def test_a_members_own_space_is_listed_by_kind_without_a_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        secret = await _secret(tenant)
        mine = _base(tenant, secret, scope="personal")
        db.add(mine)
        await db.flush()
        db.add(
            SyncSource(
                organization_id=tenant.org.id,
                knowledge_base_id=mine.id,
                name="My drive",
                connector_type="gdrive",
                config={},
                secret_id=secret.id,
            )
        )
        member = await tenant.person("member")
        for _ in range(2):
            await tenant.watch(member, approved_sources={"vault_key": str(secret.id)})

        found = await _referrers(tenant, secret)

        assert found[secret.id] == {
            SecretReferrer("knowledge_base"),
            SecretReferrer("sync_source"),
            SecretReferrer("watch"),
        }

    async def test_history_and_other_organizations_name_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        secret = await _secret(tenant)
        unused = await _secret(tenant)
        run = await _paid_run(db, tenant)
        run.secret_id = secret.id
        other = await Tenant(db).setup()
        stranger = await other.agent()
        stranger.draft_spec = {"capabilities": [{"secret_id": str(secret.id)}]}
        await db.flush()

        found = await _referrers(tenant, secret, unused)

        assert found == {secret.id: set(), unused.id: set()}

    async def test_no_secret_ids_asks_nothing(self, tenant: Tenant) -> None:
        assert await _referrers(tenant) == {}
