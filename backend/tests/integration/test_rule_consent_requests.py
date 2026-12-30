"""Asking those who decide approvals for a consent the asker may not give."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
)
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.custom_role import CustomRole
from app.db.models.notification import Notification
from app.db.models.notification_delivery import NotificationDelivery
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowVersion
from app.schemas.tool_rules import RuleConsentRequested
from app.services import notification_delivery
from app.services.authz import PrincipalService
from app.services.notification_center import NotificationCenterService
from app.services.notification_delivery import NotificationDeliveryService
from app.services.rule_consent_requests import RuleConsentRequestService
from app.services.web_push import PushOutcome
from tests.integration.test_notification_delivery import _sent
from tests.integration.test_tool_rule_reach import OUTSIDE, READING, World
from tests.integration.test_tool_rule_reach import _builtins_loaded as _builtins_loaded
from tests.integration.test_tool_rule_reach import world as world

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _creator(world: World) -> AuthContext:
    """Somebody who has routines and decides no approvals."""
    return AuthContext(
        user_id=await world.person("builder"), organization_id=world.org.id, role="builder"
    )


async def _ask(world: World, ctx: AuthContext, trigger: AgentTrigger) -> RuleConsentRequested:
    return await RuleConsentRequestService(world.db).for_routine(ctx, trigger.agent_id, trigger.id)


async def _ask_about(
    world: World, ctx: AuthContext, version: WorkflowVersion
) -> RuleConsentRequested:
    return await RuleConsentRequestService(world.db).for_workflow(
        ctx, version.workflow_id, version.id
    )


async def _notices(world: World) -> dict[uuid.UUID, Notification]:
    rows = await world.db.scalars(
        select(Notification).where(Notification.event_type == "rule_consent_requested")
    )
    return {row.recipient_user_id: row for row in rows}


async def _approver(world: World, *permissions: Perm) -> tuple[uuid.UUID, CustomRole]:
    """A member who decides approvals, and holds these as well."""
    held = (Perm.APPROVALS_DECIDE, *permissions)
    role = CustomRole(
        organization_id=world.org.id,
        name="Approver",
        permissions={perm.value: Scope.ALL.value for perm in held},
    )
    user = User(email=f"{uuid.uuid4().hex}@example.com", is_active=True)
    world.db.add_all([role, user])
    await world.db.flush()
    world.db.add(
        OrganizationMember(
            organization_id=world.org.id,
            user_id=user.id,
            role=CUSTOM_ROLE,
            custom_role_id=role.id,
        )
    )
    await world.db.flush()
    return user.id, role


async def _asked_for(world: World, kind: str) -> Agent | Workflow:
    """Ask for a consent to a tool of this. Answers what its list is opened through."""
    await world.rule()
    if kind == "routine":
        ctx = await _creator(world)
        await _ask(world, ctx, await world.routine(creator=ctx.user_id))
        return world.agent
    editor = await world.holding(Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_EDIT)
    version = await world.workflow()
    await _ask_about(world, editor, version)
    workflow = await world.db.get(Workflow, version.workflow_id)
    assert workflow is not None
    return workflow


async def _inbox(
    world: World, reader: uuid.UUID, organization: Organization | None = None
) -> list[str]:
    ctx = await PrincipalService(world.db).for_member(
        organization_id=(organization or world.org).id, user_id=reader
    )
    assert ctx is not None
    rows, _gates, _cursor = await NotificationCenterService(world.db).list_inbox(
        ctx, after=None, limit=10
    )
    return [row.event_type for row in rows]


async def _audited(world: World) -> list[AppAdminAuditLog]:
    rows = await world.db.scalars(
        select(AppAdminAuditLog).where(AppAdminAuditLog.action == "tool_rule.consent_requested")
    )
    return list(rows)


async def _send(world: World, reader: uuid.UUID, channel: str) -> str:
    """Deliver the reader's notice through this channel, and say what came of it."""
    notice = (await _notices(world))[reader]
    await world.db.execute(
        delete(NotificationDelivery).where(NotificationDelivery.notification_id == notice.id)
    )
    now = datetime.now(UTC)
    delivery = NotificationDelivery(
        notification_id=notice.id, channel=channel, attempts=1, claimed_at=now
    )
    world.db.add(delivery)
    await world.db.flush()
    push = AsyncMock(return_value=PushOutcome(sent=1, gone=0, failed=0))
    with (
        patch.object(notification_delivery, "get_email_service", new=_sent()),
        patch.object(notification_delivery.PushService, "send", new=push),
        patch.object(
            notification_delivery.NotificationRouteService,
            "deliver",
            new=AsyncMock(return_value="sent"),
        ),
    ):
        return await NotificationDeliveryService(world.db).send_and_settle(
            delivery.id, claimed_at=now
        )


@pytest.mark.parametrize("kind", ["routine", "workflow"])
class TestWhoReadsIt:
    """Whoever was asked, for as long as they could still answer."""

    async def test_who_still_can(self, world: World, kind: str) -> None:
        reader, _role = await _approver(world, Perm.AGENTS_VIEW, Perm.WORKFLOWS_VIEW)

        await _asked_for(world, kind)

        assert await _inbox(world, reader) == ["rule_consent_requested"]
        for channel in ("email", "push", "slack"):
            assert await _send(world, reader, channel) == "sent"

    @pytest.mark.parametrize("lost", ["the-decision", "the-resource"])
    async def test_not_who_lost(self, world: World, kind: str, lost: str) -> None:
        held = (Perm.APPROVALS_DECIDE, Perm.AGENTS_VIEW, Perm.WORKFLOWS_VIEW)
        reader, role = await _approver(world, *held[1:])
        await _asked_for(world, kind)

        opens = Perm.AGENTS_VIEW if kind == "routine" else Perm.WORKFLOWS_VIEW
        gone = Perm.APPROVALS_DECIDE if lost == "the-decision" else opens
        role.permissions = {perm.value: Scope.ALL.value for perm in held if perm is not gone}
        await world.db.flush()

        assert await _inbox(world, reader) == []
        for channel in ("email", "push", "slack"):
            assert await _send(world, reader, channel) == "skipped"

    async def test_nobody_once_it_is_gone(self, world: World, kind: str) -> None:
        await world.db.delete(await _asked_for(world, kind))
        await world.db.flush()

        assert world.ctx.user_id is not None
        assert await _inbox(world, world.ctx.user_id) == []

    async def test_an_app_admin_from_any_organization(self, world: World, kind: str) -> None:
        admin = await world.person("member")
        account = await world.db.get(User, admin)
        assert account is not None
        account.is_app_admin = True
        await _asked_for(world, kind)
        other = Organization(
            name="Other", slug=f"other-{uuid.uuid4().hex[:8]}", created_by_user_id=admin
        )
        world.db.add(other)
        await world.db.flush()
        world.db.add(OrganizationMember(organization_id=other.id, user_id=admin, role="member"))
        await world.db.flush()

        assert await _inbox(world, admin) == ["rule_consent_requested"]
        assert await _inbox(world, admin, other) == ["rule_consent_requested"]


async def test_a_notice_that_names_nothing_is_not_shown(world: World) -> None:
    assert world.ctx.user_id is not None
    await _asked_for(world, "routine")
    notice = (await _notices(world))[world.ctx.user_id]
    notice.render_context = {**(notice.render_context or {}), "resource_id": "unknown"}
    await world.db.flush()

    assert await _inbox(world, world.ctx.user_id) == []


class TestWhoIsAsked:
    async def test_everybody_who_decides_approvals_and_can_open_the_agent(
        self, world: World
    ) -> None:
        admin = await world.person("admin")
        await world.person("viewer")
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule(when=OUTSIDE)

        answer = await _ask(world, ctx, trigger)

        assert (answer.asked, answer.already_asked) == (2, False)
        notices = await _notices(world)
        assert notices.keys() == {world.ctx.user_id, admin}
        notice = notices[admin]
        asker = await world.db.get(User, ctx.user_id)
        assert asker is not None
        assert notice.summary == (
            f"{asker.email} asks you to let these tools run without asking in the "
            "routine Report: send"
        )
        assert notice.context_url is not None
        assert notice.context_url.startswith(f"/routines?routine={trigger.id}")
        assert "acme.com" not in str(notice.render_context)
        [entry] = await _audited(world)
        assert (entry.actor_user_id, entry.target_type) == (ctx.user_id, "agent")
        assert entry.target_id == str(trigger.agent_id)
        assert entry.details == {"trigger_id": str(trigger.id), "tools": ["send"], "asked": 2}

    async def test_a_workflow(self, world: World) -> None:
        editor = await world.holding(Perm.WORKFLOWS_VIEW, Perm.WORKFLOWS_EDIT)
        version = await world.workflow("Mails")
        await world.rule()

        assert (await _ask_about(world, editor, version)).asked == 1

        [notice] = (await _notices(world)).values()
        assert notice.recipient_user_id == world.ctx.user_id
        assert "in the workflow Mails: send" in notice.summary
        assert notice.context_url is not None
        assert notice.context_url.startswith(
            f"/workflows/{version.workflow_id}?rules={version.id}&org="
        )
        [entry] = await _audited(world)
        assert (entry.target_type, entry.target_id) == ("workflow", str(version.workflow_id))
        assert entry.details is not None and entry.details["version_id"] == str(version.id)

    async def test_a_routine_without_a_name_goes_by_its_agents(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(None, creator=ctx.user_id)
        await world.rule()

        await _ask(world, ctx, trigger)

        [notice] = (await _notices(world)).values()
        assert "in the routine Reporter: send" in notice.summary

    async def test_not_who_decides_approvals_but_cannot_open_the_agent(self, world: World) -> None:
        await _approver(world)
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()

        await _ask(world, ctx, trigger)

        assert (await _notices(world)).keys() == {world.ctx.user_id}

    async def test_nobody_who_could_answer(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()
        owner = await world.db.get(User, world.ctx.user_id)
        assert owner is not None
        owner.is_active = False
        await world.db.flush()

        with pytest.raises(BadRequestError) as refused:
            await _ask(world, ctx, trigger)

        assert refused.value.details == {"reason": "nobody"}
        assert await _audited(world) == []


class TestOnceADay:
    async def test_the_same_list_is_asked_about_once(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()
        await _ask(world, ctx, trigger)

        again = await _ask(world, ctx, trigger)

        assert (again.asked, again.already_asked) == (0, True)
        assert len(await _audited(world)) == 1

    async def test_a_changed_list_is_asked_about_again(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()
        await _ask(world, ctx, trigger)
        await world.rule(world.about_mail | {"tool": "read"})

        assert (await _ask(world, ctx, trigger)).asked == 1

    async def test_so_many_an_hour(self, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR", 1)
        ctx = await _creator(world)
        first = await world.routine("First", creator=ctx.user_id)
        second = await world.routine("Second", creator=ctx.user_id)
        await world.rule()
        await _ask(world, ctx, first)

        with pytest.raises(RateLimitError) as refused:
            await _ask(world, ctx, second)

        assert refused.value.details["retry_after_seconds"] > 0


class TestWhatIsRefused:
    async def _reason(self, world: World, ctx: AuthContext, trigger: AgentTrigger) -> str:
        with pytest.raises(BadRequestError) as refused:
            await _ask(world, ctx, trigger)
        assert await _notices(world) == {}
        return refused.value.details["reason"]

    async def test_somebody_who_can_consent_alone(self, world: World) -> None:
        trigger = await world.routine()
        await world.rule()

        assert await self._reason(world, world.ctx, trigger) == "can_consent"

    @pytest.mark.parametrize("decides", [True, False])
    async def test_an_organization_that_lets_nobody(self, world: World, decides: bool) -> None:
        ctx = world.ctx if decides else await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()
        world.org.chat_may_waive_approvals = False
        await world.db.flush()

        assert await self._reason(world, ctx, trigger) == "organization"

    async def test_a_reminder_only_its_creator_can_open(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id, one_shot=True)
        await world.rule()

        assert await self._reason(world, ctx, trigger) == "one_shot"

    @pytest.mark.parametrize("rule", [None, {"decision": "deny"}, {"every_time": True}])
    async def test_a_list_nobody_can_consent_to(
        self, world: World, rule: dict[str, object] | None
    ) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        if rule is not None:
            await world.rule(**rule)

        assert await self._reason(world, ctx, trigger) == "nothing_to_ask"

    async def test_what_has_its_consent_already(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()
        await world.consent(trigger)

        assert await self._reason(world, ctx, trigger) == "nothing_to_ask"

    async def test_a_tool_the_routine_no_longer_has(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()
        await world.consent(trigger)
        trigger.prompt = "Only read the mail"
        world.mail.last_tools = [READING]
        await world.db.flush()

        assert await self._reason(world, ctx, trigger) == "nothing_to_ask"

    async def test_a_key_asks_for_nobody(self, world: World) -> None:
        ctx = await _creator(world)
        trigger = await world.routine(creator=ctx.user_id)
        await world.rule()

        with pytest.raises(AuthorizationError):
            await _ask(world, replace(ctx, api_key_id=uuid.uuid4()), trigger)

    async def test_somebody_elses_routine_is_not_found(self, world: World) -> None:
        trigger = await world.routine()
        await world.rule()

        with pytest.raises(NotFoundError):
            await _ask(world, await _creator(world), trigger)

    async def test_a_workflow_the_caller_only_sees(self, world: World) -> None:
        version = await world.workflow()
        await world.rule()

        with pytest.raises(AuthorizationError):
            await _ask_about(world, await world.holding(Perm.WORKFLOWS_VIEW), version)
