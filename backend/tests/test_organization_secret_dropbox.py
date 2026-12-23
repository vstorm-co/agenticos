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
from app.core.permissions import OrgRoleName
from app.core.secret_kinds import (
    ApiKeySecret,
    DropboxAppSecret,
    SecretKind,
    seal_secret,
    unseal_kind,
)
from app.core.vault import VaultScope
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.dropbox_oauth import DropboxOAuth, PreviousAuthorization
from app.services.organization_secret import OrganizationSecretService
from app.worker.jobs import RETIRE_DROPBOX_GRANT, RetireDropboxGrant
from tests.dropbox_fake import (
    APP_KEY,
    APP_SECRET,
    REFRESH_TOKEN,
    DropboxAccount,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_REPO = "app.services.organization_secret.organization_secret_repo"


@pytest.fixture(autouse=True)
def queued() -> Iterator[AsyncMock]:
    with patch("app.services.organization_secret.enqueue", new=AsyncMock()) as enqueue:
        yield enqueue


def _queued_payload(queued: AsyncMock, ctx: Principal) -> RetireDropboxGrant:
    assert queued.await_count == 1
    task, payload = queued.call_args.args[1:3]
    assert task is RETIRE_DROPBOX_GRANT
    assert isinstance(payload, RetireDropboxGrant)
    assert payload.organization_id == ctx.organization_id
    return payload


def _opened(payload: RetireDropboxGrant, ctx: Principal) -> DropboxAppSecret:
    return unseal_kind(
        payload.sealed,
        model=DropboxAppSecret,
        scope=VaultScope.organization(ctx.organization_id),
        key_version=payload.key_version,
    )


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _db() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


def _value(token: str = REFRESH_TOKEN) -> DropboxAppSecret:
    return DropboxAppSecret(
        app_key=APP_KEY, app_secret=SecretStr(APP_SECRET), refresh_token=SecretStr(token)
    )


def _row(ctx: Principal, value: DropboxAppSecret | ApiKeySecret) -> MagicMock:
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

    async def do_lock(*_: object, **__: object) -> MagicMock:
        order.append("lock")
        return row

    with (
        patch(f"{_REPO}.get_for_rotation", new=AsyncMock(side_effect=do_lock)),
        patch(f"{_REPO}.get", new=AsyncMock(return_value=row)),
        patch(f"{_REPO}.list_by_kind", new=AsyncMock(return_value=[row, *(others or [])])),
        patch(f"{_REPO}.update", new=update),
        patch(f"{_REPO}.delete", new=delete),
        patch("app.services.organization_secret.record_audit", new=audit),
    ):
        yield _Spies(order, audit, update, delete)


async def test_update_keeps_returning_the_secret_alone() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row):
        secret = await _service(DropboxAccount()).update(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert secret is row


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


async def test_a_rotation_locks_the_credential_before_it_reads_the_earlier_grant() -> None:
    """Two rotations of one credential must not both start from the same earlier grant."""
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row) as spies:
        await _service(DropboxAccount()).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert spies.order[:2] == ["lock", "update"]


async def test_a_rename_takes_no_lock() -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row) as spies, patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)):
        await _service(DropboxAccount()).update_reporting(ctx, row.id, name="Renamed")

    assert "lock" not in spies.order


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


# -- the credential readers ------------------------------------------------------


async def test_the_connector_reader_opens_the_requested_organizations_credential() -> None:
    ctx = _ctx()
    credential = _value()
    row = _row(ctx, credential)
    db = _db()
    with patch(f"{_REPO}.get", new=AsyncMock(return_value=row)) as get:
        opened = await OrganizationSecretService(db).connector_credential(
            ctx, row.id, kind=SecretKind.DROPBOX_APP
        )

    get.assert_awaited_once_with(db, row.id, organization_id=ctx.organization_id)
    assert opened == credential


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
    viewer = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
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


def _broken(ctx: Principal) -> MagicMock:
    row = _row(ctx, _value())
    row.sealed_secret = "not-a-sealed-value"
    return row


async def test_a_credential_that_cannot_be_opened_can_still_be_deleted(
    queued: AsyncMock,
) -> None:
    ctx = _ctx()
    row = _broken(ctx)
    account = DropboxAccount()
    with _store(row) as spies:
        await _service(account).delete(ctx, row.id)

    assert account.requests == []
    assert spies.order == ["delete", "audit"]
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "revoking"
    assert queued.call_count == 1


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


# -- the earlier grant is queued in the request's transaction, never revoked inline --


async def test_a_rotation_asks_dropbox_nothing_and_queues_the_old_grant(
    queued: AsyncMock,
) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount(other_refresh_tokens={"another-" + REFRESH_TOKEN})
    service = _service(account)

    async def mutating_update(*_: object, **kwargs: dict[str, object]) -> MagicMock:
        # The real repository writes the new envelope onto the very row that was read.
        for field, value in kwargs["update_data"].items():  # type: ignore[attr-defined]
            setattr(row, field, value)
        return row

    with _store(row) as spies:
        spies.update.side_effect = mutating_update
        outcome = await service.update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert outcome.previous_authorization is PreviousAuthorization.REVOKING
    assert account.requests == []
    assert queued.call_args.args[0] is service.db
    payload = _queued_payload(queued, ctx)
    assert (payload.reason, payload.secret_id, payload.name) == ("replaced", row.id, "Dropbox")
    assert _opened(payload, ctx).refresh_token.get_secret_value() == REFRESH_TOKEN
    assert spies.audit.call_args.kwargs["details"]["previous_authorization"] == "revoking"


async def test_a_deletion_asks_dropbox_nothing_and_queues_the_grant(queued: AsyncMock) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    account = DropboxAccount()
    service = _service(account)
    with _store(row) as spies:
        await service.delete(ctx, row.id)

    assert account.requests == []
    payload = _queued_payload(queued, ctx)
    assert (payload.reason, payload.secret_id, payload.member_id) == ("deleted", row.id, None)
    assert _opened(payload, ctx).refresh_token.get_secret_value() == REFRESH_TOKEN
    assert spies.audit.call_args.kwargs["details"] == {
        "name": row.name,
        "kind": "dropbox_app",
        "previous_authorization": "revoking",
    }


async def test_a_failing_audit_leaves_the_job_only_in_the_requests_own_transaction(
    queued: AsyncMock,
) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    service = _service(DropboxAccount())
    with _store(row) as spies:
        spies.audit.side_effect = RuntimeError("audit down")
        with pytest.raises(RuntimeError):
            await service.update_reporting(ctx, row.id, value=_value("another-" + REFRESH_TOKEN))

    assert queued.await_count == 1
    assert queued.call_args.args[0] is service.db


async def test_a_token_another_secret_holds_queues_nothing(queued: AsyncMock) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row, [_row(ctx, _value())]):
        outcome = await _service(DropboxAccount()).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    assert outcome.previous_authorization is PreviousAuthorization.KEPT
    queued.assert_not_awaited()


async def test_an_unchanged_token_and_a_rename_queue_nothing(queued: AsyncMock) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row):
        await _service(DropboxAccount()).update_reporting(ctx, row.id, value=_value())
    queued.assert_not_awaited()


async def test_a_refusal_queues_nothing(queued: AsyncMock) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with (
        _store(row),
        patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=MagicMock())),
        pytest.raises(AlreadyExistsError),
    ):
        await _service(DropboxAccount()).update_reporting(
            ctx, row.id, name="Taken", value=_value("another-" + REFRESH_TOKEN)
        )
    queued.assert_not_awaited()


async def test_no_token_or_ciphertext_reaches_the_audit_entry_or_the_payload_repr(
    queued: AsyncMock,
) -> None:
    ctx = _ctx()
    row = _row(ctx, _value())
    with _store(row) as spies:
        await _service(DropboxAccount()).update_reporting(
            ctx, row.id, value=_value("another-" + REFRESH_TOKEN)
        )

    payload = _queued_payload(queued, ctx)
    assert payload.sealed not in repr(payload) + str(spies.audit.call_args)
    assert REFRESH_TOKEN not in repr(payload) + str(spies.audit.call_args)
