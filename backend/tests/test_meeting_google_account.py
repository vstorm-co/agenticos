"""Administration, consent and vault boundaries for the Meet account."""

from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.browser_sign_ins import SignIn
from app.commands.vault_rotate import SEALED_TABLES
from app.core.exceptions import AuthorizationError, ConflictError
from app.core.permissions import AuthContext
from app.core.vault import VaultScope, unseal
from app.db.models.meeting import MeetingGoogleAccount
from app.repositories import meeting_repo
from app.services import browser_sign_in_session
from app.services.meetings import accounts
from app.services.meetings.accounts import MeetingAccountService, account_for_bot, save_account
from app.services.meetings.runner import _holds_sign_ins

pytestmark = [pytest.mark.anyio, pytest.mark.security]
ADMIN = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="admin")
ORG = ADMIN.organization_id
MEET = SignIn(
    site="meet.google.com",
    origin="https://meet.google.com",
    cookies=[{"domain": ".google.com", "value": "synthetic"}],
)


@pytest.mark.parametrize(
    "ctx",
    [
        replace(ADMIN, role="member"),
        replace(ADMIN, user_id=None),
        replace(ADMIN, api_key_id=uuid4()),
    ],
)
async def test_only_a_human_administrator_manages_the_account(ctx):
    service = MeetingAccountService(MagicMock(spec=AsyncSession))
    with pytest.raises(AuthorizationError):
        await service.status(ctx)
    with pytest.raises(AuthorizationError):
        await service.connect(ctx, holder="Ada")
    with pytest.raises(AuthorizationError):
        await service.disconnect(ctx, uuid4())


async def test_the_admin_must_still_hold_permission_when_confirming(monkeypatch):
    db = MagicMock(spec=AsyncSession)

    @asynccontextmanager
    async def session():
        yield db

    actor = AsyncMock(side_effect=[None, replace(ADMIN, role="member"), ADMIN])
    add = AsyncMock(return_value=True)
    begin = AsyncMock(
        return_value=browser_sign_in_session.SignInSession("sign-in-meet-42", "sign-in")
    )
    monkeypatch.setattr(meeting_repo, "google_account_id", AsyncMock(return_value=None))
    monkeypatch.setattr(meeting_repo, "add_google_account", add)
    monkeypatch.setattr(accounts, "get_db_context", session)
    monkeypatch.setattr(accounts, "member_context", actor)
    monkeypatch.setattr(browser_sign_in_session, "begin", begin)
    result = await MeetingAccountService(db).connect(ADMIN, holder="Ada")
    assert result == begin.return_value
    assert begin.await_args is not None
    assert begin.await_args.args[1].startswith("https://accounts.google.com/")
    confirm = begin.await_args.kwargs["save_meeting_account"]
    assert not await confirm(MEET)
    assert not await confirm(MEET)
    add.assert_not_awaited()
    assert await confirm(MEET)
    actor.assert_awaited_with(db, organization_id=ORG, user_id=ADMIN.user_id)
    assert add.await_args is not None
    assert add.await_args.kwargs["organization_id"] == ORG


async def test_connect_never_overwrites_a_login_and_disconnect_checks_the_generation(monkeypatch):
    db = MagicMock(spec=AsyncSession)
    service = MeetingAccountService(db)
    account_id = uuid4()
    monkeypatch.setattr(meeting_repo, "google_account_id", AsyncMock(return_value=account_id))
    monkeypatch.setattr(browser_sign_in_session, "available", lambda: True)
    removed = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(meeting_repo, "disconnect_google_account", removed)
    assert (await service.status(ADMIN)).model_dump() == {
        "account_id": account_id,
        "can_connect": True,
    }
    with pytest.raises(ConflictError):
        await service.connect(ADMIN, holder="Ada")
    with pytest.raises(ConflictError):
        await service.disconnect(ADMIN, uuid4())
    await service.disconnect(ADMIN, account_id)
    removed.assert_awaited_with(db, organization_id=ORG, account_id=account_id)


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "http://meet.google.com"},
        {"site": "other.test"},
        {"cookies": []},
        {"cookies": [{"domain": "example.test"}]},
    ],
)
async def test_no_save_on_another_site_or_without_a_meet_login(monkeypatch, change):
    write = AsyncMock()
    monkeypatch.setattr(meeting_repo, "add_google_account", write)
    assert not await save_account(
        MagicMock(spec=AsyncSession), organization_id=ORG, sign_in=MEET.model_copy(update=change)
    )
    write.assert_not_awaited()


async def test_only_meet_state_is_sealed_for_the_organization_and_rotation(monkeypatch):
    db = MagicMock(spec=AsyncSession)
    account_id = uuid4()
    write = AsyncMock(return_value=True)
    monkeypatch.setattr(meeting_repo, "add_google_account", write)
    state = MEET.model_copy(
        update={
            "cookies": [*MEET.cookies, {"domain": "not-meet.test"}],
            "local_storage": {"other": "private"},
        }
    )
    assert await save_account(db, organization_id=ORG, sign_in=state)
    assert write.await_args is not None
    row = MeetingGoogleAccount(id=account_id, **write.await_args.kwargs)
    assert "synthetic" not in row.sealed_state
    assert repr(row) == f"<MeetingGoogleAccount(id={account_id}, organization_id={ORG})>"
    table = next(table for table in SEALED_TABLES if table.label == "meeting_google_accounts")
    assert table.scope(row) == VaultScope.organization(ORG)
    assert (
        SignIn.model_validate_json(
            unseal(row.sealed_state, scope=table.scope(row), key_version=row.secret_key_version)
        )
        == MEET
    )
    get = AsyncMock(return_value=row)
    monkeypatch.setattr(meeting_repo, "google_account", get)
    assert await account_for_bot(db, organization_id=ORG, account_id=account_id) == MEET.cookies
    get.assert_awaited_with(db, organization_id=ORG, account_id=account_id)
    assert await account_for_bot(db, organization_id=uuid4(), account_id=account_id) == []
    row.secret_key_version = 999999
    assert await account_for_bot(db, organization_id=ORG, account_id=account_id) == []
    get.return_value = None
    assert await account_for_bot(db, organization_id=ORG, account_id=account_id) == []


def test_only_operator_approved_hosts_may_run_the_account(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "BROWSER_CDP_ALLOWED_HOSTS", ["Sandbox.Ops.Example"])
    assert _holds_sign_ins("http://sandboxd:8080")
    assert _holds_sign_ins("https://sandbox.ops.example:8443")
    assert not _holds_sign_ins("https://other.example")
