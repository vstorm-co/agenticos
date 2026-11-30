"""A Dropbox credential the vault replaces or deletes: the earlier authorization is revoked."""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import SecretStr

from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.core.secret_kinds import ApiKeySecret, DropboxAppSecret, SecretKind, seal_secret
from app.core.vault import VaultScope
from app.services.dropbox_oauth import DropboxOAuth, PreviousAuthorization
from app.services.organization_secret import OrganizationSecretService
from tests.dropbox_fake import (
    APP_KEY,
    APP_SECRET,
    REFRESH_TOKEN,
    DropboxAccount,
    server_error,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_REPO = "app.services.organization_secret.organization_secret_repo"


def _ctx() -> AuthContext:
    return AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=OrgRoleName.OWNER)


def _db() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


def _value(token: str = REFRESH_TOKEN) -> DropboxAppSecret:
    return DropboxAppSecret(
        app_key=APP_KEY, app_secret=SecretStr(APP_SECRET), refresh_token=SecretStr(token)
    )


def _row(ctx: AuthContext, value: DropboxAppSecret | ApiKeySecret) -> MagicMock:
    sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
    row = MagicMock()
    row.id = uuid.uuid4()
    row.organization_id = ctx.organization_id
    row.name = "Dropbox"
    row.kind = value.kind.value
    row.sealed_secret = sealed.ciphertext
    row.hint = sealed.hint
    row.key_version = sealed.key_version
    return row


def _service(account: DropboxAccount) -> OrganizationSecretService:
    return OrganizationSecretService(
        _db(), dropbox_oauth=lambda: DropboxOAuth(httpx.MockTransport(account.handler))
    )


def _revokes(account: DropboxAccount) -> int:
    return sum(1 for request in account.requests if request.url.path.endswith("token/revoke"))


class _Spies:
    def __init__(self, order: list[str], audit: AsyncMock, update: AsyncMock, delete: AsyncMock):
        self.order = order
        self.audit = audit
        self.update = update
        self.delete = delete


@contextmanager
def _store(row: MagicMock, others: list[MagicMock] | None = None) -> Iterator[_Spies]:
    order: list[str] = []

    async def do_update(*_: object, **__: object) -> MagicMock:
        order.append("update")
        return row

    async def do_delete(*_: object, **__: object) -> bool:
        order.append("delete")
        return True

    async def do_audit(*_: object, **__: object) -> MagicMock:
        order.append("audit")
        return MagicMock()

    update = AsyncMock(side_effect=do_update)
    delete = AsyncMock(side_effect=do_delete)
    audit = AsyncMock(side_effect=do_audit)
    with (
        patch(f"{_REPO}.get", new=AsyncMock(return_value=row)),
        patch(f"{_REPO}.list_by_kind", new=AsyncMock(return_value=[row, *(others or [])])),
        patch(f"{_REPO}.update", new=update),
        patch(f"{_REPO}.delete", new=delete),
        patch("app.services.organization_secret.record_audit", new=audit),
    ):
        yield _Spies(order, audit, update, delete)


async def test_a_rotation_revokes_the_earlier_lineage_before_it_writes() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row) as spies:
        outcome = await _service(account).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert outcome.previous_authorization is PreviousAuthorization.REVOKED
    assert _revokes(account) == 1
    assert spies.order == ["update", "audit"]
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "revoked"
    assert "another-" not in str(spies.update.call_args.kwargs["update_data"]["hint"])


async def test_update_keeps_returning_the_secret_alone() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row):
        secret = await _service(DropboxAccount()).update(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert secret is row


async def test_the_old_lineage_is_revoked_while_nothing_is_written_yet() -> None:
    """The outbound call must come before the write that takes the audit chain lock."""
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return account.handler(request)

    service = OrganizationSecretService(
        _db(), dropbox_oauth=lambda: DropboxOAuth(httpx.MockTransport(handler))
    )

    async def write_recorder(*_: object, **__: object) -> MagicMock:
        seen.append("WRITE")
        return row

    with _store(row) as spies:
        spies.update.side_effect = write_recorder
        await service.update(ctx, row.id, value=_value("another-" + REFRESH_TOKEN))

    assert seen[-2:] == ["/2/auth/token/revoke", "WRITE"]


async def test_a_rotation_keeping_the_refresh_token_asks_dropbox_for_nothing() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row) as spies:
        outcome = await _service(account).update_reporting(ctx, row.id, value=_value())

    assert outcome.previous_authorization is None
    assert account.requests == []
    assert "previous_authorization" not in spies.audit.call_args.kwargs["details"]
    assert spies.update.await_count == 1


async def test_a_rename_asks_dropbox_for_nothing() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row), patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)):
        outcome = await _service(account).update_reporting(ctx, row.id, name="Renamed")

    assert outcome.previous_authorization is None
    assert account.requests == []


async def test_a_replacement_dropbox_would_refuse_still_revokes_the_old_authorization() -> None:
    """Changing a credential to a wrong token must not leave the earlier access alive."""
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount()
    with _store(row) as spies:
        outcome = await _service(account).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert outcome.previous_authorization is PreviousAuthorization.REVOKED
    assert sum(r.url.path.endswith("token/revoke") for r in account.requests) == 1
    assert spies.update.await_count == 1
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "revoked"


async def test_a_token_another_secret_holds_is_kept_with_no_request() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    twin = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row, [twin]) as spies:
        outcome = await _service(account).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert outcome.previous_authorization is PreviousAuthorization.KEPT
    assert account.requests == []
    assert spies.update.await_count == 1


async def test_a_failing_revoke_never_blocks_the_rotation() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    account.queue("auth/token/revoke", server_error())
    with _store(row) as spies:
        outcome = await _service(account).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert outcome.previous_authorization is PreviousAuthorization.NOT_REVOKED
    assert spies.update.await_count == 1
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "not_revoked"


async def test_a_deletion_revokes_and_the_audit_entry_says_so() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row) as spies:
        await _service(account).delete(ctx, row.id)

    assert _revokes(account) == 1
    assert spies.order == ["delete", "audit"]
    assert spies.audit.call_args.kwargs["details"] == {
        "name": row.name,
        "kind": "dropbox_app",
        "previous_authorization": "revoked",
    }


async def test_a_deletion_is_stored_when_the_revoke_fails() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    account.queue("auth/token/revoke", server_error())
    with _store(row) as spies:
        await _service(account).delete(ctx, row.id)

    assert spies.delete.await_count == 1
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "not_revoked"


async def test_deleting_another_kind_asks_dropbox_for_nothing() -> None:
    ctx = _ctx()
    row = _row(ctx, ApiKeySecret(api_key="wx-key-0000"))
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row) as spies:
        await _service(account).delete(ctx, row.id)

    assert account.requests == []
    assert spies.audit.call_args.kwargs["details"] == {"name": row.name, "kind": row.kind}


async def test_a_refusal_comes_before_any_call_to_dropbox() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row) as spies:
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=MagicMock())),
            pytest.raises(AlreadyExistsError),
        ):
            await _service(account).update_reporting(
                ctx, row.id, name="Taken", value=_value("another-" + REFRESH_TOKEN)
            )
        with pytest.raises(BadRequestError):
            await _service(account).update_reporting(
                ctx, row.id, value=ApiKeySecret(api_key="wx-key-0000")
            )

    assert account.requests == []
    assert spies.update.await_count == 0


async def test_no_token_reaches_a_log_a_response_or_an_audit_entry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row) as spies, caplog.at_level(logging.DEBUG):
        outcome = await _service(account).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    everything = caplog.text + str(spies.audit.call_args) + repr(outcome.previous_authorization)
    assert REFRESH_TOKEN not in everything
    assert APP_SECRET not in everything
    assert "sl." not in everything
    assert SecretKind.DROPBOX_APP.value in str(spies.audit.call_args)


# -- the reader the authorization flow uses ---------------------------------------


async def test_the_authorization_reader_opens_a_dropbox_credential_the_caller_may_edit() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row):
        opened = await OrganizationSecretService(_db()).dropbox_app_for_authorization(ctx, row.id)

    assert opened.app_key == APP_KEY
    assert opened.refresh_token.get_secret_value() == REFRESH_TOKEN
    assert REFRESH_TOKEN not in repr(opened)


async def test_the_authorization_reader_refuses_another_kind() -> None:
    ctx = _ctx()
    row = _row(ctx, ApiKeySecret(api_key="wx-key-0000"))
    with _store(row), pytest.raises(BadRequestError) as refused:
        await OrganizationSecretService(_db()).dropbox_app_for_authorization(ctx, row.id)

    assert refused.value.message == "Dropbox is not a Dropbox app credential."


async def test_the_authorization_reader_reads_another_organizations_secret_as_missing() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with (
        patch(f"{_REPO}.get", new=AsyncMock(return_value=None)),
        pytest.raises(NotFoundError),
    ):
        await OrganizationSecretService(_db()).dropbox_app_for_authorization(ctx, row.id)


async def test_the_authorization_reader_reads_a_secret_the_caller_may_not_edit_as_missing() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    viewer = AuthContext(
        user_id=ctx.user_id, organization_id=ctx.organization_id, role=OrgRoleName.VIEWER
    )
    with _store(row), pytest.raises(NotFoundError):
        await OrganizationSecretService(_db()).dropbox_app_for_authorization(viewer, row.id)


async def test_a_taken_name_is_refused_as_create_would() -> None:
    ctx = _ctx()
    with (
        patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=MagicMock())),
        pytest.raises(AlreadyExistsError),
    ):
        await OrganizationSecretService(_db()).refuse_taken_name(ctx, "Dropbox")
    with patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)):
        await OrganizationSecretService(_db()).refuse_taken_name(ctx, "Free")


def _broken(ctx: AuthContext) -> MagicMock:
    row = _row(ctx, _value())
    row.sealed_secret = "not-a-sealed-value"
    return row


async def test_a_credential_that_cannot_be_opened_can_still_be_deleted() -> None:
    ctx = _ctx()
    row = _broken(ctx)
    account = DropboxAccount()
    with _store(row) as spies:
        await _service(account).delete(ctx, row.id)

    assert account.requests == []
    assert spies.order == ["delete", "audit"]
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "not_revoked"


async def test_a_sibling_that_cannot_be_opened_does_not_block_a_rotation() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    with _store(row, [_broken(ctx)]) as spies:
        outcome = await _service(account).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    # What it holds is unknown, so the earlier grant is left alone rather than revoked.
    assert outcome.previous_authorization is PreviousAuthorization.KEPT
    assert account.requests == []
    assert spies.update.await_count == 1
