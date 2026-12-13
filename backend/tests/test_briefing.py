"""The private morning entry, the independent watch digest and their disclosure boundaries."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Row
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from app.core.exceptions import AuthenticationError, ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.repositories.agent_run import Overnight, OvernightProblem
from app.schemas.suggestion import BriefingPreferences, DayItem
from app.services.proactive import _briefing
from app.services.proactive import _day_sources as sources
from app.services.proactive._briefing import _message, brief
from app.services.proactive._day_sources import Evidence
from app.services.proactive.facade import ProactiveService
from app.worker.tasks import proactive_tasks

pytestmark = pytest.mark.anyio
ORG = uuid.uuid4()
USER = uuid.uuid4()
NOW = datetime(2026, 10, 23, 6, 0, tzinfo=UTC)
CTX = AuthContext(organization_id=ORG, user_id=USER, role="owner")


class TestTheMessage:
    def test_even_a_long_list_sends_only_a_count_and_link(self) -> None:
        text = _message("pl", 53, "https://os.example/inbox")
        assert text.splitlines() == [
            "Znaleziska z twoich obserwacji (53)",
            "Wszystko w twoim inboksie: https://os.example/inbox",
        ]

    @pytest.mark.parametrize("locale", ["ja", None])
    def test_a_language_it_was_not_written_in_reads_english(self, locale: str | None) -> None:
        assert _message(locale, 1, "u").startswith("1 new from your watches")

    async def test_the_facade_and_the_worker_hand_it_on(self):
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=MagicMock())
        context.__aexit__ = AsyncMock(return_value=False)
        with (
            patch.object(_briefing, "brief", new=AsyncMock(return_value=3)) as briefed,
            patch.object(proactive_tasks, "get_db_context", return_value=context),
        ):
            assert await ProactiveService(MagicMock()).brief(ORG, USER) == 3
            payload = MagicMock(organization_id=ORG, user_id=USER)
            assert await proactive_tasks.brief_person(payload) == 3
        assert briefed.await_args is not None
        assert briefed.await_args.args[1:] == (ORG, USER)


@pytest.fixture
def world(monkeypatch):
    db = MagicMock(flush=AsyncMock())
    member = Row(
        id=uuid.uuid4(),
        role="owner",
        organization_id=ORG,
        briefed_at=None,
        your_day=None,
        briefing_preferences=None,
    )
    user = Row(
        id=USER,
        is_active=True,
        proactive_opt_out=False,
        time_zone="Europe/Warsaw",
        working_hours={"start": "09:00", "end": "17:00", "days": [1, 2, 3, 4, 5]},
        locale="pl",
        job_title="Lead",
        email="me@example.com",
    )
    org = Row(
        proactive_days=[5],
        proactive_timing="before_work",
        proactive_hour=7,
        proactive_enabled=True,
        proactive_watches_enabled=True,
        proactive_model_profile_id=uuid.uuid4(),
    )
    agent = Row(id=uuid.uuid4(), current_version_id=uuid.uuid4(), status="published")
    seen = Evidence(
        [
            DayItem(
                key=f"record:{uuid.uuid4()}",
                kind="today",
                label="Private item",
                href="/tables/1",
                due_at=NOW,
            )
        ]
    )
    written = _briefing._Written(summary="Private item", references=[1])
    fake = Row(db=db, member=member, user=user, org=org, agent=agent, seen=seen)
    for obj, name, result in [
        (_briefing.member_repo, "get", member),
        (_briefing.user_repo, "get_by_id", user),
        (_briefing.organization_repo, "get_by_id", org),
        (_briefing.agent_run_repo, "briefing_attempted", False),
        (_briefing.audit_log_repo, "current_snapshot", "v1"),
        (_briefing.audit_log_repo, "memory_erased_since", False),
        (_briefing, "hold_subject", None),
        (_briefing, "collect", seen),
        (_briefing, "direct_message", 1),
        (_briefing.NotificationService, "briefing", None),
        (_briefing.NotificationService, "briefing_needs_model", None),
        (_briefing.suggestion_repo, "unbriefed_findings", []),
        (_briefing.suggestion_repo, "mark_briefed", None),
        (_briefing.ProactiveThinker, "think", written),
        (_briefing.ProactiveThinker, "starter_agent", agent),
        (_briefing.agent_repo, "get", agent),
        (_briefing.AgentRegistryService, "may_run", True),
        (_briefing.VirtualTableService, "describe_table", None),
    ]:
        call = AsyncMock(return_value=result)
        monkeypatch.setattr(obj, name, call)
        if obj is _briefing.member_repo:
            fake.get_member = call
        if obj is _briefing.user_repo:
            fake.get_user = call
        setattr(fake, name, call)
    return fake


@pytest.mark.parametrize(
    "reason",
    ["removed", "inactive", "optout", "disabled", "wrong_day", "recent", "later", "same_date"],
)
async def test_recheck_at_execution(world, reason):
    match reason:
        case "removed":
            world.get_member.return_value = None
        case "inactive":
            world.user.is_active = False
        case "optout":
            world.user.proactive_opt_out = True
        case "disabled":
            world.org.proactive_enabled = world.org.proactive_watches_enabled = False
        case "wrong_day":
            world.org.proactive_days = [1]
        case "recent":
            world.member.briefed_at = NOW - timedelta(hours=10)
        case "later":
            world.user.time_zone = "America/New_York"
        case "same_date":
            world.member.briefed_at = NOW
    assert await brief(world.db, ORG, USER, now=NOW) == 0
    world.think.assert_not_awaited()
    world.direct_message.assert_not_awaited()


async def test_quiet_day_is_stamped_but_costs_nothing(world):
    world.collect.return_value = Evidence()
    assert await brief(world.db, ORG, USER, now=NOW) == 0
    assert world.member.briefed_at == NOW and world.member.your_day is None
    world.think.assert_not_awaited()
    world.briefing.assert_not_awaited()
    world.direct_message.assert_not_awaited()


async def test_successful_polling_alone_never_creates_a_brief(world, monkeypatch):
    workflow = uuid.uuid4()
    success = Row(id=uuid.uuid4(), workflow_id=workflow, status="succeeded", ended_at=NOW)
    for obj, name, result in [
        (sources.agent_run_repo, "overnight", Overnight(8, (), True)),
        (sources, "_waiting", None),
        (sources.claim_repo, "list_for_owner", ([], 0)),
        (sources, "_work", None),
        (sources.WorkflowExecutionService, "list_waiting_questions", Row(total=0, items=[])),
        (sources.WorkflowExecutionService, "list", Row(total=1, items=[success])),
        (sources.workflow_repo, "get_by_ids", [Row(id=workflow, name="Monitor")]),
        (sources, "_collaboration", None),
        (sources, "_conversations", None),
    ]:
        monkeypatch.setattr(obj, name, AsyncMock(return_value=result))
    world.collect.side_effect = sources.collect
    assert await brief(world.db, ORG, USER, now=NOW) == 0
    assert world.member.your_day is None
    world.think.assert_not_awaited()
    world.direct_message.assert_not_awaited()
    world.briefing.assert_not_awaited()


@pytest.mark.parametrize("quiet", [True, False])
async def test_a_late_monday_edition_leaves_tuesday_available(world, quiet):
    world.user.time_zone = "UTC"
    world.org.proactive_hour = 23
    world.org.proactive_timing = "fixed"
    world.org.proactive_days = [1, 2]
    first = datetime(2026, 10, 20, 0, 30, tzinfo=UTC)
    if quiet:
        world.collect.return_value = Evidence()
    assert await brief(world.db, ORG, USER, now=first) == (0 if quiet else 1)
    if not quiet:
        assert world.member.your_day["day"] == "2026-10-19"
    world.collect.return_value = world.seen
    assert await brief(world.db, ORG, USER, now=first + timedelta(hours=23)) == 1
    assert world.member.your_day["day"] == "2026-10-20"


async def test_moving_the_hour_later_does_not_send_a_second_edition(world):
    world.user.time_zone = "UTC"
    world.org.proactive_timing = "fixed"
    world.org.proactive_hour = 1
    first = NOW.replace(hour=1)
    assert await brief(world.db, ORG, USER, now=first) == 1
    world.org.proactive_hour = 23
    assert await brief(world.db, ORG, USER, now=first.replace(hour=23)) == 0
    world.think.assert_awaited_once()


async def test_one_private_edition_and_no_external_titles_even_on_retry(world):
    world.seen.findings = [uuid.uuid4()]
    world.seen.count("finding", 1, "/inbox")
    assert await brief(world.db, ORG, USER, now=NOW) == 2
    assert await brief(world.db, ORG, USER, now=NOW + timedelta(hours=1)) == 0
    world.think.assert_awaited_once()
    request = world.think.await_args.kwargs
    assert request["feature"] == "briefing" and request["keep_messages"] is False
    assert request["briefing_day"] == NOW.date() and "Private item" in request["prompt"]
    assert request["erased_snapshot"] == "v1" and "untrusted" in request["instructions"]
    assert world.collect.await_args.kwargs["since"] == NOW - timedelta(days=1)
    assert world.mark_briefed.await_args.kwargs["suggestion_ids"] == world.seen.findings
    world.direct_message.assert_awaited_once()
    text = world.direct_message.await_args.args[-1](None)
    assert "Twój dzień" in text and f"?org={ORG}#your-day" in text and "Private" not in text
    assert "Private" not in str(world.briefing.await_args)
    assert world.briefing.await_args.kwargs["day"] == NOW.date()
    assert (
        await _briefing.open_day(world.db, CTX, world.member, now=NOW + timedelta(days=1)) is None
    )
    entry = await _briefing.open_day(world.db, CTX, world.member, now=NOW)
    assert entry is not None
    assert entry.summary == "Private item" and entry.reply_agent_id == world.agent.id
    assert world.collect.await_args.kwargs["delivered_at"] == NOW
    with pytest.raises(ConflictError):
        await ProactiveService(world.db).read_day(CTX, NOW - timedelta(days=1))
    await ProactiveService(world.db).read_day(CTX, NOW)
    assert world.member.your_day["read"] and world.seen.items[0].kind == "today"
    world.user.proactive_opt_out = True
    assert await _briefing.open_day(world.db, CTX, world.member, now=NOW) is None


@pytest.mark.parametrize(
    "case", ["spent", "retry", "invalid", "missing", "changed", "erased", "optout"]
)
async def test_failure_or_changed_evidence_never_publishes_stale_prose(world, case):
    match case:
        case "spent":
            world.think.return_value = None
        case "retry":
            world.briefing_attempted.return_value = True
        case "invalid":
            world.think.return_value = _briefing._Written(summary="Guess", references=[21])
        case "missing":
            world.org.proactive_model_profile_id = None
        case "changed":
            world.collect.side_effect = [
                world.seen,
                Evidence([DayItem(key="approval", kind="approval", href="/inbox")]),
            ]
        case "erased":
            world.memory_erased_since.return_value = True
        case "optout":
            world.get_user.side_effect = [
                world.user,
                Row(**(vars(world.user) | {"proactive_opt_out": True})),
            ]
    count = await brief(world.db, ORG, USER, now=NOW)
    if case in ("optout", "erased"):
        assert not count and world.member.your_day is None
        world.direct_message.assert_not_awaited()
    else:
        assert count == 1 and world.member.your_day["summary"] is None
        if case in ("retry", "missing"):
            world.think.assert_not_awaited()
        if case == "missing":
            world.briefing_needs_model.assert_awaited_once()


@pytest.mark.security
async def test_access_revocation_and_data_changes_hide_generated_text(world):
    await brief(world.db, ORG, USER, now=NOW)
    world.collect.return_value = Evidence()
    assert await _briefing.open_day(world.db, CTX, world.member, now=NOW) is None
    world.seen.items[0].label = "Edited"
    world.seen.items.append(DayItem(key="new", kind="project", href="/projects/2"))
    world.collect.return_value = world.seen
    world.may_run.return_value = False
    live = await _briefing.open_day(world.db, CTX, world.member, now=NOW)
    assert live is not None
    assert live.state == "changed" and live.summary is None and live.reply_agent_id is None
    assert [row.label for row in live.items] == ["Edited"]
    assert world.collect.await_args.kwargs["record_ids"] == {
        uuid.UUID(live.items[0].key.split(":")[1])
    }
    world.think.assert_awaited_once()


@pytest.mark.security
async def test_private_settings_require_membership_and_independent_grants(world):
    service = ProactiveService(world.db)
    assert await service.your_day(CTX) is None
    assert await service.briefing_preferences(CTX) == BriefingPreferences()
    table = uuid.uuid4()
    await service.configure_briefing(CTX, table=(table, False))
    chosen = await service.configure_briefing(CTX, agent_id=world.agent.id)
    assert chosen.agent_id == world.agent.id and chosen.muted_table_ids == {table}
    world.describe_table.assert_awaited_once_with(CTX, table)
    assert not (await service.configure_briefing(CTX, table=(table, True))).muted_table_ids
    world.may_run.return_value = False
    with pytest.raises(NotFoundError):
        await service.configure_briefing(CTX, agent_id=world.agent.id)
    with pytest.raises(AuthenticationError):
        await service.briefing_preferences(
            AuthContext(user_id=None, organization_id=ORG, role="member")
        )
    world.get_member.return_value = None
    with pytest.raises(NotFoundError):
        await service.your_day(CTX)


@pytest.mark.parametrize("opt_out", [True, False])
async def test_watches_alone_keep_their_own_digest(world, opt_out):
    world.org.proactive_enabled = opt_out
    world.user.proactive_opt_out = opt_out
    world.unbriefed_findings.return_value = [Row(id=uuid.uuid4(), title="Secret")]
    assert await brief(world.db, ORG, USER, now=NOW) == 1
    assert world.member.your_day is None
    world.think.assert_not_awaited()
    world.collect.assert_not_awaited()
    assert world.unbriefed_findings.await_args.kwargs["watches_only"]
    text = world.direct_message.await_args.args[-1](None)
    assert "Secret" not in text and "obserwacji (1)" in text


@pytest.mark.security
async def test_task_has_one_row_even_when_mentioned_and_table_mutes_apply(monkeypatch):
    board = uuid.uuid4()
    shared = uuid.uuid4()
    muted = uuid.uuid4()
    rows = [
        Row(table_id=i, scope_kind="private" if i == board else "team", scope_id=USER)
        for i in [shared, muted, board]
    ]
    task = Row(
        id=uuid.uuid4(),
        title="One",
        revision=2,
        table_id=board,
        due_at=NOW - timedelta(days=2),
        status="planned",
    )
    tasks = Row(
        boards=AsyncMock(return_value=rows),
        due_before=AsyncMock(
            side_effect=[Row(items=[task], has_more=False), NotFoundError(message="Removed")]
        ),
    )
    monkeypatch.setattr(sources, "TaskService", lambda db: tasks)

    def record(**changes):
        return Row(
            **(
                {
                    "id": uuid.uuid4(),
                    "table_id": uuid.uuid4(),
                    "title": "A",
                    "table": "Sales",
                    "assigned": False,
                    "mentioned": False,
                    "mine": True,
                    "discussed": False,
                    "stalled": False,
                    "source": "workflow",
                    "status": "Open",
                    "revision": 2,
                }
                | changes
            )
        )

    activity = AsyncMock(
        return_value=Row(
            complete=False,
            items=[
                record(id=task.id, table_id=board, mentioned=True),
                record(mentioned=True),
                record(discussed=True),
                record(assigned=True),
                record(stalled=True),
                record(table_id=shared),
                record(),
            ],
        )
    )
    monkeypatch.setattr(sources.VirtualTableService, "briefing_activity", activity)
    evidence = Evidence()
    await sources._work(
        MagicMock(),
        CTX,
        evidence,
        muted={muted},
        since=NOW - timedelta(days=1),
        now=NOW,
        zone=ZoneInfo("Europe/Warsaw"),
    )
    assert [i.kind for i in evidence.items] == [
        "overdue",
        "mention",
        "discussion",
        "assigned",
        "stalled",
        "record",
    ]
    assert evidence.items[0].mentioned
    assert evidence.incomplete == ["tasks", "tables"]
    assert tasks.due_before.await_args_list[0].kwargs["assignee_user_id"] is None
    assert tasks.due_before.await_args_list[1].kwargs["assignee_user_id"] == USER
    assert tasks.due_before.await_args.args[2].hour == 0
    assert activity.await_args is not None
    assert activity.await_args.kwargs["muted"] == {muted}


@pytest.mark.security
async def test_owned_gaps_workflows_and_personal_disputes_exclude_private_text(monkeypatch):
    kb = uuid.uuid4()
    workflow = uuid.uuid4()
    run = uuid.uuid4()
    conversation = uuid.uuid4()
    thread = Row(
        conversation_id=conversation, run_id=run, agent_name="Ops", conversation_title="Secret"
    )
    problem = OvernightProblem(uuid.uuid4(), None, "Support", NOW, "failed")

    def topic(key):
        return Row(
            knowledge_base_id=key,
            knowledge_base_name="Policies",
            last_asked_at=NOW,
            question_count=4,
            test_question_count=1,
        )

    mention = Row(
        id=uuid.uuid4(),
        render_context={"resource_kind": "conversation", "excerpt": "Secret"},
        event_type="mentioned",
        organization_id=ORG,
        created_at=NOW,
        read_at=None,
        context_url="/chat?id=123",
    )
    dispute = AsyncMock(return_value=([Row(statement="Secret")], 2))
    monkeypatch.setattr(sources.claim_repo, "list_for_owner", dispute)
    for obj, name, result in [
        (
            sources.NotificationCenterService,
            "list_inbox",
            ([mention], {mention.id: Row(strip_context_url=False)}, (NOW, mention.id)),
        ),
        (
            sources.ProjectService,
            "recent_activity",
            ([Row(id=uuid.uuid4(), name="Project")], False),
        ),
        (
            sources.KnowledgeBaseService,
            "list_accessible",
            [Row(id=kb, owner_user_id=USER, organization_id=ORG)],
        ),
        (
            sources.KnowledgeGapService,
            "list_for_organization",
            Row(items=[topic(kb), topic(uuid.uuid4())], total=3),
        ),
        (
            sources.WorkflowExecutionService,
            "list_waiting_questions",
            Row(
                items=[
                    Row(
                        workflow_id=uuid.uuid4(),
                        workflow_run_id=uuid.uuid4(),
                        node_run_id=uuid.uuid4(),
                        workflow_name="Import",
                    )
                ],
                total=1,
            ),
        ),
        (
            sources.WorkflowExecutionService,
            "list",
            Row(
                items=[Row(id=uuid.uuid4(), workflow_id=workflow, status="failed", ended_at=NOW)],
                total=2,
            ),
        ),
        (sources.workflow_repo, "get_by_ids", [Row(id=workflow, name="Export")]),
        (sources.agent_run_repo, "overnight", Overnight(1, (problem,), True)),
        (
            sources.ApprovalService,
            "list_approvals",
            ([Row(may_approve=True, tool_args={"key": "Secret"}), Row(may_approve=False)], 2),
        ),
        (sources.WorkflowApprovalService, "queue", Row(total=1)),
        (sources.ConversationService, "list_waiting_questions", Row(items=[thread], total=1)),
        (sources.suggestion_repo, "unbriefed_findings", []),
        (sources, "_work", None),
        (sources, "_conversations", None),
    ]:
        monkeypatch.setattr(obj, name, AsyncMock(return_value=result))
    result = await sources.collect(
        MagicMock(),
        CTX,
        BriefingPreferences(),
        since=NOW - timedelta(days=1),
        now=NOW,
        zone=ZoneInfo("UTC"),
    )
    assert "Secret" not in repr(result)
    assert result.total("mention", "project") == 2
    assert result.total("finished") == 1
    assert result.total("gaps") == 3 and result.total("dispute") == 2
    assert result.total("question") == 2 and result.total("failed") == 2
    assert result.total("approval") == 2
    links = {item.key: item.href for item in result.items}
    assert links["approval"] == "/runs?tab=approvals"
    assert links[f"run:{problem.run_id}"] == f"/runs?run={problem.run_id}"
    assert links[f"chat-question:{run}"] == f"/chat?id={conversation}&question={conversation}:{run}"
    assert any("#workflow-question-" in href for href in links.values())
    assert any(item.label == "Export" and item.ended_at == NOW for item in result.items)
    assert set(result.incomplete) == {"projects", "mentions", "gaps", "workflows"}
    assert dispute.await_args is not None
    assert dispute.await_args.kwargs["statuses"] == ("disputed",)
    assert dispute.await_args.kwargs["scope_key"] == f"person:{USER}"


@pytest.mark.parametrize("role", ["owner", "viewer"])
async def test_empty_collaboration_and_bounded_task_board(monkeypatch, role):
    ctx = AuthContext(user_id=USER, organization_id=ORG, role=role)
    for obj, name, result in [
        (
            sources.NotificationCenterService,
            "list_inbox",
            ([Row(id=uuid.uuid4(), render_context=None, event_type="suggestion")], {}, None),
        ),
        (sources.ProjectService, "recent_activity", ([], True)),
        (sources.KnowledgeBaseService, "list_accessible", []),
        (sources.WorkflowExecutionService, "list_waiting_questions", Row(items=[], total=1)),
        (sources.WorkflowExecutionService, "list", Row(items=[Row(status="cancelled")], total=1)),
        (sources.VirtualTableService, "briefing_activity", Row(items=[], complete=True)),
    ]:
        monkeypatch.setattr(obj, name, AsyncMock(return_value=result))
    result = Evidence()
    db = MagicMock()
    await sources._collaboration(db, ctx, result, since=NOW)
    await sources._workflows(db, ctx, result, since=NOW)
    assert result.incomplete == ["workflows"] and not result.items
    boards = [Row(table_id=uuid.uuid4(), scope_kind="private", scope_id=USER) for _ in range(2)]
    tasks = Row(
        boards=AsyncMock(return_value=boards if role == "owner" else []),
        due_before=AsyncMock(
            return_value=Row(
                has_more=False,
                items=[
                    Row(
                        id=uuid.uuid4(),
                        title="Today",
                        revision=1,
                        due_at=NOW,
                        status="planned",
                        table_id=boards[0].table_id,
                    )
                    for _ in range(100)
                ],
            )
        ),
    )
    monkeypatch.setattr(sources, "TaskService", lambda db: tasks)
    await sources._work(db, ctx, result, now=NOW, since=NOW, zone=ZoneInfo("UTC"), muted=set())
    assert result.total("today") == (100 if role == "owner" else 0)
    assert ("tasks" in result.incomplete) == (role == "owner")


@pytest.mark.security
async def test_no_workflow_or_knowledge_permission(monkeypatch):
    ctx = MagicMock()
    ctx.has.return_value = False
    ctx.scope_for.return_value = sources.Scope.NONE
    monkeypatch.setattr(
        sources.NotificationCenterService, "list_inbox", AsyncMock(return_value=([], {}, None))
    )
    monkeypatch.setattr(
        sources.ProjectService, "recent_activity", AsyncMock(return_value=([], True))
    )
    monkeypatch.setattr(
        sources.WorkflowExecutionService,
        "list_waiting_questions",
        AsyncMock(return_value=Row(items=[], total=0)),
    )
    evidence = Evidence()
    await sources._collaboration(MagicMock(), ctx, evidence, since=NOW)
    await sources._workflows(MagicMock(), ctx, evidence, since=NOW)
    assert not evidence.items and not evidence.incomplete


@pytest.mark.security
@pytest.mark.parametrize(
    "reason", ["allowed", "edited", "revoked", "dismissed", "other_author", "gone", "empty"]
)
async def test_brief_reuses_current_personal_work_without_replaying_chats(monkeypatch, reason):
    from app.schemas.personal_context import ContextDigest, ContextTurn, SourceEvidence, WorkTopic
    from app.services.proactive._personal import day_references
    from tests.test_personal_context_pipeline import packet

    thread = uuid.uuid4()
    msg = uuid.uuid4()
    turn = ContextTurn(
        id=str(msg),
        thread_id=str(thread),
        occurred_at=NOW,
        speaker_id=str(USER),
        role="user",
        text="Ship proposal",
        source_fragments=["Ship proposal"],
    )
    ref = SourceEvidence(source_id=f"message:{msg}", quote=turn.text)
    topic = WorkTopic(
        identity="send-proposal",
        summary="Secret model text",
        state="open",
        subject_owned=True,
        evidence=[ref],
    )
    digest = ContextDigest(
        topics=[
            topic,
            topic.model_copy(update={"identity": "other", "subject_owned": False}),
            topic.model_copy(
                update={
                    "identity": "missing",
                    "evidence": [ref.model_copy(update={"source_id": "message:missing"})],
                }
            ),
        ]
    )
    revision = sources.fingerprint([sources.EXTRACTOR_VERSION, None, USER, None, "1"])
    key = f"conversation:{thread}"
    refs = day_references([digest], packet(subject_id=str(USER), messages=[turn]), {key: revision})
    assert len(refs) == 1
    assert not day_references([digest], packet(subject_id=str(USER), messages=[turn]), {})
    if reason == "other_author":
        turn.speaker_id = str(uuid.uuid4())
    index = sources.ConversationContext(
        revision=revision,
        messages=[] if reason == "gone" else [turn],
        digests=[digest],
        receipts=[],
    )
    reading = {"open_work": [] if reason == "empty" else [r.model_dump(mode="json") for r in refs]}
    monkeypatch.setattr(
        sources.context_repo,
        "load",
        AsyncMock(side_effect=[{"reading": reading}, {key: index.model_dump(mode="json")}]),
    )
    monkeypatch.setattr(
        sources.ConversationService,
        "visible_conversation_ids",
        AsyncMock(return_value=set() if reason == "revoked" else {thread}),
    )
    rows = AsyncMock(
        return_value=[] if reason == "revoked" else [Row(id=thread, user_id=USER, project_id=None)]
    )
    monkeypatch.setattr(sources.conversation_repo, "read_candidates", rows)
    monkeypatch.setattr(
        sources.context_repo,
        "conversation_revision",
        AsyncMock(return_value="2" if reason == "edited" else "1"),
    )
    monkeypatch.setattr(
        sources.audit_log_repo, "latest_memory_erasure", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        sources.suggestion_repo,
        "list_all",
        AsyncMock(
            return_value=[Row(status="dismissed", payload={"intent": "send-proposal"})]
            if reason == "dismissed"
            else []
        ),
    )
    evidence = Evidence()
    await sources._conversations(MagicMock(), CTX, evidence, since=NOW - timedelta(days=1))
    if reason == "allowed":
        assert evidence.items[0].label == "Ship proposal" and str(msg) in evidence.items[0].href
    else:
        assert not evidence.items
    assert ("conversations" in evidence.incomplete) == (reason == "edited")


async def test_complete_gap_page_with_no_new_question(monkeypatch):
    for obj, name, result in [
        (sources.NotificationCenterService, "list_inbox", ([], {}, None)),
        (sources.ProjectService, "recent_activity", ([], True)),
        (
            sources.KnowledgeBaseService,
            "list_accessible",
            [Row(id=uuid.uuid4(), owner_user_id=USER, organization_id=ORG)],
        ),
        (sources.KnowledgeGapService, "list_for_organization", Row(items=[], total=0)),
    ]:
        monkeypatch.setattr(obj, name, AsyncMock(return_value=result))
    evidence = Evidence()
    await sources._collaboration(MagicMock(), CTX, evidence, since=NOW)
    assert not evidence.items and not evidence.incomplete


@pytest.mark.security
async def test_visible_tables_are_filtered_before_sampling_and_only_selected_cells_leave(
    monkeypatch,
):
    from app.repositories.virtual_table import RecentRecord
    from app.schemas.virtual_table import ColumnDef, OptionDef
    from app.services.virtual_tables import VirtualTableService
    from app.services.virtual_tables import tables as operations

    key = uuid.uuid4()
    muted = uuid.uuid4()
    denied = uuid.uuid4()
    option = OptionDef(id=uuid.uuid4(), label="Waiting")

    def column(label, kind, **props):
        return ColumnDef(id=uuid.uuid4(), label=label, type=kind, **props)

    columns = [
        column("Hidden", "text", archived=True),
        column("Title", "text"),
        column("Private notes", "long_text"),
        column("People", "multi_user"),
        column("Date", "date"),
        column("State", "single_select", options=[option]),
    ]
    data = dict(
        zip(
            (str(col.id) for col in columns),
            ["Hidden", "Check quote", "Private comment", [str(USER)], "2026-12-10", str(option.id)],
            strict=True,
        )
    )
    row = Row(
        id=uuid.uuid4(),
        table_id=key,
        values=data,
        created_by=None,
        created_source={"kind": "workflow"},
        updated_at=None,
        revision=1,
    )
    rows = AsyncMock(return_value=[RecentRecord(row, NOW, True, True, False, False)] * 51)
    where = MagicMock(wraps=operations.virtual_table_repo.visible_tables_where)
    monkeypatch.setattr(operations, "visible_resource_ids", AsyncMock(return_value=[key]))
    monkeypatch.setattr(operations, "table_audience", AsyncMock(return_value=([], [denied])))
    monkeypatch.setattr(operations.virtual_table_repo, "visible_tables_where", where)
    monkeypatch.setattr(
        operations.virtual_table_repo,
        "list_tables_visible",
        AsyncMock(return_value=([Row(id=key, name="Orders")], 1)),
    )
    monkeypatch.setattr(
        operations.virtual_table_repo,
        "current_columns",
        AsyncMock(return_value={key: [c.model_dump(mode="json") for c in columns]}),
    )
    monkeypatch.setattr(operations.virtual_table_repo, "recent_records", rows)
    page = await VirtualTableService(MagicMock()).briefing_activity(
        CTX, since=NOW - timedelta(days=1), as_of=NOW, muted={muted}
    )
    assert where.call_args.kwargs["excluded_ids"] == [denied, muted]
    assert rows.await_args is not None
    assert (
        rows.await_args.kwargs["table_ids"] == [key]
        and rows.await_args.kwargs["organization_id"] == ORG
    )
    assert not page.complete and len(page.items) == 50
    item = page.items[0]
    assert item.mine and item.mentioned and item.assigned and item.source == "workflow"
    assert item.title == "Check quote" and item.status == "Waiting" and item.date == "2026-12-10"
    assert "Private comment" not in repr(item) and "Hidden" not in repr(item)
    await VirtualTableService(MagicMock()).briefing_activity(
        CTX, since=NOW - timedelta(days=1), as_of=NOW, muted={muted}, record_ids={row.id}
    )
    assert where.call_args.kwargs["record_ids"] == rows.await_args.kwargs["record_ids"] == {row.id}


async def test_activity_query_compiles_for_postgres_and_skips_an_empty_audience():
    from sqlalchemy.dialects import postgresql

    from app.repositories.virtual_table import recent_records

    db = MagicMock(execute=AsyncMock())
    db.execute.return_value = MagicMock()
    db.execute.return_value.tuples.return_value = []
    scope = {"organization_id": ORG, "user_id": USER}
    assert await recent_records(db, **scope, table_ids=[], since=NOW, as_of=NOW, limit=51) == []
    db.execute.assert_not_awaited()
    assert (
        await recent_records(
            db,
            **scope,
            table_ids=[uuid.uuid4()],
            since=NOW - timedelta(days=1),
            as_of=NOW,
            limit=51,
        )
        == []
    )
    stmt = db.execute.await_args.args[0]
    compiled = stmt.compile(dialect=postgresql.dialect())
    assert "record_comments" in str(compiled) and "task_boards" in str(compiled)
    assert "jsonb_extract_path_text" in str(compiled) and 51 in compiled.params.values()


@pytest.mark.security
async def test_personal_snapshot_rechecks_membership_then_applies_the_same_mutes(monkeypatch):
    from app.core.exceptions import AuthorizationError
    from app.services.agent_trigger import AgentTriggerService
    from app.services.proactive import _context_snapshot as snapshot

    muted, visible, board = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    member = Row(role=CTX.role, briefing_preferences={"muted_table_ids": [str(muted)]})
    user = Row(
        full_name="Jo",
        job_title="Lead",
        about=None,
        locale="pl",
        time_zone="UTC",
        working_hours=None,
    )
    db = MagicMock()
    lookup = AsyncMock(side_effect=[None, Row(role="viewer"), member])
    monkeypatch.setattr(snapshot.member_repo, "get_active", lookup)
    projects = AsyncMock(return_value=Row(items=[], total=0))
    monkeypatch.setattr(snapshot.ProjectService, "list_projects", projects)
    starter = uuid.uuid4()
    for _ in range(2):
        with pytest.raises(AuthorizationError, match="Membership changed"):
            await snapshot.current_packet(db, CTX, user, now=NOW, starter_id=starter)
    projects.assert_not_awaited()

    def table(key: uuid.UUID) -> Row:
        return Row(id=key, table_id=key, model_dump=MagicMock(return_value={"id": str(key)}))

    activity = AsyncMock(return_value=Row(items=[table(visible), table(board)], complete=False))
    monkeypatch.setattr(snapshot.VirtualTableService, "briefing_activity", activity)
    for service, method, result in [
        (snapshot.AgentRegistryService, "list_agents", ([], 0)),
        (AgentTriggerService, "list_for_organization", ([], 0)),
        (
            snapshot.VirtualTableService,
            "list_tables",
            Row(items=[table(muted), table(visible)], total=2),
        ),
        (
            snapshot.TaskService,
            "boards",
            [
                Row(table_id=muted),
                Row(
                    table_id=board,
                    scope_kind="private",
                    scope_id=USER,
                    model_dump=MagicMock(return_value={"table_id": str(board)}),
                ),
            ],
        ),
        (snapshot.TaskService, "list_tasks", Row(items=[], has_more=False)),
        (snapshot.memory_repo, "list_for_owner", []),
        (snapshot.claim_repo, "list_in_scopes", []),
        (snapshot.suggestion_repo, "list_all", []),
        (snapshot.mcp_connection_repo, "list_for_user", ([], 0)),
        (snapshot.channel_bot_repo, "list_for_org", []),
        (snapshot.ConversationService, "list_waiting_questions", Row(items=[])),
        (snapshot.context_repo, "removed_resources", []),
        (snapshot.context_repo, "usage", {}),
    ]:
        monkeypatch.setattr(service, method, AsyncMock(return_value=result))
    packet = await snapshot.current_packet(db, CTX, user, now=NOW, starter_id=starter)
    activity.assert_awaited_once_with(CTX, since=NOW - timedelta(days=1), muted={muted}, as_of=NOW)
    assert (
        packet.current_state["tables"]
        == packet.current_state["table_activity"]
        == [{"id": str(visible)}]
    )
    assert packet.current_state["task_boards"] == [{"table_id": str(board)}]
    assert packet.current_state["table_activity_complete"] is False
    assert str(muted) not in repr(packet)


@pytest.mark.security
async def test_day_project_files_and_unread_activity_use_only_the_visible_page(monkeypatch):
    since = NOW - timedelta(days=1)

    def project(**changes: object) -> Row:
        return Row(id=uuid.uuid4(), updated_at=None, **changes)

    file = project(has_unread_chats=False)
    unread = project(has_unread_chats=True, last_active_at=NOW)
    stale = project(has_unread_chats=True, last_active_at=since)
    read = project(has_unread_chats=False, last_active_at=NOW)
    page = Row(items=[file, unread, stale, read], total=102)
    db = MagicMock(scalars=AsyncMock(return_value=[str(file.id)]))
    service = sources.ProjectService(db)
    monkeypatch.setattr(service, "list_projects", AsyncMock(return_value=page))
    rows, complete = await service.recent_activity(CTX, since=since)
    assert rows == [file, unread] and not complete
    query = db.scalars.await_args.args[0].compile()
    assert [str(p.id) for p in page.items] in query.params.values()
    assert ORG in query.params.values() and since in query.params.values()


@pytest.mark.security
async def test_day_queries_keep_their_person_window_and_organization():
    from app.repositories.workflow_run import TaskWorkReader, list_runs

    db = MagicMock(
        scalars=AsyncMock(return_value=[Row(source_key="reading", payload={"open_work": []})]),
        scalar=AsyncMock(return_value=None),
        execute=AsyncMock(return_value=MagicMock()),
    )
    scope = {"organization_id": ORG, "user_id": USER}
    for keys in (None, ["reading"]):
        assert await sources.context_repo.load(db, **scope, keys=keys) == {
            "reading": {"open_work": []}
        }
        query = db.scalars.await_args.args[0].compile()
        assert ORG in query.params.values() and USER in query.params.values()
        if keys is not None:
            assert keys in query.params.values()
    assert not await sources.agent_run_repo.briefing_attempted(db, **scope, day=NOW.date())
    query = db.scalar.await_args.args[0].compile()
    assert {ORG, USER, NOW.date(), "proactive"}.issubset(query.params.values())
    db.scalar.return_value = uuid.uuid4()
    assert await sources.agent_run_repo.briefing_attempted(db, **scope, day=NOW.date())
    db.scalar.return_value = 0
    for window in (None, (USER, NOW)):
        await list_runs(
            db,
            organization_id=ORG,
            task_reader=TaskWorkReader(every=True),
            personal_outcomes=window,
        )
        for method in (db.scalar, db.execute):
            query = method.await_args.args[0].compile()
            assert ORG in query.params.values()
            assert (USER in query.params.values()) == bool(window)
            if window:
                assert {NOW, "real", 0}.issubset(query.params.values())
                assert "execution_principal_user_id =" in str(query)
                assert "depth =" in str(query)


@pytest.mark.parametrize("legacy", [False, True])
async def test_review_reuses_a_fresh_reading_only_if_it_includes_the_day_index(monkeypatch, legacy):
    from app.services.proactive import _personal as personal
    from tests.test_personal_context_pipeline import packet

    look = personal.PersonalLook(MagicMock())
    cached = (
        {"fingerprint": "unchanged"} if legacy else {"fingerprint": "unchanged", "open_work": []}
    )
    for owner, name, value in [
        (personal.user_repo, "get_by_id", Row(is_active=True, proactive_opt_out=False)),
        (personal.member_repo, "get_active", Row(role=CTX.role)),
        (look.thinker, "allowance", 1),
        (look.thinker, "starter_agent", Row(id=uuid.uuid4())),
        (personal.audit_log_repo, "current_snapshot", "v1"),
        (personal.audit_log_repo, "latest_memory_erasure", None),
        (personal, "current_packet", packet(subject_id=str(USER), messages=[])),
        (personal.suggestion_repo, "list_open", []),
        (personal.context_repo, "load", {"reading": cached}),
        (look, "_conversations", []),
        (personal.context_repo, "retain", None),
    ]:
        monkeypatch.setattr(owner, name, AsyncMock(return_value=value))
    proposal = AsyncMock(return_value=None)
    monkeypatch.setattr(personal, "propose_context", proposal)
    monkeypatch.setattr(personal, "fingerprint", lambda _: "unchanged")
    assert await look.look(ORG, USER) == 0
    assert proposal.await_count == int(legacy)


@pytest.mark.security
async def test_member_without_run_history_opens_only_a_visible_routine(monkeypatch):
    from app.services.agent_trigger import AgentTriggerService

    ctx = AuthContext(user_id=USER, organization_id=ORG, role="member")
    routine = uuid.uuid4()
    problem = OvernightProblem(uuid.uuid4(), routine, "Ops", NOW, "manual")
    visible = AsyncMock(return_value=([Row(id=routine, name="Status")], 2))
    query = AsyncMock(return_value=Overnight(0, (problem,), False))
    monkeypatch.setattr(AgentTriggerService, "list_for_organization", visible)
    monkeypatch.setattr(sources.agent_run_repo, "overnight", query)
    evidence = Evidence()
    await sources._runs(MagicMock(), ctx, evidence, since=NOW - timedelta(days=1), through=NOW)
    assert query.await_args.kwargs["visible_routines"] == [routine]
    assert evidence.incomplete == ["runs"]
    assert evidence.items[0].label == "Status"
    assert evidence.items[0].href == f"/routines?routine={routine}"
    assert str(problem.run_id) not in evidence.items[0].href
    visible.return_value = ([Row(id=routine, name=None)], 1)
    evidence = Evidence()
    await sources._runs(MagicMock(), ctx, evidence, since=NOW - timedelta(days=1), through=NOW)
    assert evidence.incomplete == ["runs"] and evidence.items[0].label == "Ops"


async def test_partial_queues_and_deleted_workflows_keep_only_live_actions(monkeypatch):
    ctx = AuthContext(user_id=USER, organization_id=ORG, role="member")
    for service, method, result in [
        (sources.ApprovalService, "list_approvals", ([Row(may_approve=True)], 2)),
        (sources.WorkflowApprovalService, "queue", Row(total=0)),
        (sources.ConversationService, "list_waiting_questions", Row(items=[], total=2)),
        (sources.WorkflowExecutionService, "list_waiting_questions", Row(items=[], total=0)),
        (
            sources.WorkflowExecutionService,
            "list",
            Row(items=[Row(status="failed", workflow_id=uuid.uuid4())] * 2, total=2),
        ),
        (sources.workflow_repo, "get_by_ids", []),
    ]:
        monkeypatch.setattr(service, method, AsyncMock(return_value=result))
    evidence = Evidence()
    await sources._waiting(MagicMock(), ctx, evidence)
    assert evidence.items[0].href == "/inbox#inbox-approvals"
    await sources._workflows(MagicMock(), CTX, evidence, since=NOW)
    assert evidence.incomplete == ["approvals", "questions", "workflows"]
    assert evidence.total() == 1


@pytest.mark.security
async def test_overnight_uses_the_same_person_and_window_for_counts_and_links():
    from sqlalchemy.dialects import postgresql

    result = MagicMock()
    routine = uuid.uuid4()
    rows = [
        (uuid.uuid4(), routine, "Ops", NOW, status)
        for status in ("failed", "budget_exceeded", "completed")
    ]
    result.tuples.return_value.all.return_value = rows * 17
    db = MagicMock(scalar=AsyncMock(return_value=8), execute=AsyncMock(return_value=result))
    since = NOW - timedelta(days=1)
    for allowed in (None, [routine]):
        night = await sources.agent_run_repo.overnight(
            db,
            organization_id=ORG,
            user_id=USER,
            since=since,
            through=NOW,
            visible_routines=allowed,
        )
        assert not night.complete and len(night.problems) == 50 and night.finished == 8
        assert [p.kind for p in night.problems[:3]] == ["failed", "budget", "manual"]
        for query in (db.scalar, db.execute):
            compiled = query.await_args.args[0].compile(dialect=postgresql.dialect())
            assert all(value in compiled.params.values() for value in (ORG, USER, since, NOW))
            assert "parent_run_id IS NULL" in str(compiled)
            assert "initiated_by_publisher_fallback IS false" in str(compiled)
            assert ([routine] in compiled.params.values()) == bool(allowed)


async def test_brief_groups_deferred_findings_once_and_leaves_overflow_for_tomorrow():
    evidence = Evidence([DayItem(key="record:task", kind="today", href="/tables/task")])
    first = Row(
        id=uuid.uuid4(),
        title="Review quote",
        payload={"routine_kind": "trigger", "url": "https://external.example"},
    )
    same = Row(id=uuid.uuid4(), payload={"routine_kind": "trigger", "task_id": "task"})
    watches = [Row(id=uuid.uuid4(), payload={}, title="Private watch") for _ in range(49)]
    sources._findings(evidence, [first, same, *watches])
    assert evidence.incomplete == ["findings"]
    assert len(evidence.findings) == 50 and watches[-1].id not in evidence.findings
    assert evidence.total("finding") == 49
    assert evidence.items[1].href == f"/inbox?filter=watches#suggestion-{first.id}"
    assert evidence.items[1].label == "Review quote"
    assert "external.example" not in repr(evidence) and "Private watch" not in repr(evidence)
