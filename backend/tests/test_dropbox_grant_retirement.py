"""The job that revokes a Dropbox grant AgenticOS stopped using, and the notice when it cannot."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.core.exceptions import BadRequestError, ExternalServiceError
from app.core.secret_kinds import DropboxAppSecret, seal_secret
from app.core.vault import VaultScope
from app.db.locks import LockScope
from app.services.dropbox_oauth import DropboxOAuth
from app.services.organization_secret import OrganizationSecretService
from app.worker import handlers, jobs
from app.worker.jobs import DropboxGrantRetired, RetireDropboxGrant
from app.worker.tasks import dropbox_tasks
from tests.dropbox_fake import (
    APP_KEY,
    APP_SECRET,
    REFRESH_TOKEN,
    DropboxAccount,
    invalid_client,
    server_error,
    throttled,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_REPO = "app.services.organization_secret.organization_secret_repo"
_SVC = "app.services.organization_secret"


@asynccontextmanager
async def _db() -> AsyncIterator[MagicMock]:
    yield MagicMock()


def _value(token: str = REFRESH_TOKEN) -> DropboxAppSecret:
    return DropboxAppSecret(
        app_key=APP_KEY, app_secret=SecretStr(APP_SECRET), refresh_token=SecretStr(token)
    )


def _job(
    org: uuid.UUID | None = None,
    *,
    token: str = REFRESH_TOKEN,
    reason: str = "replaced",
    sealed_org: uuid.UUID | None = None,
) -> RetireDropboxGrant:
    org = org or uuid.uuid4()
    sealed = seal_secret(_value(token), scope=VaultScope.organization(sealed_org or org))
    unclaimed = reason == "unclaimed"
    return RetireDropboxGrant(
        organization_id=org,
        sealed=sealed.ciphertext,
        key_version=sealed.key_version,
        reason=reason,  # type: ignore[arg-type]
        name="Dropbox",
        secret_id=None if unclaimed else uuid.uuid4(),
        member_id=uuid.uuid4() if unclaimed else None,
    )


def _service(account: DropboxAccount) -> OrganizationSecretService:
    return OrganizationSecretService(
        MagicMock(), dropbox_oauth=lambda: DropboxOAuth(httpx.MockTransport(account.handler))
    )


def _row(org: uuid.UUID, token: str) -> MagicMock:
    sealed = seal_secret(_value(token), scope=VaultScope.organization(org))
    row = MagicMock()
    row.id = uuid.uuid4()
    row.sealed_secret = sealed.ciphertext
    row.key_version = sealed.key_version
    return row


@pytest.fixture
def holders() -> Iterator[AsyncMock]:
    with (
        patch(f"{_REPO}.list_by_kind", new=AsyncMock(return_value=[])) as listing,
        patch(f"{_SVC}.hold_subject", new=AsyncMock()) as lock,
    ):
        listing.lock = lock  # type: ignore[attr-defined]
        yield listing


def _revokes(account: DropboxAccount) -> int:
    return sum(1 for r in account.requests if r.url.path.endswith("token/revoke"))


def test_an_unclaimed_job_needs_its_member_and_no_row_and_the_others_the_reverse() -> None:
    org = uuid.uuid4()
    base = {"organization_id": org, "sealed": "x", "key_version": 1, "name": "n"}
    with pytest.raises(ValidationError):
        RetireDropboxGrant(**base, reason="unclaimed")
    with pytest.raises(ValidationError):
        RetireDropboxGrant(
            **base, reason="unclaimed", member_id=uuid.uuid4(), secret_id=uuid.uuid4()
        )
    with pytest.raises(ValidationError):
        RetireDropboxGrant(**base, reason="replaced", member_id=uuid.uuid4())


def test_the_payload_repr_does_not_show_the_sealed_grant() -> None:
    job = _job()
    assert job.sealed not in repr(job)


async def test_another_organizations_scope_cannot_open_the_grant(holders: AsyncMock) -> None:
    account = DropboxAccount()
    job = _job(sealed_org=uuid.uuid4())
    with pytest.raises(BadRequestError):
        await _service(account).retire_dropbox_grant(job)
    assert account.requests == []


async def test_a_token_a_row_now_holds_is_kept_and_asks_nothing(holders: AsyncMock) -> None:
    job = _job()
    holders.return_value = [_row(job.organization_id, REFRESH_TOKEN)]
    account = DropboxAccount()

    result = await _service(account).retire_dropbox_grant(job)

    assert result == DropboxGrantRetired(status="kept")
    assert account.requests == []
    assert holders.call_args.kwargs["organization_id"] == job.organization_id


async def test_an_unopenable_row_counts_as_holding_the_token(holders: AsyncMock) -> None:
    job = _job()
    broken = _row(job.organization_id, REFRESH_TOKEN)
    broken.sealed_secret = "broken"
    holders.return_value = [broken]
    account = DropboxAccount()

    assert (await _service(account).retire_dropbox_grant(job)).status == "kept"
    assert account.requests == []


async def test_an_unheld_grant_is_revoked_once(holders: AsyncMock) -> None:
    account = DropboxAccount()
    result = await _service(account).retire_dropbox_grant(_job())
    assert result == DropboxGrantRetired(status="revoked")
    assert _revokes(account) == 1


async def test_an_already_revoked_grant_is_revoked_with_no_revoke_call(holders: AsyncMock) -> None:
    account = DropboxAccount()
    result = await _service(account).retire_dropbox_grant(_job(token="revoked-" + REFRESH_TOKEN))
    assert result.status == "revoked"
    assert _revokes(account) == 0


@pytest.mark.parametrize(
    "answer", [invalid_client(), server_error(), throttled(), httpx.ConnectError("x")]
)
async def test_a_refresh_dropbox_does_not_settle_raises_for_a_retry(
    holders: AsyncMock, answer: httpx.Response | Exception
) -> None:
    account = DropboxAccount()
    account.queue("oauth2/token", answer)
    with pytest.raises(ExternalServiceError) as caught:
        await _service(account).retire_dropbox_grant(_job())
    assert REFRESH_TOKEN not in caught.value.message + repr(caught.value.details)


async def test_a_revoke_refusal_raises_for_a_retry(holders: AsyncMock) -> None:
    account = DropboxAccount()
    account.queue("auth/token/revoke", httpx.Response(401, json={"error": {".tag": "x"}}))
    with pytest.raises(ExternalServiceError):
        await _service(account).retire_dropbox_grant(_job())


async def test_only_an_unclaimed_job_takes_the_member_lock_and_before_reading_rows(
    holders: AsyncMock,
) -> None:
    await _service(DropboxAccount()).retire_dropbox_grant(_job())
    holders.lock.assert_not_awaited()

    unclaimed = _job(reason="unclaimed")
    await _service(DropboxAccount()).retire_dropbox_grant(unclaimed)
    assert holders.lock.await_args.args[1:] == (
        LockScope.DROPBOX_HOLD_PER_MEMBER,
        unclaimed.member_id,
    )


async def test_an_unclaimed_grant_the_member_saved_is_kept_and_asks_nothing(
    holders: AsyncMock,
) -> None:
    job = _job(reason="unclaimed")
    holders.return_value = [_row(job.organization_id, REFRESH_TOKEN)]
    account = DropboxAccount()

    assert (await _service(account).retire_dropbox_grant(job)).status == "kept"
    assert account.requests == []


async def test_an_unclaimed_grant_nobody_saved_is_revoked_and_one_already_discarded_is_not_asked_again(
    holders: AsyncMock,
) -> None:
    account = DropboxAccount()
    result = await _service(account).retire_dropbox_grant(_job(reason="unclaimed"))
    assert (result.status, _revokes(account)) == ("revoked", 1)

    discarded = DropboxAccount()
    job = _job(reason="unclaimed", token="revoked-" + REFRESH_TOKEN)
    assert (await _service(discarded).retire_dropbox_grant(job)).status == "revoked"
    assert _revokes(discarded) == 0


async def test_the_report_holds_the_audience_audits_with_no_actor_and_notifies() -> None:
    job = _job()
    order: list[str] = []
    notifications = MagicMock()

    async def hold(_: uuid.UUID) -> list[uuid.UUID]:
        order.append("hold")
        return [uuid.uuid4()]

    async def audit(*_: object, **__: object) -> MagicMock:
        order.append("audit")
        return MagicMock()

    async def notify(*_: object, **__: object) -> None:
        order.append("notify")

    notifications.hold_security_audience = hold
    notifications.security_event = notify
    record = AsyncMock(side_effect=audit)
    with (
        patch(f"{_SVC}.NotificationService", return_value=notifications),
        patch(f"{_SVC}.record_audit", new=record),
    ):
        await _service(DropboxAccount()).report_unretired_dropbox_grant(job)

    assert order == ["hold", "audit", "notify"]
    kwargs = record.call_args.kwargs
    assert kwargs["actor_user_id"] is None
    assert kwargs["action"] == "secret.dropbox_revocation_failed"
    assert kwargs["target_id"] == str(job.secret_id)
    assert kwargs["details"] == {"name": "Dropbox", "reason": "replaced"}


async def test_the_handler_answers_the_result_and_the_settler_is_registered() -> None:
    job = _job()
    assert jobs.RETIRE_DROPBOX_GRANT.kind in jobs.TASKS
    handler = handlers.production()[jobs.RETIRE_DROPBOX_GRANT.kind]
    with (
        patch.object(
            OrganizationSecretService,
            "retire_dropbox_grant",
            new=AsyncMock(return_value=DropboxGrantRetired(status="kept")),
        ),
        patch.object(dropbox_tasks, "get_worker_db_context", new=_db),
    ):
        assert await handler.execute(jobs.RETIRE_DROPBOX_GRANT.dump(job)) == {"status": "kept"}

    handlers._settlers.cache_clear()
    report = AsyncMock()
    scrubbed = jobs.RETIRE_DROPBOX_GRANT.dump(job.model_copy(update={"sealed": ""}))
    with (
        patch.object(OrganizationSecretService, "report_unretired_dropbox_grant", new=report),
        patch.object(dropbox_tasks, "get_worker_db_context", new=_db),
    ):
        await handlers.settle_ended(jobs.RETIRE_DROPBOX_GRANT.kind, scrubbed, "dead")
    report.assert_awaited_once()
