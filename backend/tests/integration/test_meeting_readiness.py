"""Whether a bot sent from the console now would join, and what it would do there (#2093)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.background_worker import BackgroundWorker
from app.db.models.browser_sign_in import BrowserSignIn
from app.db.models.organization import Organization
from app.db.models.sandbox_connection import SandboxConnection
from app.services.meetings.readiness import MeetingReadinessService
from app.services.sandbox_connection import SandboxConnectionService
from tests.integration.test_meetings import (
    an_agent,
    connect_google,
    join,
    make_world,
    published_agent,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(db, monkeypatch):
    return await make_world(db, monkeypatch)


def statuses(readiness) -> dict[str, tuple[str, str]]:
    return {check.key: (check.status, check.code) for check in readiness.checks}


async def check(db, ctx, *, agent_id=None, platform=None):
    return await MeetingReadinessService(db).check(ctx, agent_id=agent_id, platform=platform)


async def a_worker(db, *, pools: list[str], beat: datetime | None = None) -> None:
    db.add(
        BackgroundWorker(
            id=f"worker-{uuid.uuid4().hex[:8]}",
            hostname="worker",
            pools=pools,
            heartbeat_at=beat or datetime.now(UTC),
        )
    )
    await db.flush()


async def speech_to_text(db, ctx: AuthContext) -> None:
    await db.execute(
        update(Organization)
        .where(Organization.id == ctx.organization_id)
        .values(speech_to_text_provider="openai", speech_to_text_model="whisper-1")
    )


class TestReadiness:
    async def test_everything_in_place_is_ready_and_says_what_the_bot_will_do(self, db, world):
        agent = await published_agent(db, world.ctx, config={"record_audio": True})
        await a_worker(db, pools=["agent", "meeting"])
        await speech_to_text(db, world.ctx)

        readiness = await check(db, world.ctx, agent_id=agent.id, platform="google_meet")

        assert readiness.ready
        assert statuses(readiness) == {
            "sandbox": ("ok", "ready"),
            "workers": ("ok", "running"),
            "capacity": ("ok", "free"),
            "agent": ("ok", "answers"),
            "speech_to_text": ("ok", "ready"),
            "join": ("ok", "guest"),
        }

    async def test_what_a_bot_would_miss_is_a_warning_and_still_ready(self, db, world):
        agent = await published_agent(db, world.ctx, config={"record_audio": True})
        # A worker that stopped beating, and a live one serving other pools.
        await a_worker(db, pools=["meeting"], beat=datetime.now(UTC) - timedelta(minutes=5))
        await a_worker(db, pools=["agent"])

        readiness = await check(db, world.ctx, agent_id=agent.id)

        assert readiness.ready
        found = statuses(readiness)
        assert found["workers"] == ("warning", "none")
        assert found["speech_to_text"] == ("warning", "none")

    async def test_a_bot_that_does_not_record_needs_no_speech_to_text(self, db, world):
        agent = await published_agent(db, world.ctx, config={"record_audio": False})

        readiness = await check(db, world.ctx, agent_id=agent.id)

        assert statuses(readiness)["speech_to_text"] == ("ok", "not_recording")

    @pytest.mark.parametrize(
        ("problem", "code"),
        [
            ("disabled", "browser_disabled"),
            ("no_host", "no_host"),
            ("not_sandboxd", "not_sandboxd"),
        ],
    )
    async def test_no_sandboxd_host_blocks_a_send(self, db, world, monkeypatch, problem, code):
        if problem == "disabled":
            monkeypatch.setattr(settings, "BROWSER_SANDBOX_ENABLED", False)
        elif problem == "no_host":

            async def missing(self, ctx, connection_id, *, ensure_default=True):
                raise BadRequestError(message="No default connection")

            monkeypatch.setattr(SandboxConnectionService, "resolve", missing)
        else:
            row = await db.get(SandboxConnection, world.connection.id)
            assert row is not None
            row.base_url = None
            await db.flush()

        readiness = await check(db, world.ctx)

        assert not readiness.ready
        assert statuses(readiness)["sandbox"] == ("blocked", code)

    async def test_a_full_organization_or_deployment_blocks_a_send(self, db, world, monkeypatch):
        await join(db, world.ctx)
        await join(db, world.ctx, url="https://meet.google.com/bbb-cccc-ddd")

        readiness = await check(db, world.ctx)

        [capacity] = [item for item in readiness.checks if item.key == "capacity"]
        assert (capacity.status, capacity.code, capacity.limit) == (
            "blocked",
            "organization_full",
            2,
        )
        monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE_PER_ORG", 5)
        monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE", 2)

        readiness = await check(db, world.ctx)

        [capacity] = [item for item in readiness.checks if item.key == "capacity"]
        assert (capacity.code, capacity.limit) == ("deployment_full", 2)
        assert not readiness.ready

    async def test_an_agent_picked_must_be_published_with_valid_settings(self, db, world):
        draft = await an_agent(db, world.ctx)
        broken = await published_agent(db, world.ctx, config={"max_duration_minutes": -1})
        draft.visibility = "org"
        await db.flush()

        for agent, code in ((draft, "not_published"), (broken, "invalid_settings")):
            readiness = await check(db, world.ctx, agent_id=agent.id)
            assert statuses(readiness)["agent"] == ("blocked", code)
            assert not readiness.ready

    async def test_a_bot_that_answers_nothing_says_so_without_a_warning(
        self, db, world, monkeypatch
    ):
        quiet = await published_agent(db, world.ctx, config={"answer_in_chat": False})
        chatty = await published_agent(db, world.ctx, config={"answer_in_chat": True})

        assert statuses(await check(db, world.ctx, agent_id=quiet.id))["agent"] == (
            "ok",
            "transcribes_only",
        )
        monkeypatch.setattr(settings, "MEETING_CHAT_QUESTIONS_MAX", 0)
        assert statuses(await check(db, world.ctx, agent_id=chatty.id))["agent"] == (
            "ok",
            "transcribes_only",
        )

    async def test_without_an_agent_the_bot_goes_as_the_agenticos_agent_or_none(self, db, world):
        readiness = await check(db, world.ctx)

        # This organization has no AgenticOS agent: the bot only transcribes.
        assert statuses(readiness)["agent"] == ("ok", "transcribes_only")

    async def test_how_the_bot_joins_depends_on_the_platform_and_a_google_sign_in(self, db, world):
        assert statuses(await check(db, world.ctx, platform="teams"))["join"] == (
            "ok",
            "teams_guest",
        )
        db.add(
            BrowserSignIn(
                organization_id=world.ctx.organization_id,
                user_id=world.ctx.user_id,
                site="accounts.google.com",
                sealed_state="sealed",
            )
        )
        await db.flush()

        assert statuses(await check(db, world.ctx, platform="google_meet"))["join"] == (
            "ok",
            "guest",
        )
        await connect_google(db, world.ctx)
        assert statuses(await check(db, world.ctx, platform="google_meet"))["join"] == (
            "ok",
            "organization",
        )

    @pytest.mark.security
    async def test_only_a_member_reads_it_and_only_for_an_agent_they_may_run(self, db, world):
        nobody = AuthContext(user_id=None, organization_id=world.ctx.organization_id, role="")

        with pytest.raises(AuthorizationError):
            await check(db, nobody)
        viewer = AuthContext(
            user_id=world.ctx.user_id, organization_id=world.ctx.organization_id, role="viewer"
        )
        with pytest.raises(AuthorizationError):
            await check(db, viewer)
        with pytest.raises(NotFoundError):
            await check(db, world.ctx, agent_id=uuid.uuid4())
