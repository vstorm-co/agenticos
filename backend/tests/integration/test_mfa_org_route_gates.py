"""Organization MFA applies to personal-session routes before protected reads or writes."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, assert_never
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import AsyncClient
from httpx import Response as HttpResponse
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.responses import Response

from app.api.deps import get_db_session
from app.api.routes.v1 import organizations as organization_routes
from app.core.config import settings
from app.core.memory_keys import person_owner_key
from app.core.security import create_access_token, create_refresh_token
from app.db.models.agent import Agent
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_share import ConversationShare
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.memory import AgentMemoryFile
from app.db.models.message_rating import MessageRating
from app.db.models.organization import Invitation, Organization, OrganizationMember, OrgRole
from app.db.models.personal_context import PersonalContextCache
from app.db.models.session import Session
from app.db.models.user import User
from app.db.models.virtual_table import VirtualTableRecordHistory
from app.main import app
from app.schemas.mfa import MfaMethod
from app.services.session import SessionService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

Operation = Literal[
    "directory-read", "directory-create", "directory-delete", "leave", "transfer", "avatar-read"
]


@dataclass(frozen=True)
class PolicyWorld:
    client: AsyncClient
    sessions: async_sessionmaker[AsyncSession]
    required: UUID
    optional: UUID
    owner: UUID
    member: UUID
    mapping: UUID
    conversation: UUID
    share: UUID
    owner_plain: str = field(repr=False)
    owner_proof: str = field(repr=False)
    member_plain: str = field(repr=False)
    member_proof: str = field(repr=False)
    outsider: str = field(repr=False)
    image_read: AsyncMock


async def _token(db: AsyncSession, user: User, method: MfaMethod | None = None) -> str:
    session = await SessionService(db).create_session(
        user_id=user.id,
        refresh_token=create_refresh_token(
            str(user.id), credential_version=user.credential_version
        ),
        mfa_method=method,
        signed_in=True,
    )
    return create_access_token(str(user.id), sid=str(session.id))


@pytest.fixture
async def world(
    engine: AsyncEngine, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[PolicyWorld]:
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def request_db() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as db:
            yield db

    app.dependency_overrides[get_db_session] = request_db
    image_read = AsyncMock(return_value=Response(b"synthetic-image", media_type="image/png"))
    monkeypatch.setattr(organization_routes, "stored_image_response", image_read)
    async with sessions.begin() as db:
        owner = User(email="owner-policy@example.test", hashed_password="test-hash", is_active=True)
        member = User(
            email="member-policy@example.test", hashed_password="test-hash", is_active=True
        )
        outsider = User(
            email="outside-policy@example.test", hashed_password="test-hash", is_active=True
        )
        db.add_all([owner, member, outsider])
        await db.flush()
        required = Organization(
            name="Protected",
            slug="protected",
            created_by_user_id=owner.id,
            require_mfa=True,
            avatar_url="synthetic/avatar.png",
        )
        optional = Organization(name="Optional", slug="optional", created_by_user_id=owner.id)
        db.add_all([required, optional])
        await db.flush()
        db.add_all(
            [
                OrganizationMember(
                    organization_id=required.id, user_id=owner.id, role=OrgRole.OWNER
                ),
                OrganizationMember(
                    organization_id=required.id, user_id=member.id, role=OrgRole.MEMBER
                ),
                OrganizationMember(
                    organization_id=optional.id, user_id=owner.id, role=OrgRole.OWNER
                ),
                OrganizationMember(
                    organization_id=optional.id, user_id=outsider.id, role=OrgRole.MEMBER
                ),
            ]
        )
        mapping = DirectoryGroupMapping(
            organization_id=required.id, external_group="existing", role="member"
        )
        db.add(mapping)
        conversation = Conversation(
            user_id=owner.id, organization_id=required.id, title="Protected thread"
        )
        db.add(conversation)
        await db.flush()
        share = ConversationShare(
            conversation_id=conversation.id,
            shared_by=owner.id,
            shared_with=member.id,
            permission="view",
        )
        db.add(share)
        await db.flush()
        answer = PolicyWorld(
            client,
            sessions,
            required.id,
            optional.id,
            owner.id,
            member.id,
            mapping.id,
            conversation.id,
            share.id,
            await _token(db, owner),
            await _token(db, owner, "totp"),
            await _token(db, member),
            await _token(db, member, "oidc"),
            await _token(db, outsider),
            image_read,
        )
    try:
        yield answer
    finally:
        app.dependency_overrides.pop(get_db_session, None)


def _headers(world: PolicyWorld, token: str) -> dict[str, str]:
    # The path's policy wins even if a different, optional organization is selected.
    return {"Authorization": f"Bearer {token}", "X-Organization-Id": str(world.optional)}


async def _request(world: PolicyWorld, operation: Operation, token: str) -> HttpResponse:
    base = f"{settings.API_V1_STR}/orgs/{world.required}"
    headers = _headers(world, token)
    match operation:
        case "directory-read":
            return await world.client.get(f"{base}/directory-mappings", headers=headers)
        case "directory-create":
            return await world.client.post(
                f"{base}/directory-mappings",
                headers=headers,
                json={"external_group": "new-group", "role": "member"},
            )
        case "directory-delete":
            return await world.client.delete(
                f"{base}/directory-mappings/{world.mapping}", headers=headers
            )
        case "leave":
            return await world.client.post(f"{base}/leave", headers=headers)
        case "transfer":
            return await world.client.post(
                f"{base}/transfer-ownership",
                headers=headers,
                json={"new_owner_user_id": str(world.member)},
            )
        case "avatar-read":
            return await world.client.get(f"{base}/avatar", headers=headers)
        case _:
            assert_never(operation)


async def _authority(world: PolicyWorld) -> tuple[dict[UUID, str], set[UUID]]:
    async with world.sessions() as db:
        members = dict(
            (
                await db.execute(
                    select(OrganizationMember.user_id, OrganizationMember.role).where(
                        OrganizationMember.organization_id == world.required
                    )
                )
            ).all()
        )
        mappings = set(
            (
                await db.execute(
                    select(DirectoryGroupMapping.id).where(
                        DirectoryGroupMapping.organization_id == world.required
                    )
                )
            ).scalars()
        )
        return members, mappings


async def test_verified_factor_still_requires_recent_proof_for_ownership_transfer(
    world: PolicyWorld,
) -> None:
    before = await _authority(world)
    async with world.sessions.begin() as db:
        await db.execute(
            update(Session)
            .where(Session.user_id == world.owner)
            .values(authenticated_at=datetime.now(UTC) - timedelta(minutes=11))
        )
    refused = await _request(world, "transfer", world.owner_proof)
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "STEP_UP_REQUIRED"
    assert await _authority(world) == before


@pytest.mark.parametrize(
    "operation",
    ["directory-read", "directory-create", "directory-delete", "leave", "transfer", "avatar-read"],
)
async def test_unverified_personal_org_route_refuses_before_read_or_mutation(
    world: PolicyWorld, operation: Operation
) -> None:
    plain = world.member_plain if operation == "leave" else world.owner_plain
    proof = world.member_proof if operation == "leave" else world.owner_proof
    before = await _authority(world)
    refused = await _request(world, operation, plain)
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "MFA_REQUIRED"
    assert refused.json()["error"]["details"] == {
        "scope": "organization",
        "org_id": str(world.required),
    }
    assert await _authority(world) == before
    world.image_read.assert_not_awaited()

    permitted = await _request(world, operation, proof)
    expected = {
        "directory-read": 200,
        "directory-create": 201,
        "directory-delete": 204,
        "leave": 204,
        "transfer": 204,
        "avatar-read": 200,
    }[operation]
    assert permitted.status_code == expected, permitted.text
    members, mappings = await _authority(world)
    match operation:
        case "directory-read":
            assert permitted.json()["items"][0]["id"] == str(world.mapping)
        case "directory-create":
            assert len(mappings) == 2
        case "directory-delete":
            assert mappings == set()
        case "leave":
            assert world.member not in members
        case "transfer":
            assert members == {world.owner: "admin", world.member: "owner"}
        case "avatar-read":
            assert permitted.content == b"synthetic-image"
            world.image_read.assert_awaited_once()


async def test_org_mfa_gate_keeps_optional_access_tenant_concealment_and_role_checks(
    world: PolicyWorld,
) -> None:
    optional = await world.client.get(
        f"{settings.API_V1_STR}/orgs/{world.optional}/directory-mappings",
        headers=_headers(world, world.owner_plain),
    )
    assert optional.status_code == 200 and optional.json()["items"] == []
    outside = await _request(world, "directory-read", world.outsider)
    assert outside.status_code == 404
    refused_role = await _request(world, "directory-create", world.member_proof)
    assert (
        refused_role.status_code == 403 and refused_role.json()["error"]["code"] != "MFA_REQUIRED"
    )
    owner_leave = await _request(world, "leave", world.owner_proof)
    assert owner_leave.status_code == 400
    assert await _authority(world) == (
        {world.owner: "owner", world.member: "member"},
        {world.mapping},
    )


ShareOperation = Literal["create", "list", "revoke"]


async def _share_request(world: PolicyWorld, operation: ShareOperation, token: str) -> HttpResponse:
    path = f"{settings.API_V1_STR}/conversations/{world.conversation}/shares"
    headers = _headers(world, token)
    match operation:
        case "create":
            return await world.client.post(path, headers=headers, json={"generate_link": True})
        case "list":
            return await world.client.get(path, headers=headers)
        case "revoke":
            return await world.client.delete(f"{path}/{world.share}", headers=headers)
        case _:
            assert_never(operation)


async def _share_ids(world: PolicyWorld) -> set[UUID]:
    async with world.sessions() as db:
        return set(
            (
                await db.execute(
                    select(ConversationShare.id).where(
                        ConversationShare.conversation_id == world.conversation
                    )
                )
            ).scalars()
        )


@pytest.mark.parametrize("operation", ["create", "list", "revoke"])
async def test_conversation_share_checks_its_own_org_policy_before_exposing_or_changing_access(
    world: PolicyWorld, operation: ShareOperation
) -> None:
    refused = await _share_request(world, operation, world.owner_plain)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "MFA_REQUIRED"
    assert refused.json()["error"]["details"] == {
        "scope": "organization",
        "org_id": str(world.required),
    }
    assert await _share_ids(world) == {world.share}
    allowed = await _share_request(world, operation, world.owner_proof)
    assert allowed.status_code == {"create": 201, "list": 200, "revoke": 204}[operation]
    if operation == "create":
        assert len(await _share_ids(world)) == 2
        # Explicitly published token links retain their anonymous read contract.
        public = await world.client.get(
            f"{settings.API_V1_STR}/conversations/shared/{allowed.json()['share_token']}"
        )
        assert public.status_code == 200
        assert public.json()["conversation"]["id"] == str(world.conversation)
    elif operation == "list":
        assert [row["id"] for row in allowed.json()["items"]] == [str(world.share)]
    else:
        assert await _share_ids(world) == set()


async def test_share_identity_checks_precede_policy_and_verified_recipient_can_revoke(
    world: PolicyWorld,
) -> None:
    for operation in ("create", "list", "revoke"):
        refused = await _share_request(world, operation, world.outsider)
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] != "MFA_REQUIRED"
    assert await _share_ids(world) == {world.share}
    denied_recipient = await _share_request(world, "revoke", world.member_plain)
    assert denied_recipient.status_code == 403
    assert denied_recipient.json()["error"]["code"] == "MFA_REQUIRED"
    accepted = await _share_request(world, "revoke", world.member_proof)
    assert accepted.status_code == 204
    assert await _share_ids(world) == set()


@pytest.mark.parametrize("organization", ["required", "optional"])
async def test_administrator_token_revocation_obeys_actual_invitation_policy(
    world: PolicyWorld, organization: str
) -> None:
    org_id = world.required if organization == "required" else world.optional
    token = "synthetic-admin-revocation"
    async with world.sessions.begin() as db:
        invite = Invitation(
            organization_id=org_id,
            email="outside-policy@example.test",
            token=token,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        db.add(invite)
        await db.flush()
        invite_id = invite.id
    url = f"{settings.API_V1_STR}/invitations/{token}"
    response = await world.client.delete(url, headers=_headers(world, world.owner_plain))
    if organization == "required":
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "MFA_REQUIRED"
        async with world.sessions() as db:
            row = await db.get(Invitation, invite_id)
            assert row is not None and row.status == "pending"
        response = await world.client.delete(url, headers=_headers(world, world.owner_proof))
    assert response.status_code == 204
    async with world.sessions() as db:
        row = await db.get(Invitation, invite_id)
        assert row is not None and row.status == "revoked"


async def test_invitee_can_decline_protected_organization_without_membership_or_mfa(
    world: PolicyWorld,
) -> None:
    token = "synthetic-own-decline"
    async with world.sessions.begin() as db:
        db.add(
            Invitation(
                organization_id=world.required,
                email="outside-policy@example.test",
                token=token,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    response = await world.client.delete(
        f"{settings.API_V1_STR}/invitations/{token}", headers=_headers(world, world.outsider)
    )
    assert response.status_code == 204
    async with world.sessions() as db:
        invite = await db.scalar(select(Invitation).where(Invitation.token == token))
        assert invite is not None and invite.status == "revoked"


@pytest.mark.parametrize(
    "content",
    ["conversation", "memory", "work-context", "rating", "task-schema", "membership-starters"],
)
async def test_self_export_refuses_entire_protected_content_until_session_proof(
    world: PolicyWorld, content: str
) -> None:
    async with world.sessions.begin() as db:
        if content != "conversation":
            await db.execute(delete(Conversation).where(Conversation.id == world.conversation))
        if content == "memory":
            agent = Agent(
                organization_id=world.required,
                owner_user_id=world.owner,
                slug="memory-owner",
                name="Memory owner",
            )
            db.add(agent)
            await db.flush()
            db.add(
                AgentMemoryFile(
                    organization_id=world.required,
                    agent_id=agent.id,
                    owner_key=person_owner_key(world.owner),
                    name="protected",
                    content="Private memory",
                )
            )
        elif content == "task-schema":
            from app.schemas.task import TaskCreate
            from app.services.authz import PrincipalService
            from app.services.tasks import TaskService

            ctx = await PrincipalService(db).for_member(
                organization_id=world.required, user_id=world.owner
            )
            assert ctx is not None
            task = await TaskService(db).create(ctx, TaskCreate(title="Private task"))
            # Schema snapshots lack organization_id. Leave the real board and
            # record intact, but make the schema the first exported task content.
            await db.execute(
                delete(VirtualTableRecordHistory).where(
                    VirtualTableRecordHistory.table_id == task.table_id
                )
            )
        elif content == "membership-starters":
            membership = await db.scalar(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == world.required,
                    OrganizationMember.user_id == world.owner,
                )
            )
            assert membership is not None
            membership.personal_starters = ["Private starter"]
        elif content == "work-context":
            db.add(
                PersonalContextCache(
                    organization_id=world.required,
                    user_id=world.owner,
                    source_key="profile",
                    payload={"summary": "Private work context"},
                )
            )
        elif content == "rating":
            other = Conversation(
                user_id=world.member,
                organization_id=world.required,
                title="Not the exporter's conversation",
            )
            db.add(other)
            await db.flush()
            message = Message(
                conversation_id=other.id, role="assistant", content="Private answer", ordinal=0
            )
            db.add(message)
            await db.flush()
            db.add(
                MessageRating(
                    message_id=message.id, user_id=world.owner, rating=1, comment="Private feedback"
                )
            )
    url = f"{settings.API_V1_STR}/me/data/export"
    refused = await world.client.get(url, headers=_headers(world, world.owner_plain))
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "MFA_REQUIRED"
    assert "Private" not in refused.text
    async with world.sessions() as db:
        assert (
            await db.scalar(
                select(AppAdminAuditLog.id).where(
                    AppAdminAuditLog.action == "personal_data.exported"
                )
            )
            is None
        )
    allowed = await world.client.get(url, headers=_headers(world, world.owner_proof))
    assert allowed.status_code == 200
    field = {
        "conversation": "conversations",
        "memory": "memory",
        "work-context": "personal_work_context",
        "rating": "ratings",
        "task-schema": "private_task_schemas",
        "membership-starters": "memberships",
    }[content]
    if content == "membership-starters":
        assert any(row["personal_starters"] == ["Private starter"] for row in allowed.json()[field])
    else:
        assert len(allowed.json()[field]) == 1
    if content == "rating":
        assert allowed.json()["conversations"] == []
        assert allowed.json()["ratings"][0]["comment"] == "Private feedback"


@pytest.mark.parametrize("optional_content", [False, True])
async def test_personal_export_does_not_require_mfa_for_membership_alone(
    world: PolicyWorld, optional_content: bool
) -> None:
    async with world.sessions.begin() as db:
        await db.execute(delete(Conversation).where(Conversation.id == world.conversation))
        if optional_content:
            db.add(
                Conversation(
                    user_id=world.owner, organization_id=world.optional, title="Optional thread"
                )
            )
    result = await world.client.get(
        f"{settings.API_V1_STR}/me/data/export", headers=_headers(world, world.owner_plain)
    )
    assert result.status_code == 200
    assert len(result.json()["memberships"]) == 2
    assert len(result.json()["conversations"]) == int(optional_content)
    assert result.json()["profile"]["id"] == str(world.owner)


async def test_clearing_starters_after_selection_cannot_unprotect_exported_words(
    world: PolicyWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories import personal_data_repo

    async with world.sessions.begin() as db:
        await db.execute(delete(Conversation).where(Conversation.id == world.conversation))
        member = await db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == world.required,
                OrganizationMember.user_id == world.owner,
            )
        )
        assert member is not None
        member.personal_starters = ["Private selected starter"]
        membership_id = member.id
    original = personal_data_repo.organizations_for_memberships
    captured: list[UUID] = []

    async def clear_before_provenance(
        db: AsyncSession, membership_ids: list[UUID]
    ) -> dict[UUID, UUID]:
        captured.extend(membership_ids)
        async with world.sessions.begin() as other:
            member = await other.get(OrganizationMember, membership_id)
            assert member is not None
            member.personal_starters = []
        return await original(db, membership_ids)

    monkeypatch.setattr(
        personal_data_repo, "organizations_for_memberships", clear_before_provenance
    )
    response = await world.client.get(
        f"{settings.API_V1_STR}/me/data/export", headers=_headers(world, world.owner_plain)
    )
    assert captured == [membership_id]
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MFA_REQUIRED"
    assert "Private selected starter" not in response.text
    async with world.sessions() as db:
        member = await db.get(OrganizationMember, membership_id)
        assert member is not None and member.personal_starters == []
        assert (
            await db.scalar(
                select(AppAdminAuditLog.id).where(
                    AppAdminAuditLog.action == "personal_data.exported"
                )
            )
            is None
        )
