"""Authorize a Dropbox app from the vault: the start, the callback and what they refuse."""

import base64
import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app.clients.redis import RedisClient
from app.core import vault
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import CUSTOM_ROLE, AuthContext, OrgRoleName, Perm, Scope
from app.core.secret_kinds import DropboxAppSecret, seal_secret
from app.core.vault import VaultScope
from app.db.locks import LockScope
from app.db.models.resource_grant import Visibility
from app.services import impersonation
from app.services.dropbox_authorization import (
    HELD_REVOKE_GRACE,
    HELD_TTL_SECONDS,
    PENDING_KEY,
    PENDING_TTL_SECONDS,
    DropboxAuthorizationService,
)
from app.services.dropbox_oauth import DropboxOAuth, PreviousAuthorization
from app.worker.jobs import RETIRE_DROPBOX_GRANT, RetireDropboxGrant
from tests.dropbox_fake import (
    ACCOUNT_ID,
    APP_KEY,
    APP_SECRET,
    REFRESH_TOKEN,
    DropboxAccount,
    server_error,
    throttled,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture(autouse=True)
def undone(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, object]]]:
    """What a Save queued to undo itself if its transaction does not commit."""
    queued: list[tuple[str, object]] = []

    def spawn(session: object, coro: object, *, name: str) -> None:
        queued.append((name, coro))

    monkeypatch.setattr("app.services.dropbox_authorization.spawn_after_rollback", spawn)
    yield queued
    for _, coro in queued:
        cast(Coroutine[object, object, None], coro).close()


def _drop(undone: list[tuple[str, object]]) -> None:
    """Forget what the hold itself queued, closing it so nothing is left unawaited."""
    for _, coro in undone:
        cast(Coroutine[object, object, None], coro).close()
    undone.clear()


@pytest.fixture(autouse=True)
def queued() -> Iterator[AsyncMock]:
    """The retirement jobs a vault change queues in its own transaction."""
    with patch("app.services.organization_secret.enqueue", new=AsyncMock()) as enqueue:
        yield enqueue


_REPO = "app.services.organization_secret.organization_secret_repo"
_NONCE = "n" * 43
_OTHER_ACCOUNT = "dbid:" + "Z" * 40
_EXPIRED = "This Dropbox authorization has expired or was already used. Start again."


class _Redis:
    """The two calls the flow makes, with a record of the TTLs it asked for."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int | None] = {}
        # A concurrent Save or discard taking the hold between the read and the claim.
        self.lose_claims = False

    async def set(self, key: str, value: str, ttl: int | None = None, nx: bool = False) -> bool:
        self.values[key] = value
        self.ttls[key] = ttl
        return True

    async def getdel(self, key: str) -> str | None:
        return self.values.pop(key, None)

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete_if_equals(self, key: str, value: str) -> bool:
        if self.values.get(key) != value or self.lose_claims:
            return False
        del self.values[key]
        return True


def _ctx(org_id: uuid.UUID | None = None, role: OrgRoleName = OrgRoleName.OWNER) -> AuthContext:
    return AuthContext(user_id=uuid.uuid4(), organization_id=org_id or uuid.uuid4(), role=role)


def _db() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


def _service(redis: _Redis, account: DropboxAccount) -> DropboxAuthorizationService:
    return DropboxAuthorizationService(
        _db(),
        cast(RedisClient, redis),
        oauth_factory=lambda: DropboxOAuth(httpx.MockTransport(account.handler)),
    )


def _stored(ctx: AuthContext, account_id: str | None = ACCOUNT_ID) -> DropboxAppSecret:
    return DropboxAppSecret(
        app_key=APP_KEY,
        app_secret=SecretStr(APP_SECRET),
        refresh_token=SecretStr(REFRESH_TOKEN),
        account_id=account_id,
    )


def _row(ctx: AuthContext, value: DropboxAppSecret) -> MagicMock:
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


@contextmanager
def _vault(row: MagicMock | None = None) -> Iterator[dict[str, AsyncMock]]:
    created = _row(_ctx(), _stored(_ctx()))
    spies = {
        "create": AsyncMock(return_value=created),
        "update": AsyncMock(return_value=row),
        "audit": AsyncMock(return_value=MagicMock()),
    }
    with (
        patch(f"{_REPO}.get", new=AsyncMock(return_value=row)),
        patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
        patch(f"{_REPO}.list_by_kind", new=AsyncMock(return_value=[row] if row else [])),
        patch(f"{_REPO}.create", new=spies["create"]),
        patch(f"{_REPO}.update", new=spies["update"]),
        patch("app.services.organization_secret.record_audit", new=spies["audit"]),
    ):
        yield spies


async def _start_create(
    service: DropboxAuthorizationService,
    ctx: AuthContext,
    *,
    nonce: str = _NONCE,
    visibility: Visibility = Visibility.ORG,
    name: str = "Dropbox",
) -> str:
    return await service.start_create(
        ctx,
        browser_nonce=nonce,
        app_key=APP_KEY,
        app_secret=SecretStr(APP_SECRET),
        name=name,
        description="Team folders",
        visibility=visibility,
    )


def _query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


def _grant_code(account: DropboxAccount, url: str, code: str = "the-code") -> str:
    """What Dropbox does after consent: bind a code to the challenge in the URL."""
    account.issue_code(code, _query(url)["code_challenge"][0])
    return code


def _state(url: str) -> str:
    return _query(url)["state"][0]


# -- the redirect address ----------------------------------------------------------


@pytest.mark.parametrize(
    ("frontend", "uri", "accepted"),
    [
        ("https://agenticos.example.com/", "https://agenticos.example.com", True),
        ("http://localhost:3000", "http://localhost:3000", True),
        ("http://example.com", "http://example.com", False),
        ("http://127.0.0.1:3000", "http://127.0.0.1:3000", False),
    ],
)
def test_the_redirect_address_is_built_from_the_frontend_url(
    monkeypatch: pytest.MonkeyPatch, frontend: str, uri: str, accepted: bool
) -> None:
    monkeypatch.setattr(settings, "FRONTEND_URL", frontend)

    redirect = DropboxAuthorizationService.redirect_uri()

    assert redirect.uri == f"{uri}/api/secrets/dropbox/callback"
    assert redirect.accepted_by_dropbox is accepted


# -- starting ----------------------------------------------------------------------


async def test_a_new_credential_starts_with_the_exact_authorize_parameters() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    with _vault():
        url = await _start_create(_service(redis, account), ctx)

    parts = urlsplit(url)
    assert (
        f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://www.dropbox.com/oauth2/authorize"
    )
    query = _query(url)
    assert sorted(query) == [
        "client_id",
        "code_challenge",
        "code_challenge_method",
        "redirect_uri",
        "response_type",
        "scope",
        "state",
        "token_access_type",
    ]
    assert query["client_id"] == [APP_KEY]
    assert query["response_type"] == ["code"]
    assert query["token_access_type"] == ["offline"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["files.metadata.read files.content.read account_info.read"]
    assert query["redirect_uri"] == [DropboxAuthorizationService.redirect_uri().uri]
    assert len(query["state"][0]) == 43


async def test_the_pending_state_holds_the_secrets_sealed_and_the_nonce_only_as_a_digest() -> None:
    redis, ctx = _Redis(), _ctx()
    with _vault():
        url = await _start_create(_service(redis, DropboxAccount()), ctx)

    key = PENDING_KEY.format(state=_state(url))
    stored = redis.values[key]
    pending = json.loads(stored)
    assert redis.ttls[key] == PENDING_TTL_SECONDS == 900
    assert APP_SECRET not in stored
    assert _NONCE not in stored
    assert pending["nonce_sha256"] == hashlib.sha256(_NONCE.encode()).hexdigest()
    opened = json.loads(
        vault.unseal(
            pending["sealed"],
            scope=VaultScope.organization(ctx.organization_id),
            key_version=pending["key_version"],
        )
    )
    assert opened["app_secret"] == APP_SECRET
    digest = hashlib.sha256(opened["code_verifier"].encode()).digest()
    assert _query(url)["code_challenge"] == [base64.urlsafe_b64encode(digest).rstrip(b"=").decode()]
    assert 43 <= len(opened["code_verifier"]) <= 128
    assert pending["user_id"] == str(ctx.subject_id)
    assert pending["organization_id"] == str(ctx.organization_id)


async def test_a_taken_name_is_refused_before_anything_is_stored() -> None:
    redis, ctx = _Redis(), _ctx()
    with (
        _vault(),
        patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=MagicMock())),
        pytest.raises(AlreadyExistsError),
    ):
        await _start_create(_service(redis, DropboxAccount()), ctx)

    assert redis.values == {}


async def test_nothing_starts_under_an_impersonation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(impersonation, "current_impersonation", uuid.uuid4)
    redis, ctx = _Redis(), _ctx()
    service = _service(redis, DropboxAccount())
    with _vault(_row(ctx, _stored(ctx))) as _:
        with pytest.raises(AuthorizationError):
            await _start_create(service, ctx)
        with pytest.raises(AuthorizationError):
            await service.start_reconnect(ctx, uuid.uuid4(), _NONCE)

    assert redis.values == {}


async def test_a_reconnect_keeps_the_app_secret_out_of_redis() -> None:
    redis, ctx = _Redis(), _ctx()
    row = _row(ctx, _stored(ctx))
    with _vault(row):
        url = await _service(redis, DropboxAccount()).start_reconnect(ctx, row.id, _NONCE)

    stored = redis.values[PENDING_KEY.format(state=_state(url))]
    assert APP_SECRET not in stored
    assert json.loads(stored)["mode"] == "reconnect"
    assert _query(url)["client_id"] == [APP_KEY]


async def test_a_reconnect_of_another_kind_or_a_secret_not_ours_is_refused() -> None:
    ctx = _ctx()
    other = _row(ctx, _stored(ctx))
    other.kind = "api_key"
    service = _service(_Redis(), DropboxAccount())
    with _vault(other), pytest.raises(BadRequestError) as kind:
        await service.start_reconnect(ctx, other.id, _NONCE)
    with _vault(None), pytest.raises(NotFoundError):
        await service.start_reconnect(ctx, uuid.uuid4(), _NONCE)

    assert "not a Dropbox app credential" in kind.value.message


# -- completing: a new credential ---------------------------------------------------


async def _authorize(
    redis: _Redis, account: DropboxAccount, ctx: AuthContext
) -> tuple[DropboxAuthorizationService, str, str]:
    service = _service(redis, account)
    url = await _start_create(service, ctx)
    return service, _state(url), _grant_code(account, url)


def _queued_job(queued: AsyncMock, index: int = -1) -> RetireDropboxGrant:
    call = queued.await_args_list[index]
    assert call.args[1] is RETIRE_DROPBOX_GRANT
    return cast(RetireDropboxGrant, call.args[2])


async def test_the_callback_holds_a_new_grant_and_creates_nothing(
    queued: AsyncMock, undone: list[tuple[str, object]]
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)

    with _vault() as spies:
        result = await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    assert result.secret is None
    assert result.previous_authorization is None
    assert result.hold is not None
    assert spies["create"].await_count == 0
    assert spies["audit"].await_count == 0
    key = _held_key(ctx)
    stored = redis.values[key]
    assert redis.ttls[key] == HELD_TTL_SECONDS == 900
    for secret in (APP_SECRET, "issued-refresh", "sl.", result.hold, code, state):
        assert secret not in stored
    held = json.loads(stored)
    assert held["name"] == "Dropbox"
    assert held["app_key"] == APP_KEY
    opened = vault.unseal(
        held["sealed"],
        scope=VaultScope.organization(ctx.organization_id),
        key_version=held["key_version"],
    )
    assert json.loads(opened)["account_id"] == ACCOUNT_ID
    with pytest.raises(BadRequestError):
        vault.unseal(
            held["sealed"],
            scope=VaultScope.organization(uuid.uuid4()),
            key_version=held["key_version"],
        )
    exchange = account.requests[-1].content.decode()
    for field in ("grant_type=authorization_code", "code_verifier=", "redirect_uri="):
        assert field in exchange
    payload = _queued_job(queued)
    assert payload.reason == "unclaimed"
    assert payload.member_id == ctx.subject_id
    assert payload.secret_id is None
    assert payload.organization_id == ctx.organization_id
    assert payload.sealed == held["sealed"]
    assert queued.await_args.kwargs["run_after"] == (
        datetime.fromisoformat(held["expires_at"]) + HELD_REVOKE_GRACE
    )
    assert timedelta(minutes=5) == HELD_REVOKE_GRACE
    assert [name for name, _ in undone] == ["dropbox-held-revoke"]


async def _held(
    redis: _Redis, account: DropboxAccount, ctx: AuthContext
) -> tuple[DropboxAuthorizationService, str]:
    service, state, code = await _authorize(redis, account, ctx)
    with _vault():
        result = await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)
    assert result.hold is not None
    return service, result.hold


def _held_key(ctx: AuthContext) -> str:
    return f"dropbox:authorize:held:{ctx.organization_id}:{ctx.subject_id}"


def _revokes(account: DropboxAccount) -> int:
    return sum(1 for r in account.requests if r.url.path.endswith("token/revoke"))


async def _save(
    service: DropboxAuthorizationService,
    ctx: AuthContext,
    handle: str,
    *,
    name: str = "Chosen name",
    description: str | None = "Chosen note",
    visibility: Visibility = Visibility.PRIVATE,
    hold_id: str | None = None,
) -> object:
    if hold_id is None:
        stored = cast(_Redis, service.redis).values.get(_held_key(ctx))
        hold_id = json.loads(stored)["hold_id"] if stored else "x" * 16
    return await service.create_from_hold(
        ctx,
        handle=handle,
        hold_id=hold_id,
        name=name,
        description=description,
        visibility=visibility,
    )


async def test_save_stores_what_was_chosen_now_with_the_account_and_the_purpose() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)

    with _vault() as spies:
        await _save(service, ctx, handle)

    written = spies["create"].call_args.kwargs
    assert written["purpose"] == "dropbox"
    assert written["visibility"] == "private"
    assert written["name"] == "Chosen name"
    assert written["description"] == "Chosen note"
    stored = json.loads(
        vault.unseal(
            written["sealed_secret"],
            scope=VaultScope.organization(ctx.organization_id),
            key_version=written["key_version"],
        )
    )
    assert stored["account_id"] == ACCOUNT_ID
    assert stored["app_secret"] == APP_SECRET
    assert stored["app_key"] == APP_KEY
    assert stored["refresh_token"].startswith("issued-refresh-")
    assert redis.values == {}
    audited = spies["audit"].call_args.kwargs
    assert audited["action"] == "secret.created"
    assert set(audited["details"]) == {"name", "kind", "hint", "endpoints"}
    assert audited["details"]["endpoints"] == []
    assert _revokes(account) == 0


async def test_another_members_hold_is_not_theirs_to_save() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    colleague = _ctx(ctx.organization_id)

    with _vault() as spies, pytest.raises(BadRequestError) as refused:
        await _save(service, colleague, handle)

    assert (refused.value.details or {})["code"] == "expired"
    assert spies["create"].await_count == 0
    assert _held_key(ctx) in redis.values


async def test_a_hold_in_another_organization_is_not_found() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    elsewhere = AuthContext(
        user_id=ctx.user_id, organization_id=uuid.uuid4(), role=OrgRoleName.OWNER
    )

    with _vault(), pytest.raises(BadRequestError) as refused:
        await _save(service, elsewhere, handle)

    assert (refused.value.details or {})["code"] == "expired"
    assert _held_key(ctx) in redis.values


async def test_a_wrong_handle_is_refused_and_leaves_the_hold_alone() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, _ = await _held(redis, account, ctx)

    with _vault() as spies, pytest.raises(BadRequestError) as refused:
        await _save(service, ctx, "w" * 43)

    assert (refused.value.details or {})["code"] == "expired"
    assert refused.value.message == _EXPIRED
    assert spies["create"].await_count == 0
    assert _held_key(ctx) in redis.values
    assert _revokes(account) == 0


async def test_saving_with_nothing_held_is_expired() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service = _service(redis, account)

    with _vault() as spies, pytest.raises(BadRequestError) as refused:
        await _save(service, ctx, "h" * 43)

    assert (refused.value.details or {})["code"] == "expired"
    assert spies["create"].await_count == 0


async def test_a_hold_saves_once() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)

    with _vault() as spies:
        await _save(service, ctx, handle)
        with pytest.raises(BadRequestError) as again:
            await _save(service, ctx, handle, name="Another")

    assert (again.value.details or {})["code"] == "expired"
    assert spies["create"].await_count == 1


async def test_a_name_taken_at_save_keeps_the_hold_for_a_second_try() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)

    with _vault() as spies:
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=MagicMock())),
            pytest.raises(AlreadyExistsError),
        ):
            await _save(service, ctx, handle, name="Taken")
        assert _held_key(ctx) in redis.values
        assert _revokes(account) == 0
        await _save(service, ctx, handle, name="Free")

    assert spies["create"].await_count == 1
    assert redis.values == {}


async def test_a_save_that_lost_the_claim_is_expired() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    redis.lose_claims = True

    with _vault(), pytest.raises(BadRequestError) as refused:
        await _save(service, ctx, handle)

    assert (refused.value.details or {})["code"] == "expired"


async def test_save_is_refused_under_an_impersonation(
    monkeypatch: pytest.MonkeyPatch, queued: AsyncMock
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    queued.reset_mock()
    monkeypatch.setattr(impersonation, "current_impersonation", uuid.uuid4)

    with _vault() as spies, pytest.raises(AuthorizationError):
        await _save(service, ctx, handle)

    queued.assert_not_awaited()

    assert spies["create"].await_count == 0
    assert _held_key(ctx) in redis.values


async def _discard(service: DropboxAuthorizationService, ctx: AuthContext, handle: str) -> None:
    held = await service.held(ctx, handle=handle)
    await service.discard_hold(ctx, handle=handle, hold_id=held.hold_id)


async def test_discarding_revokes_the_grant_and_drops_the_hold() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)

    await _discard(service, ctx, handle)

    assert _revokes(account) == 1
    assert redis.values == {}


async def test_discarding_with_a_wrong_handle_or_nothing_held_does_nothing() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service = _service(redis, account)
    await service.discard_hold(ctx, handle="h" * 43, hold_id="x" * 16)
    service, _ = await _held(redis, account, ctx)

    await service.discard_hold(ctx, handle="w" * 43, hold_id="x" * 16)
    await service.discard_hold(_ctx(ctx.organization_id), handle="w" * 43, hold_id="x" * 16)

    assert _held_key(ctx) in redis.values
    assert _revokes(account) == 0


async def test_a_stale_dialog_cannot_discard_the_current_hold_using_its_cookie() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, first = await _held(redis, account, ctx)
    stale = await service.held(ctx, handle=first)
    service, current = await _held(redis, account, ctx)

    await service.discard_hold(ctx, handle=current, hold_id=stale.hold_id)

    assert (await service.held(ctx, handle=current)).hold_id != stale.hold_id
    assert _revokes(account) == 1


async def test_a_discard_that_lost_the_claim_revokes_nothing() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    redis.lose_claims = True

    await _discard(service, ctx, handle)

    assert _revokes(account) == 0


async def test_a_second_authorization_replaces_the_first_and_revokes_it() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, first = await _held(redis, account, ctx)
    url = await _start_create(service, ctx)
    code = _grant_code(account, url, "second-code")

    with _vault():
        result = await service.complete(ctx, state=_state(url), code=code, browser_nonce=_NONCE)
        assert result.hold is not None
        with pytest.raises(BadRequestError):
            await _save(service, ctx, first)
        await _save(service, ctx, result.hold)

    assert _revokes(account) == 1
    assert sum(1 for key in redis.values if key.startswith("dropbox:authorize:held:")) == 0


async def test_a_previous_hold_that_cannot_be_opened_is_skipped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, _ = await _held(redis, account, ctx)
    broken = json.loads(redis.values[_held_key(ctx)])
    broken["sealed"] = "not an envelope"
    redis.values[_held_key(ctx)] = json.dumps(broken)
    url = await _start_create(service, ctx)
    code = _grant_code(account, url, "second-code")

    with _vault(), caplog.at_level(logging.WARNING):
        result = await service.complete(ctx, state=_state(url), code=code, browser_nonce=_NONCE)

    assert result.hold is not None
    assert "cannot be opened" in caplog.text
    assert _revokes(account) == 0


async def test_the_form_can_be_read_back_with_nothing_secret_in_it() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)

    held = await service.held(ctx, handle=handle)

    assert (held.name, held.description, held.visibility, held.app_key) == (
        "Dropbox",
        "Team folders",
        "org",
        APP_KEY,
    )
    assert held.hold_id
    assert APP_SECRET not in repr(held)
    assert handle not in repr(held)


async def test_a_stale_handle_cannot_read_a_newer_holds_form() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, first = await _held(redis, account, ctx)
    url = await _start_create(service, ctx, name="Second app")
    with _vault():
        await service.complete(
            ctx, state=_state(url), code=_grant_code(account, url, "second"), browser_nonce=_NONCE
        )

    with pytest.raises(NotFoundError):
        await service.held(ctx, handle=first)


async def test_nobody_but_the_owner_reads_a_form_back() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)

    with pytest.raises(NotFoundError):
        await service.held(_ctx(ctx.organization_id), handle=handle)
    with pytest.raises(NotFoundError):
        await service.held(ctx, handle="w" * 43)


async def test_a_form_filled_from_one_hold_cannot_store_another() -> None:
    """Two tabs: the second authorization replaces the first; the first tab's Save fails."""
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, first = await _held(redis, account, ctx)
    first_id = (await service.held(ctx, handle=first)).hold_id
    url = await _start_create(service, ctx, name="Second app")
    with _vault():
        second = (
            await service.complete(
                ctx,
                state=_state(url),
                code=_grant_code(account, url, "second"),
                browser_nonce=_NONCE,
            )
        ).hold
    assert second is not None

    with _vault() as spies, pytest.raises(BadRequestError) as stale:
        # The cookie is shared by both tabs, so it now names the second hold.
        await _save(service, ctx, second, hold_id=first_id)

    assert (stale.value.details or {})["code"] == "expired"
    assert spies["create"].await_count == 0
    assert _held_key(ctx) in redis.values
    assert (await service.held(ctx, handle=second)).name == "Second app"


async def test_a_save_that_does_not_commit_revokes_the_grant(
    undone: list[tuple[str, object]],
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    _drop(undone)
    with _vault():
        await _save(service, ctx, handle)

    assert [name for name, _ in undone] == ["dropbox-held-revoke"]
    assert _revokes(account) == 0
    await cast(Coroutine[object, object, None], undone[0][1])
    assert _revokes(account) == 1


async def test_a_refused_save_queues_nothing_to_undo(undone: list[tuple[str, object]]) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, _ = await _held(redis, account, ctx)
    _drop(undone)

    with _vault(), pytest.raises(BadRequestError):
        await _save(service, ctx, "w" * 43)

    assert undone == []


async def test_nothing_secret_reaches_a_log_across_hold_save_and_discard(
    caplog: pytest.LogCaptureFixture,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    with caplog.at_level(logging.DEBUG), _vault():
        service, handle = await _held(redis, account, ctx)
        await _save(service, ctx, handle)
        service, handle = await _held(redis, account, ctx)
        await _discard(service, ctx, handle)

    for secret in (APP_SECRET, handle, "issued-refresh", "sl."):
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda ctx: (_ctx(ctx.organization_id), _NONCE), id="another user"),
        pytest.param(lambda ctx: (_ctx(), _NONCE), id="another organization"),
        pytest.param(lambda ctx: (ctx, "x" * 43), id="a wrong nonce"),
    ],
)
async def test_a_callback_by_anyone_but_its_starter_reads_as_expired(
    mutate: Callable[[AuthContext], tuple[AuthContext, str]], queued: AsyncMock
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)
    caller, nonce = mutate(ctx)

    with _vault(), pytest.raises(BadRequestError) as refused:
        await service.complete(caller, state=state, code=code, browser_nonce=nonce)

    queued.assert_not_awaited()

    assert refused.value.message == _EXPIRED
    assert (refused.value.details or {})["code"] == "expired"
    assert [r for r in account.requests if r.url.path.endswith("token")] == []


async def test_a_state_works_once_and_an_unknown_one_reads_the_same() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)
    with _vault():
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)
        with pytest.raises(BadRequestError) as reused:
            await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)
        with pytest.raises(BadRequestError) as unknown:
            await service.complete(ctx, state="u" * 43, code=code, browser_nonce=_NONCE)

    assert reused.value.message == unknown.value.message == _EXPIRED


async def test_a_wrong_nonce_still_spends_the_state() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)
    with _vault():
        with pytest.raises(BadRequestError):
            await service.complete(ctx, state=state, code=code, browser_nonce="x" * 43)
        with pytest.raises(BadRequestError):
            await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    assert redis.values == {}


async def test_an_impersonation_is_refused_at_the_callback(
    monkeypatch: pytest.MonkeyPatch,
    queued: AsyncMock,
    undone: list[tuple[str, object]],
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)
    monkeypatch.setattr(impersonation, "current_impersonation", uuid.uuid4)

    with _vault(), pytest.raises(AuthorizationError):
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    queued.assert_not_awaited()
    assert undone == []


async def test_editing_existing_credentials_does_not_authorize_a_new_one() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)
    editor = AuthContext(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        role=CUSTOM_ROLE,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.SECRETS_EDIT, Scope.ALL),),
    )
    with _vault(), pytest.raises(AuthorizationError) as refused:
        await service.complete(editor, state=state, code=code, browser_nonce=_NONCE)
    assert (refused.value.details or {})["code"] == "permission"
    assert account.requests == []


async def test_a_lost_permission_is_refused_before_the_exchange() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)
    viewer = AuthContext(
        user_id=ctx.user_id, organization_id=ctx.organization_id, role=OrgRoleName.VIEWER
    )

    with _vault(), pytest.raises(AuthorizationError) as refused:
        await service.complete(viewer, state=state, code=code, browser_nonce=_NONCE)

    assert (refused.value.details or {})["code"] == "permission"
    assert account.requests == []


@pytest.mark.parametrize(
    ("answer", "code", "text"),
    [
        (
            httpx.Response(400, json={"error": "invalid_grant", "error_description": "boom sl.x"}),
            "expired",
            _EXPIRED,
        ),
        (
            httpx.Response(400, json={"error": "invalid_client: nope"}),
            "refused",
            "Dropbox refused the app key or the app secret (invalid_client). Check both "
            "against the app's Settings tab in the Dropbox App Console.",
        ),
        (
            httpx.Response(400, json={"error": "invalid_request"}),
            "refused",
            "Dropbox did not accept this authorization (invalid_request). Start again.",
        ),
        (
            httpx.Response(400, text="Error in call"),
            "refused",
            "Dropbox did not accept this authorization (HTTP 400). Start again.",
        ),
        (
            throttled(),
            "unreachable",
            "Dropbox could not be reached to finish the authorization. Start again.",
        ),
        (
            server_error(),
            "unreachable",
            "Dropbox could not be reached to finish the authorization. Start again.",
        ),
        (
            httpx.ConnectError("https://internal.example"),
            "unreachable",
            "Dropbox could not be reached to finish the authorization. Start again.",
        ),
        (
            httpx.Response(418, text="teapot"),
            "refused",
            "Dropbox did not accept this authorization. Start again.",
        ),
        (
            httpx.Response(200, json={"access_token": "sl.x", "account_id": "nonsense"}),
            "refused",
            "Dropbox did not accept this authorization. Start again.",
        ),
        (
            httpx.Response(200, json={"access_token": "sl.x", "account_id": ACCOUNT_ID}),
            "no_refresh_token",
            "Dropbox returned no refresh token. Start again.",
        ),
        (
            httpx.Response(
                200,
                json={"refresh_token": "sl." + "r" * 60, "account_id": ACCOUNT_ID},
            ),
            "no_refresh_token",
            "Dropbox returned a refresh token that cannot be stored. Start again.",
        ),
    ],
)
async def test_every_refusal_says_what_to_do_and_carries_a_code(
    answer: httpx.Response | Exception, code: str, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, grant = await _authorize(redis, account, ctx)
    account.queue("oauth2/token", answer)

    with _vault() as spies, caplog.at_level(logging.DEBUG), pytest.raises(BadRequestError) as r:
        await service.complete(ctx, state=state, code=grant, browser_nonce=_NONCE)

    assert r.value.message == text
    assert (r.value.details or {})["code"] == code
    assert spies["create"].await_count == 0
    leaked = r.value.message + repr(r.value.details) + caplog.text
    for secret in (APP_SECRET, grant, state, "boom", "internal.example", "sl."):
        assert secret not in leaked
    assert r.value.__cause__ is None


async def test_a_reused_authorization_code_is_expired() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, _ = await _authorize(redis, account, ctx)

    with _vault(), pytest.raises(BadRequestError) as refused:
        await service.complete(ctx, state=state, code="never-issued", browser_nonce=_NONCE)

    assert (refused.value.details or {})["code"] == "expired"


async def test_nothing_secret_reaches_a_log_on_success(caplog: pytest.LogCaptureFixture) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)

    with _vault(), caplog.at_level(logging.DEBUG):
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    for secret in (APP_SECRET, code, state, "issued-refresh", "sl."):
        assert secret not in caplog.text


# -- completing: renewing a credential in place -------------------------------------


async def _renew(
    redis: _Redis,
    account: DropboxAccount,
    ctx: AuthContext,
    row: MagicMock,
) -> tuple[DropboxAuthorizationService, str, str]:
    service = _service(redis, account)
    with _vault(row):
        url = await service.start_reconnect(ctx, row.id, _NONCE)
    return service, _state(url), _grant_code(account, url)


async def test_a_renewal_replaces_the_refresh_token_and_queues_the_old_lineage(
    queued: AsyncMock,
) -> None:
    redis, ctx = _Redis(), _ctx()
    account = DropboxAccount()
    row = _row(ctx, _stored(ctx))
    service, state, code = await _renew(redis, account, ctx, row)

    with _vault(row) as spies:
        result = await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    assert result.hold is None
    assert result.previous_authorization is PreviousAuthorization.REVOKING
    assert queued.await_count == 1
    assert spies["create"].await_count == 0
    written = spies["update"].call_args.kwargs["update_data"]
    stored = json.loads(
        vault.unseal(
            written["sealed_secret"],
            scope=VaultScope.organization(ctx.organization_id),
            key_version=written["key_version"],
        )
    )
    assert stored["refresh_token"].startswith("issued-refresh-")
    assert stored["app_secret"] == APP_SECRET
    assert _revokes(account) == 0


async def test_a_renewal_with_no_stored_account_adopts_the_one_authorized() -> None:
    redis, ctx = _Redis(), _ctx()
    account = DropboxAccount()
    row = _row(ctx, _stored(ctx, account_id=None))
    service, state, code = await _renew(redis, account, ctx, row)

    with _vault(row) as spies:
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    written = spies["update"].call_args.kwargs["update_data"]
    stored = vault.unseal(
        written["sealed_secret"],
        scope=VaultScope.organization(ctx.organization_id),
        key_version=written["key_version"],
    )
    assert json.loads(stored)["account_id"] == ACCOUNT_ID


async def test_another_account_is_refused_and_its_new_grant_revoked() -> None:
    redis, ctx = _Redis(), _ctx()
    account = DropboxAccount(account_id=_OTHER_ACCOUNT)
    row = _row(ctx, _stored(ctx))
    service, state, code = await _renew(redis, account, ctx, row)

    with _vault(row) as spies, pytest.raises(BadRequestError) as refused:
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    assert (refused.value.details or {})["code"] == "other_account"
    assert spies["update"].await_count == 0
    assert sum(1 for r in account.requests if r.url.path.endswith("token/revoke")) == 1


async def test_a_renewal_that_cannot_be_stored_revokes_the_grant_it_minted() -> None:
    redis, ctx = _Redis(), _ctx()
    account = DropboxAccount()
    row = _row(ctx, _stored(ctx))
    service, state, code = await _renew(redis, account, ctx, row)

    with _vault(row) as spies, pytest.raises(RuntimeError):
        spies["update"].side_effect = RuntimeError("the write failed")
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    # Only the grant this renewal minted: the earlier lineage waits in the rolled-back job.
    assert _revokes(account) == 1


async def test_a_renewal_the_caller_may_no_longer_edit_is_not_found() -> None:
    redis, ctx = _Redis(), _ctx()
    account = DropboxAccount()
    row = _row(ctx, _stored(ctx))
    service, state, code = await _renew(redis, account, ctx, row)

    with _vault(None), pytest.raises(NotFoundError):
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    assert account.requests == []


# -- the delayed revoke of a grant nobody saved ---------------------------------------


async def test_a_callback_that_does_not_commit_revokes_the_grant_it_held(
    undone: list[tuple[str, object]],
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    await _held(redis, account, ctx)

    # The job row is in the rolled-back transaction, so this undo is all that is left.
    assert [name for name, _ in undone] == ["dropbox-held-revoke"]
    assert _revokes(account) == 0
    assert _held_key(ctx) in redis.values
    await cast(Coroutine[object, object, None], undone[0][1])
    assert _revokes(account) == 1
    # A Save on the handle must not store a token that was just revoked.
    assert _held_key(ctx) not in redis.values


async def test_a_callback_whose_hold_cannot_be_stored_queues_nothing_that_survives(
    queued: AsyncMock,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)

    async def broken(*_: object, **__: object) -> bool:
        raise ConnectionError("redis is down")

    redis.set = broken  # type: ignore[method-assign]
    with _vault(), pytest.raises(ConnectionError):
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    # The job was added to the request's session, which the failed request rolls back.
    assert queued.await_args.args[0] is service.db


@pytest.mark.parametrize("failing", ["the job queue", "redis"])
async def test_a_hold_that_fails_part_way_still_revokes_the_grant_it_was_given(
    queued: AsyncMock, undone: list[tuple[str, object]], failing: str
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, state, code = await _authorize(redis, account, ctx)

    read = redis.getdel

    async def broken(key: str) -> str | None:
        # The pending authorization is read before the grant exists; only the hold fails.
        if key != _held_key(ctx):
            return await read(key)
        raise ConnectionError("redis is down")

    if failing == "redis":
        redis.getdel = broken  # type: ignore[method-assign]
    else:
        queued.side_effect = ConnectionError("database is down")
    with _vault(), pytest.raises(ConnectionError):
        await service.complete(ctx, state=state, code=code, browser_nonce=_NONCE)

    # Nothing kept a handle for the grant, so the undo registered first is all that is left.
    assert [name for name, _ in undone] == ["dropbox-held-revoke"]
    assert _revokes(account) == 0
    await cast(Coroutine[object, object, None], undone[0][1])
    assert _revokes(account) == 1


async def test_a_failing_inline_revoke_of_an_unsaved_grant_does_not_raise() -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    account.queue("oauth2/token", server_error())

    await _discard(service, ctx, handle)

    assert _held_key(ctx) not in redis.values


async def test_two_holds_by_one_member_queue_two_jobs_with_no_dedupe_key(
    queued: AsyncMock,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, _ = await _held(redis, account, ctx)
    url = await _start_create(service, ctx)
    with _vault():
        await service.complete(
            ctx, state=_state(url), code=_grant_code(account, url, "two"), browser_nonce=_NONCE
        )

    assert queued.await_count == 2
    first, second = _queued_job(queued, 0), _queued_job(queued, 1)
    assert first.sealed != second.sealed
    for call in queued.await_args_list:
        assert not {"dedupe_key", "dedupe_active", "concurrency_key"} & set(call.kwargs)


async def test_save_takes_the_members_lock_before_it_reads_the_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    order: list[str] = []
    real_get = redis.get

    async def lock(db: object, scope: LockScope, subject: uuid.UUID) -> None:
        assert (db, scope, subject) == (
            service.db,
            LockScope.DROPBOX_HOLD_PER_MEMBER,
            ctx.subject_id,
        )
        order.append("lock")

    async def get(key: str) -> str | None:
        order.append("get")
        return await real_get(key)

    monkeypatch.setattr("app.services.dropbox_authorization.hold_subject", lock)
    redis.get = get  # type: ignore[method-assign]
    with _vault():
        await _save(service, ctx, handle)

    assert order[:2] == ["lock", "get"]


async def test_a_save_after_the_hold_expired_is_expired_and_stores_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    locked: list[object] = []

    async def lock(db: object, scope: LockScope, subject: uuid.UUID) -> None:
        locked.append(subject)

    monkeypatch.setattr("app.services.dropbox_authorization.hold_subject", lock)
    redis.values.clear()  # Redis dropped the key at its TTL

    with _vault() as spies, pytest.raises(BadRequestError) as refused:
        await _save(service, ctx, handle, hold_id="x" * 16)

    assert (refused.value.details or {})["code"] == "expired"
    assert spies["create"].await_count == 0
    assert locked == [ctx.subject_id]


async def test_save_under_an_impersonation_takes_no_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    service, handle = await _held(redis, account, ctx)
    locked = AsyncMock()
    monkeypatch.setattr("app.services.dropbox_authorization.hold_subject", locked)
    monkeypatch.setattr(impersonation, "current_impersonation", uuid.uuid4)

    with _vault(), pytest.raises(AuthorizationError):
        await _save(service, ctx, handle)

    locked.assert_not_awaited()


async def test_the_queued_payload_never_reaches_a_log_or_its_repr(
    queued: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    redis, account, ctx = _Redis(), DropboxAccount(), _ctx()
    with caplog.at_level(logging.DEBUG):
        await _held(redis, account, ctx)

    job = _queued_job(queued)
    assert job.sealed not in repr(job) + caplog.text
    assert "issued-refresh" not in repr(job) + caplog.text
