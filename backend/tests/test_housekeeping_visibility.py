"""Who may act on a personal watch's or connection's suggestion: the person, in person."""

import uuid
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.mcp_connection import McpConnection
from app.db.models.watch import Watch
from app.services.housekeeping.visibility import actionable_ids

pytestmark = pytest.mark.anyio

MODULE = "app.services.housekeeping.visibility"
ORG = uuid.uuid4()
USER = uuid.uuid4()


def _ctx() -> AuthContext:
    return AuthContext(user_id=USER, organization_id=ORG, role=OrgRoleName.MEMBER)


def _key(*scopes: Perm) -> AuthContext:
    return replace(_ctx(), api_key_id=uuid.uuid4(), key_scopes=frozenset(scopes))


async def _actionable(ctx: AuthContext, *, impersonator: uuid.UUID | None = None) -> set[uuid.UUID]:
    watch = Watch(id=uuid.uuid4(), organization_id=ORG, user_id=USER)
    with (
        patch(f"{MODULE}.housekeeping_repo.resources", new=AsyncMock(return_value=[watch])),
        patch("app.services.personal_policy.current_impersonator", return_value=impersonator),
    ):
        found = await actionable_ids(MagicMock(), ctx, "watch", [watch.id])
    return found


@pytest.mark.parametrize(
    "ctx",
    [_ctx(), _key(Perm.AGENTS_RUN, Perm.PERSONAL_CONSENT)],
    ids=["session", "own-key-for-runs-and-consent"],
)
async def test_the_owner_acting_in_person_may_act_on_their_watch(ctx: AuthContext) -> None:
    assert len(await _actionable(ctx)) == 1


@pytest.mark.parametrize(
    "ctx",
    [_key(Perm.PERSONAL_CONSENT), _key(Perm.AGENTS_RUN), _key(Perm.AGENTS_VIEW)],
    ids=["key-not-for-runs", "key-without-consent", "unrelated-key"],
)
async def test_a_key_the_watch_pages_would_refuse_cannot_act_on_a_watch(ctx: AuthContext) -> None:
    assert await _actionable(ctx) == set()


async def test_an_impersonator_cannot_act_on_someone_elses_watch() -> None:
    assert await _actionable(_ctx(), impersonator=uuid.uuid4()) == set()


def _private_chat() -> AuthContext:
    return replace(
        _key(Perm.AGENTS_RUN),
        key_internal=True,
        source_conversation_id=uuid.uuid4(),
    )


async def _own_connection(ctx: AuthContext) -> set[uuid.UUID]:
    connection = McpConnection(id=uuid.uuid4(), scope="user", organization_id=None, user_id=USER)
    with (
        patch(f"{MODULE}.housekeeping_repo.resources", new=AsyncMock(return_value=[connection])),
        patch(f"{MODULE}._manageable_servers", new=AsyncMock(return_value=set())),
        patch(f"{MODULE}.current_impersonator", return_value=None),
    ):
        return await actionable_ids(MagicMock(), ctx, "mcp_connection", [connection.id])


@pytest.mark.parametrize(
    "ctx",
    [_ctx(), _private_chat(), _key(Perm.AGENTS_RUN, Perm.PERSONAL_CONSENT)],
    ids=["session", "own-private-chat", "own-key-for-consent"],
)
async def test_the_person_in_person_may_act_on_their_own_connection(ctx: AuthContext) -> None:
    assert len(await _own_connection(ctx)) == 1


@pytest.mark.parametrize(
    "ctx",
    [_key(Perm.AGENTS_RUN), replace(_key(Perm.AGENTS_RUN), key_internal=True)],
    ids=["external-key-for-runs", "agent-credential-outside-a-private-chat"],
)
async def test_a_key_without_the_persons_consent_cannot_act_on_their_connection(
    ctx: AuthContext,
) -> None:
    assert await _own_connection(ctx) == set()
