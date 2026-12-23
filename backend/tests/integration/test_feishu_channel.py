"""A Feishu / Lark bot against a real database: what is stored, what is sealed, what rotates.

The unit tests prove the protocol; these prove what only Postgres decides - that the
edition and the app are stored beside the credentials and read back, that the three
secrets are sealed and recoverable, that a rotation of one keeps the others, and that
the schema itself refuses a half-described Feishu bot.
"""

import asyncio
import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import BadRequestError
from app.db.models.agent import Agent
from app.db.models.background_job import BackgroundJob
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_prompt import FOLLOW_UP, QUESTION, FeishuCardEvent, FeishuCardReceipt
from app.repositories import agent_run_repo, channel_identity_repo, channel_prompt_repo
from app.schemas.channel_bot import ChannelBotCreate, ChannelBotRead, ChannelBotUpdate
from app.services.channel_bot import (
    ChannelBotService,
    seal_bot_token,
    unseal_bot_token,
    unseal_feishu_secrets,
)
from app.services.channels import _adapters
from app.services.channels.base import IncomingPress, press_value
from app.services.channels.feishu import FeishuAdapter
from app.services.channels.feishu_auth import FeishuAuthError, FeishuCredentials, user_key
from app.services.channels.feishu_cards import queue_card_press, send_with_receipt
from app.services.channels.feishu_inbound import (
    NotFeishuBot,
    VerifiedEvent,
    admit,
    authenticate,
    receive_socket,
)
from app.services.channels.feishu_protocol import press_value as card_value
from app.services.channels.next_steps import next_value
from app.services.channels.prompts import ChannelPrompts
from app.services.channels.router import ChannelMessageRouter
from app.worker.jobs import PROCESS_CHANNEL_MESSAGE, PROCESS_CHANNEL_PRESS, ChannelPress
from tests.integration.test_channel_prompts import _approval_prompt
from tests.integration.test_platform_flows import Tenant, _tenant
from tests.test_feishu import card_event, encrypt, message_event, sign

pytestmark = pytest.mark.anyio

APP_SECRET = "app-secret-of-this-app"
VERIFICATION = "verification-token-of-this-app"
ENCRYPT_KEY = "encrypt-key-of-this-app"
FIELDS: dict[str, Any] = {
    "platform": "feishu",
    "name": "Helper",
    "token": APP_SECRET,
    "feishu_region": "intl",
    "feishu_tenant_key": "tenant_one",
    "feishu_app_id": "cli_a1b2c3d4e5",
    "feishu_verification_token": VERIFICATION,
    "webhook_secret": ENCRYPT_KEY,
}


def _service(db, tenant: Tenant) -> ChannelBotService:
    return ChannelBotService(db, organization_id=tenant.organization.id)


async def _register(db, tenant: Tenant, **changes: Any) -> ChannelBot:
    return await _service(db, tenant).create(ChannelBotCreate(**{**FIELDS, **changes}))


async def _deliver(session: AsyncSession, bot_id: uuid.UUID, raw: bytes) -> None:
    service = ChannelBotService(session)
    verified = await authenticate(service, bot_id, raw, sign(raw))
    assert isinstance(verified, VerifiedEvent)
    await admit(service, verified)


class TestRegistering:
    async def test_the_edition_and_the_app_are_stored_and_read_back(self, db) -> None:
        tenant = await _tenant(db, name="Feishu shop")
        bot = await _register(db, tenant)

        stored = await _service(db, tenant).get(bot.id)

        assert (stored.platform, stored.feishu_region, stored.feishu_app_id) == (
            "feishu",
            "intl",
            "cli_a1b2c3d4e5",
        )
        assert stored.webhook_mode is True
        read = ChannelBotRead.model_validate(stored)
        assert (read.feishu_region, read.feishu_app_id) == ("intl", "cli_a1b2c3d4e5")
        assert read.messaging_endpoint is not None
        assert f"/feishu/{bot.id}/events" in read.messaging_endpoint

    @pytest.mark.security
    async def test_the_three_secrets_are_sealed_and_never_in_the_read(self, db) -> None:
        tenant = await _tenant(db, name="Feishu shop")
        bot = await _register(db, tenant)

        for column in (bot.token_encrypted, bot.webhook_secret_encrypted):
            assert column is not None
            assert APP_SECRET not in column
            assert VERIFICATION not in column
            assert ENCRYPT_KEY not in column
        credentials = FeishuCredentials.decode(unseal_bot_token(bot))
        assert credentials.region == "intl"
        assert credentials.app_id == "cli_a1b2c3d4e5"
        assert credentials.app_secret.get_secret_value() == APP_SECRET
        secrets = unseal_feishu_secrets(bot)
        assert secrets.verification_token == SecretStr(VERIFICATION)
        dumped = ChannelBotRead.model_validate(bot).model_dump_json()
        for secret in (APP_SECRET, VERIFICATION, ENCRYPT_KEY):
            assert secret not in dumped

    async def test_each_edition_is_kept_apart_per_organization(self, db) -> None:
        first = await _tenant(db, name="Feishu one")
        second = await _tenant(db, name="Feishu two")
        cn = await _register(db, first, feishu_region="cn")
        intl = await _register(db, second, feishu_region="intl")

        first_bots, _ = await _service(db, first).list_all()
        second_bots, _ = await _service(db, second).list_all()
        assert [bot.id for bot in first_bots] == [cn.id]
        assert [bot.id for bot in second_bots] == [intl.id]
        assert FeishuCredentials.decode(unseal_bot_token(cn)).cache_scope != (
            FeishuCredentials.decode(unseal_bot_token(intl)).cache_scope
        )


@pytest.mark.security
async def test_switching_modes_retires_old_credentials_and_rejects_mixed_intake(
    db: AsyncSession,
) -> None:
    tenant = await _tenant(db, name="Switch")
    service = _service(db, tenant)
    bot = await _register(db, tenant)
    before = bot.authorization_generation
    bot = await service.update(bot.id, ChannelBotUpdate(webhook_mode=False), tenant.ctx)
    assert bot.authorization_generation != before
    assert not bot.webhook_mode and not bot.webhook_secret_encrypted
    assert unseal_feishu_secrets(bot).verification_token is None
    assert ChannelBotRead.model_validate(bot).messaging_endpoint is None
    with pytest.raises(NotFeishuBot):
        await authenticate(service, bot.id, b"{}", {})
    for missing in (
        ChannelBotUpdate(webhook_mode=True),
        ChannelBotUpdate(webhook_mode=True, webhook_secret=ENCRYPT_KEY),
    ):
        with pytest.raises(BadRequestError):
            await service.update(bot.id, missing, tenant.ctx)
    bot = await service.update(bot.id, ChannelBotUpdate(token="new-app-secret"), tenant.ctx)
    generation = bot.authorization_generation
    stale = FeishuCredentials.decode(unseal_bot_token(bot))
    bot = await service.update(
        bot.id,
        ChannelBotUpdate(
            webhook_mode=True, webhook_secret=ENCRYPT_KEY, feishu_verification_token=VERIFICATION
        ),
        tenant.ctx,
    )
    assert bot.webhook_mode and bot.authorization_generation != generation
    assert unseal_feishu_secrets(bot).app_secret == SecretStr("new-app-secret")
    assert unseal_feishu_secrets(bot).verification_token == SecretStr(VERIFICATION)
    await db.commit()
    sessions = async_sessionmaker(db.bind, expire_on_commit=False)
    with (
        patch("app.services.channels.feishu_inbound.get_db_context", sessions.begin),
        pytest.raises(FeishuAuthError),
    ):
        await receive_socket(
            bot.id,
            stale,
            json.dumps(message_event(tenant="tenant_one", app_id=stale.app_id)).encode(),
        )


class TestRotating:
    @pytest.mark.security
    async def test_rotating_one_secret_keeps_the_others_and_the_identity(self, db) -> None:
        tenant = await _tenant(db, name="Feishu shop")
        bot = await _register(db, tenant)
        generation = bot.authorization_generation

        await _service(db, tenant).update(
            bot.id,
            ChannelBotUpdate(feishu_verification_token="rotated-verification"),
            ctx=tenant.ctx,
        )
        await db.refresh(bot)

        assert unseal_feishu_secrets(bot).verification_token == SecretStr("rotated-verification")
        credentials = FeishuCredentials.decode(unseal_bot_token(bot))
        assert credentials.app_secret.get_secret_value() == APP_SECRET
        assert (credentials.region, credentials.app_id) == ("intl", "cli_a1b2c3d4e5")
        assert bot.authorization_generation != generation

        await _service(db, tenant).update(
            bot.id, ChannelBotUpdate(token="rotated-app-secret"), ctx=tenant.ctx
        )
        await db.refresh(bot)

        assert unseal_feishu_secrets(bot).verification_token == SecretStr("rotated-verification")
        assert FeishuCredentials.decode(unseal_bot_token(bot)).app_secret.get_secret_value() == (
            "rotated-app-secret"
        )


class TestTheSchemaItself:
    @pytest.mark.parametrize(
        ("platform", "region", "app_id"),
        [
            ("feishu", None, "cli_a1b2c3d4e5"),
            ("feishu", "eu", "cli_a1b2c3d4e5"),
            ("feishu", "cn", None),
            ("telegram", "cn", None),
            ("telegram", None, "cli_a1b2c3d4e5"),
        ],
    )
    async def test_a_half_described_bot_is_refused_by_the_database(
        self, db, platform: str, region: str | None, app_id: str | None
    ) -> None:
        tenant = await _tenant(db, name="Feishu shop")
        db.add(
            ChannelBot(
                id=uuid.uuid4(),
                organization_id=tenant.organization.id,
                platform=platform,
                name="Broken",
                token_encrypted=seal_bot_token(
                    "t" * 12, organization_id=tenant.organization.id
                ).ciphertext,
                secret_key_version=1,
                feishu_region=region,
                feishu_app_id=app_id,
                feishu_tenant_key="tenant_one" if platform == "feishu" else None,
                access_policy={},
            )
        )

        with pytest.raises(IntegrityError):
            await db.flush()


async def test_rotations_check_each_input_not_the_length_of_the_envelope(db: AsyncSession) -> None:
    tenant = await _tenant(db, name="Rotation")
    bot = await _register(db, tenant, token="a" * 500)
    service = _service(db, tenant)
    with pytest.raises(BadRequestError):
        await service.update(bot.id, ChannelBotUpdate(webhook_secret=None), ctx=tenant.ctx)
    generation = bot.authorization_generation
    await service.update(
        bot.id, ChannelBotUpdate(feishu_verification_token="v" * 255), ctx=tenant.ctx
    )
    assert bot.authorization_generation != generation
    assert unseal_feishu_secrets(bot).app_secret.get_secret_value() == "a" * 500
    generation = bot.authorization_generation
    await service.update(bot.id, ChannelBotUpdate(webhook_secret="new-encrypt-key"), ctx=tenant.ctx)
    assert bot.authorization_generation != generation
    assert unseal_feishu_secrets(bot).verification_token == SecretStr("v" * 255)


@pytest.mark.security
@pytest.mark.parametrize("region", ["cn", "intl"])
@pytest.mark.parametrize("webhook", [True, False])
async def test_only_the_current_card_can_toggle_once_per_delivery_after_restart(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    region: str,
    webhook: bool,
) -> None:
    tenant = await _tenant(db, name="Card")
    bot = await _register(
        db,
        tenant,
        feishu_region=region,
        webhook_mode=webhook,
        feishu_verification_token=VERIFICATION if webhook else None,
        webhook_secret=ENCRYPT_KEY if webhook else None,
    )
    org = tenant.organization.id
    agent = Agent(organization_id=org, slug="sample", name="Sample", draft_spec={})
    db.add(agent)
    await db.flush()
    run = await agent_run_repo.create_run(
        db,
        organization_id=org,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.user.id,
        conversation_id=None,
        surface="feishu",
        model_label="m",
        provider="openai",
        secret_id=None,
        started_at=datetime.now(UTC),
    )
    token = unseal_bot_token(bot)
    room = f"fs1~{FeishuCredentials.decode(token).room_scope}~g~oc_group:om_root"
    sender = user_key(
        organization_id=org,
        region=region,
        app_id=FIELDS["feishu_app_id"],
        tenant_key="tenant_one",
        open_id="ou_alice",
    )
    assert sender is not None
    identity = await channel_identity_repo.create(
        db, platform="feishu", platform_user_id=sender, user_id=tenant.user.id
    )
    prompt = await channel_prompt_repo.create(
        db,
        organization_id=org,
        bot_id=bot.id,
        run_id=run.id,
        platform_chat_id=room,
        kind=QUESTION,
        tool_call_id="ask",
        question_index=0,
        choices=["A", "B"],
        multi_select=True,
    )
    adapter = FeishuAdapter()
    monkeypatch.setitem(_adapters, "feishu", adapter)
    monkeypatch.setattr(adapter, "send_card", AsyncMock(side_effect=["om_card", "om_new"]))
    monkeypatch.setattr(adapter, "send_message", AsyncMock(return_value="om_notice"))
    message = ChannelPrompts._message(bot, prompt, "Pick", skippable=True)
    await send_with_receipt(db, bot, prompt, adapter, token, message)
    value = press_value(prompt.id.hex, 0)
    press = IncomingPress(
        "feishu", str(bot.id), sender, room, value, message_id="om_card", delivery_id="ev_1"
    )
    for wrong in (
        replace(press, message_id="om_other"),
        replace(press, platform_chat_id=room + "x"),
        replace(press, delivery_id=None),
    ):
        await queue_card_press(db, bot, wrong, prompt.id.hex)
    await queue_card_press(db, bot, press, "bad")
    assert await db.scalar(select(FeishuCardEvent)) is None
    with (
        pytest.raises(RuntimeError),
        patch(
            "app.services.channels.feishu_cards.enqueue", side_effect=RuntimeError("unavailable")
        ),
    ):
        async with db.begin_nested():
            await queue_card_press(db, bot, press, prompt.id.hex)
    assert await db.scalar(select(FeishuCardEvent)) is None
    await db.commit()
    sessions = async_sessionmaker(db.bind, expire_on_commit=False)

    async def post(event_id: str, card_id: str) -> None:
        event = card_event(
            card_value(str(bot.id), room, value),
            tenant="tenant_one",
            app_id=FIELDS["feishu_app_id"],
        )
        event["header"]["event_id"] = event_id
        event["event"]["context"]["open_message_id"] = card_id
        if not webhook:
            del event["header"]["token"]
            with patch("app.services.channels.feishu_inbound.get_db_context", sessions.begin):
                await receive_socket(
                    bot.id, FeishuCredentials.decode(token), json.dumps(event).encode()
                )
            return
        raw = json.dumps({"encrypt": encrypt(json.dumps(event))}).encode()
        async with sessions.begin() as session:
            await _deliver(session, bot.id, raw)

    async def job(event_id: str) -> ChannelPress:
        async with sessions() as worker:
            rows = list(
                await worker.scalars(
                    select(BackgroundJob).where(
                        BackgroundJob.kind == PROCESS_CHANNEL_PRESS.kind,
                        BackgroundJob.payload["delivery_id"].astext == event_id,
                    )
                )
            )
            assert len(rows) == 1
            assert all(
                secret not in json.dumps(rows[0].payload)
                for secret in (VERIFICATION, ENCRYPT_KEY, APP_SECRET)
            )
            return ChannelPress.model_validate(rows[0].payload)

    async def process(payload: ChannelPress) -> None:
        async with sessions.begin() as worker:
            await ChannelPrompts(worker).continue_press(payload)

    await asyncio.gather(post("ev_1", "om_card"), post("ev_1", "om_card"))
    first = await job("ev_1")
    assert first.platform_chat_id == room
    await process(first.model_copy(update={"message_id": None}))
    await process(first.model_copy(update={"delivery_id": None}))
    await process(first.model_copy(update={"platform_chat_id": room + "x"}))
    await process(first)
    await process(first)
    await db.refresh(prompt)
    assert prompt.answer == {"selected": ["A"]}
    await post("ev_2", "om_card")
    await process(await job("ev_2"))
    await db.refresh(prompt)
    assert prompt.answer == {"selected": []}
    await post("ev_3", "om_card")
    await send_with_receipt(db, bot, prompt, adapter, token, message)
    await db.commit()
    await process(await job("ev_3"))
    await post("ev_4", "om_card")
    assert await db.get(FeishuCardEvent, (bot.id, "ev_4")) is None
    await post("ev_5", "om_new")
    identity.user_id = None
    await db.commit()
    await process(await job("ev_5"))
    await post("ev_6", "om_new")
    identity.user_id = tenant.user.id
    bot.authorization_generation = uuid.uuid4()
    await db.commit()
    await process(await job("ev_6"))
    await db.refresh(prompt)
    assert prompt.answer == {"selected": []}
    await channel_prompt_repo.delete(db, [prompt])
    assert await db.scalar(select(FeishuCardReceipt)) is None
    assert await db.scalar(select(FeishuCardEvent)) is None
    await adapter.aclose()


@pytest.mark.security
@pytest.mark.parametrize("region", ["cn", "intl"])
@pytest.mark.parametrize("webhook", [True, False])
async def test_messages_recover_from_rollback_and_dedupe_by_native_id(
    db: AsyncSession,
    webhook: bool,
    region: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = await _tenant(db, name="Inbox")
    bot = await _register(
        db,
        tenant,
        feishu_region=region,
        webhook_mode=webhook,
        feishu_verification_token=VERIFICATION if webhook else None,
        webhook_secret=ENCRYPT_KEY if webhook else None,
        access_policy={"mode": "group_only", "allowed_groups": ["oc_group"]},
    )
    sender = user_key(
        organization_id=bot.organization_id,
        region=region,
        app_id=FIELDS["feishu_app_id"],
        tenant_key="tenant_one",
        open_id="ou_alice",
    )
    assert sender
    await channel_identity_repo.create(
        db, platform="feishu", platform_user_id=sender, user_id=tenant.user.id
    )
    await db.commit()
    sessions = async_sessionmaker(db.bind, expire_on_commit=False)
    adapter = FeishuAdapter()
    monkeypatch.setitem(_adapters, "feishu", adapter)
    monkeypatch.setattr(adapter, "bot_open_id", AsyncMock(return_value="ou_bot"))
    monkeypatch.setattr(ChannelMessageRouter, "_check_rate_limit", AsyncMock())

    async def post(event_id: str) -> None:
        event = message_event(
            tenant="tenant_one", app_id=FIELDS["feishu_app_id"], root_id="om_original"
        )
        event["header"]["event_id"] = event_id
        if not webhook:
            del event["header"]["token"]
            credentials = FeishuCredentials.decode(unseal_bot_token(bot))
            with patch("app.services.channels.feishu_inbound.get_db_context", sessions.begin):
                if event_id == "rolled_back":
                    with (
                        patch(
                            "app.services.channels.feishu_inbound.admit", side_effect=RuntimeError
                        ),
                        pytest.raises(RuntimeError),
                    ):
                        await receive_socket(bot.id, credentials, json.dumps(event).encode())
                    return
                await receive_socket(bot.id, credentials, json.dumps(event).encode())
            return
        raw = json.dumps({"encrypt": encrypt(json.dumps(event))}).encode()
        async with sessions.begin() as session:
            await _deliver(session, bot.id, raw)
            if event_id == "rolled_back":
                await session.rollback()

    messages = select(BackgroundJob).where(
        BackgroundJob.kind == PROCESS_CHANNEL_MESSAGE.kind,
        BackgroundJob.organization_id == bot.organization_id,
    )
    await post("rolled_back")
    assert await db.scalar(messages) is None
    await asyncio.gather(post("attempt1"), post("attempt2"))
    await post("redelivery")
    row = (await db.scalars(messages)).one()
    assert row.payload["message_id"] == "om_1" and row.payload["platform_user_id"] == sender
    assert isinstance(row.payload["platform_chat_id"], str)
    assert row.payload["platform_chat_id"].endswith("~g~oc_group:om_original")
    assert all(
        secret not in json.dumps(row.payload) for secret in (VERIFICATION, ENCRYPT_KEY, APP_SECRET)
    )
    await adapter.aclose()


@pytest.mark.security
@pytest.mark.parametrize("follow_up", [True, False])
async def test_current_card_continues_once_as_the_linked_member(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, follow_up: bool
) -> None:
    tenant = await _tenant(db, name="Decision")
    bot = await _register(db, tenant)
    org = bot.organization_id
    agent = Agent(organization_id=org, slug="sample", name="Sample", draft_spec={})
    db.add(agent)
    await db.flush()
    run = await agent_run_repo.create_run(
        db,
        organization_id=org,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.user.id,
        conversation_id=None,
        surface="feishu",
        model_label="m",
        provider="openai",
        secret_id=None,
        started_at=datetime.now(UTC),
    )
    token = unseal_bot_token(bot)
    room = f"fs1~{FeishuCredentials.decode(token).room_scope}~g~oc_group:om_root"
    sender = user_key(
        organization_id=org,
        region="intl",
        app_id=FIELDS["feishu_app_id"],
        tenant_key="tenant_one",
        open_id="ou_alice",
    )
    assert sender
    await channel_identity_repo.create(
        db, platform="feishu", platform_user_id=sender, user_id=tenant.user.id
    )
    if follow_up:
        prompt = await channel_prompt_repo.create(
            db,
            organization_id=org,
            bot_id=bot.id,
            run_id=run.id,
            platform_chat_id=room,
            kind=FOLLOW_UP,
            choices=["Continue"],
            chat_type="group",
        )
        value = next_value(prompt.id.hex, 0)
    else:
        approval, prompt = await _approval_prompt(db, tenant.organization, bot, run.id)
        prompt.platform_chat_id = room
        await db.flush()
        value = press_value(prompt.id.hex, 0)
    adapter = FeishuAdapter()
    monkeypatch.setitem(_adapters, "feishu", adapter)
    sent = AsyncMock(return_value="om_current")
    monkeypatch.setattr(adapter, "send_card", sent)
    monkeypatch.setattr(adapter, "settle_prompt", AsyncMock())
    monkeypatch.setattr(adapter, "send_message", AsyncMock())
    monkeypatch.setattr(ChannelMessageRouter, "_check_rate_limit", AsyncMock())
    message = ChannelPrompts._message(bot, prompt, "Continue?", skippable=False)
    await send_with_receipt(db, bot, prompt, adapter, token, message)
    service = ChannelPrompts(db)
    resume = AsyncMock(return_value=None)
    monkeypatch.setattr(service.runner, "resume", resume)

    async def click(event_id: str, person: str, button: str) -> None:
        press = IncomingPress(
            "feishu",
            str(bot.id),
            person,
            room,
            button,
            message_id="om_current",
            delivery_id=event_id,
        )
        await queue_card_press(db, bot, press, prompt.id.hex)
        row = await db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.kind == PROCESS_CHANNEL_PRESS.kind,
                BackgroundJob.payload["delivery_id"].astext == event_id,
            )
        )
        assert row
        payload = ChannelPress.model_validate(row.payload)
        await service.continue_press(payload)
        await service.continue_press(payload)

    await click("ev_unlinked", sender + "x", value)
    if follow_up:
        await click("ev_invalid", sender, next_value(prompt.id.hex, 1))
    assert prompt.answered_at is None
    await click("ev_linked", sender, value)
    assert prompt.answered_at is not None
    await send_with_receipt(db, bot, prompt, adapter, token, message)
    sent.assert_awaited_once()
    if follow_up:
        row = (
            await db.scalars(
                select(BackgroundJob).where(BackgroundJob.kind == PROCESS_CHANNEL_MESSAGE.kind)
            )
        ).one()
        assert row.payload["text"] == "Continue" and row.payload["platform_chat_id"] == room
    else:
        await db.refresh(approval)
        assert approval.status == "approved"
        resume.assert_awaited_once()
        assert resume.await_args.args[0].user_id == tenant.user.id
    await adapter.aclose()
