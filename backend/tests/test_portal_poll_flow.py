"""The heartbeat that reads connected accounts, and the order it does things in.

The adapter's own failures are `test_gmail_polling.py`. What is here is the part
that decides whether work is lost: which grants a tick claims, what one poll's
events fire, and - the one that matters most - that the cursor advances only
together with the fires it read, in the same transaction.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.agent_trigger import EventFireDecision, PolledFireBatch
from app.services.portals import PolledEvent, PolledEvents, PortalUnreachable

pytestmark = pytest.mark.anyio


def _grant(**overrides):
    fields: dict[str, object] = {
        "id": uuid.uuid4(),
        "organization_id": uuid.uuid4(),
        "portal_key": "google",
        "purpose": "portal",
        "poll_cursor": {"history_id": "500"},
        "polled_at": None,
        "last_status": "ok",
        "last_error": None,
        "is_enabled": True,
    }
    fields.update(overrides)
    return MagicMock(**fields)


def _event(identifier: str = "gmail:m1", **payload):
    return PolledEvent(
        delivery_id=identifier,
        payload={"subject": "Invoice", "from": "billing@acme.test", "labels": ["INBOX"], **payload},
    )


class _Recorder:
    """What the flow did, in the order it did it.

    The order is the assertion: a cursor written before a dispatch is a batch of
    messages the mailbox says were handled and nothing handled.
    """

    def __init__(self) -> None:
        self.steps: list[str] = []
        self.places: dict[str, datetime] = {}
        self.html_places: set[str] = set()


def _service(
    recorder: _Recorder,
    *,
    read: object,
    decisions: list,
    portal_key: str = "google",
    agent_places: dict[str, datetime] | None = None,
):
    """A connection service and a trigger service that record their calls."""
    connections = MagicMock()
    grant = _grant(portal_key=portal_key)
    connections.portal_poll_candidates = AsyncMock(return_value=[grant.id])
    connections.claim_grant_to_poll = AsyncMock(return_value=grant)
    connections.record_poll_processing_failure = AsyncMock()

    async def poll_grant(grant, *, places, html_places):
        recorder.steps.append("poll")
        recorder.places = dict(places)
        recorder.html_places = set(html_places)
        return read

    async def store_cursor(grant, *, cursor):
        recorder.steps.append(f"cursor:{cursor['history_id']}")

    connections.poll_grant = poll_grant
    connections.store_poll_cursor = store_cursor

    triggers = MagicMock()
    triggers.polled_source_admissions = AsyncMock(return_value={uuid.uuid4(): uuid.uuid4()})

    async def prepare(
        *,
        organization_id,
        event_source,
        events,
        announced=None,
        source_admissions=None,
        seen_deliveries=None,
    ):
        recorder.steps.append(f"match:{event_source}:{len(events)}")
        return PolledFireBatch(decisions=decisions)

    async def disable(*, organization_id, event_source, reason, places=None, connection_id=None):
        recorder.steps.append(f"disable:{reason}:{sorted(places) if places else 'all'}")
        return 1

    triggers.prepare_polled_fires = prepare
    triggers.polled_places = AsyncMock(return_value=agent_places or {})
    triggers.disable_polled = disable
    return connections, triggers


def _workflows(
    recorder: _Recorder,
    *,
    admitted: bool = True,
    places: dict[str, datetime] | None = None,
) -> MagicMock:
    """The workflows listening to the mailbox: every message admitted, or not."""
    workflows = MagicMock()
    workflows.has_polled_email = AsyncMock(return_value=True)

    async def receive(*, organization_id, source, events, connection):
        recorder.steps.append(f"workflows:{source}:{len(events)}")
        return admitted

    async def disable_unreadable(*, organization_id, places):
        recorder.steps.append(f"disable_workflows:{sorted(places)}")
        return 1

    workflows.receive_polled_email = receive
    workflows.polled_places = AsyncMock(return_value=places or {})
    workflows.disable_unreadable = disable_unreadable
    return workflows


def _queueing(triggers: MagicMock, recorder: _Recorder, dispatch=None) -> None:
    """Record each fire the trigger service queues, as the poll asks for it."""

    async def queue_matched_event(decision: EventFireDecision):
        recorder.steps.append(f"fire:{decision.trigger_id}")
        if dispatch is not None:
            await dispatch()

    triggers.queue_matched_event = queue_matched_event


async def _run(
    recorder: _Recorder,
    *,
    read,
    decisions,
    dispatch=None,
    admitted=True,
    portal_key: str = "google",
    agent_places: dict[str, datetime] | None = None,
    workflow_places: dict[str, datetime] | None = None,
):
    """The flow, with its three services and its dispatcher swapped out."""
    from app.worker.tasks import trigger_tasks

    connections, triggers = _service(
        recorder,
        read=read,
        decisions=decisions,
        portal_key=portal_key,
        agent_places=agent_places,
    )
    _queueing(triggers, recorder, dispatch)

    session = MagicMock(scalar=AsyncMock(return_value=None))

    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    async def already_configured():
        return None

    with (
        patch.object(trigger_tasks, "get_worker_db_context", lambda: _Ctx()),
        patch.object(trigger_tasks, "_ensure_trigger_dedupe", already_configured),
        patch("app.services.mcp_connection.McpConnectionService", return_value=connections),
        patch("app.services.agent_trigger.AgentTriggerService", return_value=triggers),
        patch(
            "app.services.workflow_exposure.WorkflowExposureService",
            return_value=_workflows(recorder, admitted=admitted, places=workflow_places),
        ),
    ):
        await trigger_tasks.poll_portal_grants()


class TestTheOrderOfWork:
    async def test_throttled_portal_poll_keeps_its_position_and_commits_the_receipts(self) -> None:
        from app.worker.tasks.trigger_tasks import _poll_one_grant

        recorder = _Recorder()
        decision = SimpleNamespace(
            source_policy_id=uuid.uuid4(), trigger_id=uuid.uuid4(), event_context="First message"
        )
        connections, triggers = _service(
            recorder,
            read=PolledEvents(events=(_event(), _event("gmail:m2")), cursor={"history_id": "604"}),
            decisions=[decision],
        )
        _queueing(triggers, recorder)
        store = AsyncMock()
        connections.store_poll_cursor = store
        grant = connections.claim_grant_to_poll.return_value
        grant.poll_cursor = {"history_id": "603", "trigger_delivery_receipts": ["earlier"]}

        async def prepare(*, seen_deliveries: set[str], **_unused: object) -> PolledFireBatch:
            assert seen_deliveries == {"earlier"}
            seen_deliveries.add("first")
            return PolledFireBatch(decisions=[decision], throttled=True)

        triggers.prepare_polled_fires = prepare
        with (
            patch("app.services.mcp_connection.McpConnectionService", return_value=connections),
            patch("app.services.agent_trigger.AgentTriggerService", return_value=triggers),
            patch(
                "app.services.workflow_exposure.WorkflowExposureService",
                return_value=_workflows(recorder),
            ),
        ):
            assert await _poll_one_grant(MagicMock(), grant, "gmail") == 1

        assert f"fire:{decision.trigger_id}" in recorder.steps
        store.assert_awaited_once_with(
            grant,
            cursor={
                "history_id": "603",
                "trigger_announced": {},
                "trigger_delivery_receipts": ["earlier", "first"],
            },
        )

    async def test_the_cursor_advances_after_the_fires_are_queued(self):
        """Fires and cursor are one transaction, and the cursor is written last.

        A cursor committed without its fires would leave a mailbox that says every
        message was handled while nothing handled any of them - silently, for ever.
        Together, a crash re-reads them and the delivery-id claim dedups:
        at-least-once with the duplicate suppressed.
        """
        recorder = _Recorder()
        decision = SimpleNamespace(
            source_policy_id=uuid.uuid4(),
            trigger_id=uuid.uuid4(),
            event_context="An email arrived.",
        )

        await _run(
            recorder,
            read=PolledEvents(events=(_event(),), cursor={"history_id": "600"}),
            decisions=[decision],
        )

        assert recorder.steps == [
            "poll",
            "match:gmail:1",
            f"fire:{decision.trigger_id}",
            "workflows:gmail:1",
            "cursor:600",
        ]

    async def test_a_workflow_run_with_no_room_keeps_the_cursor(self):
        """A message a workflow could not take yet is read again a minute later,
        and the delivery it already has stops a second run of the ones it took."""
        recorder = _Recorder()

        await _run(
            recorder,
            read=PolledEvents(events=(_event(),), cursor={"history_id": "602"}),
            decisions=[],
            admitted=False,
        )

        assert "workflows:gmail:1" in recorder.steps and "cursor:602" not in recorder.steps

    async def test_a_refused_workflow_admission_logs_that_the_cursor_was_retained(self, caplog):
        """The operator's one trace that a mailbox is being re-read on purpose, and an
        admitted poll - which advances the cursor - says nothing."""
        recorder = _Recorder()

        with caplog.at_level("WARNING", logger="app.worker.tasks.trigger_tasks"):
            await _run(
                recorder,
                read=PolledEvents(events=(_event(),), cursor={"history_id": "603"}),
                decisions=[],
                admitted=False,
            )
            assert [r.message for r in caplog.records] == ["portal_poll_cursor_retained"]
            caplog.clear()
            await _run(
                _Recorder(),
                read=PolledEvents(events=(_event(),), cursor={"history_id": "604"}),
                decisions=[],
            )

        assert caplog.records == []

    async def test_a_fire_that_cannot_be_queued_keeps_the_cursor_where_it_was(self):
        """A queueing that raised fails the grant: the cursor is not stored, so the
        window is re-read next tick rather than marked handled - unlike a webhook,
        no provider resends a polled message."""
        recorder = _Recorder()
        decision = SimpleNamespace(
            source_policy_id=uuid.uuid4(), trigger_id=uuid.uuid4(), event_context="a"
        )

        async def refused():
            raise RuntimeError("the database went away")

        await _run(
            recorder,
            read=PolledEvents(events=(_event(),), cursor={"history_id": "601"}),
            decisions=[decision],
            dispatch=refused,
        )

        assert "cursor:601" not in recorder.steps

    async def test_a_grant_that_cannot_be_read_advances_no_cursor(self):
        """`poll_grant` answering `None` is a mailbox to try again in a minute, not
        one to mark as read."""
        recorder = _Recorder()

        await _run(recorder, read=None, decisions=[])

        assert recorder.steps == ["poll"]

    async def test_nothing_new_still_advances_the_cursor(self):
        """An empty poll moved the mailbox's position forward; not storing it would
        re-ask the same window every minute for ever."""
        recorder = _Recorder()

        await _run(
            recorder, read=PolledEvents(events=(), cursor={"history_id": "700"}), decisions=[]
        )

        assert recorder.steps == ["poll", "match:gmail:0", "workflows:gmail:0", "cursor:700"]

    async def test_a_revoked_grant_turns_its_triggers_off_and_reads_nothing(self):
        """Retrying a refused grant every minute fires nothing and says nothing
        (#1984): the triggers stop, visibly, and no cursor moves."""
        from app.services.mcp_connection import RevokedGrant

        recorder = _Recorder()

        await _run(recorder, read=RevokedGrant(), decisions=[])

        assert recorder.steps == ["poll", "disable:mailbox_access_revoked:all"]

    async def test_a_folder_that_cannot_be_read_turns_off_only_its_triggers(self):
        """The account answered; one place did not. The rest of the poll is fired
        and stored as usual."""
        recorder = _Recorder()

        await _run(
            recorder,
            read=PolledEvents(
                events=(), cursor={"history_id": "800"}, unreadable=frozenset({"|invoices"})
            ),
            decisions=[],
        )

        assert recorder.steps == [
            "poll",
            "disable:mailbox_folder_unreadable:['|invoices']",
            "match:gmail:0",
            "workflows:gmail:0",
            "cursor:800",
        ]


class TestOutlookWorkflows:
    """A Microsoft mailbox is read by folder: the folders workflows watch are read too."""

    _EARLY = datetime(2026, 10, 1, tzinfo=UTC)
    _LATE = datetime(2026, 10, 20, tzinfo=UTC)

    async def test_an_outlook_poll_reads_the_folders_of_workflows_and_agents(self):
        recorder = _Recorder()

        await _run(
            recorder,
            portal_key="microsoft",
            read=PolledEvents(events=(), cursor={"history_id": "1"}),
            decisions=[],
            agent_places={"|inbox": self._LATE, "|agents": self._LATE},
            workflow_places={"|inbox": self._EARLY, "shared@acme.com|invoices": self._LATE},
        )

        assert recorder.places == {
            "|inbox": self._EARLY,
            "|agents": self._LATE,
            "shared@acme.com|invoices": self._LATE,
        }
        # Only a workflow reads the HTML, so the agents-only folder is read without it.
        assert recorder.html_places == {"|inbox", "shared@acme.com|invoices"}

    async def test_an_outlook_poll_admits_workflow_runs_before_the_cursor_moves(self):
        recorder = _Recorder()
        decision = SimpleNamespace(
            source_policy_id=uuid.uuid4(),
            trigger_id=uuid.uuid4(),
            event_context="An email arrived.",
        )

        await _run(
            recorder,
            portal_key="microsoft",
            read=PolledEvents(events=(_event("outlook:m1"),), cursor={"history_id": "7"}),
            decisions=[decision],
        )

        assert recorder.steps == [
            "poll",
            "match:outlook:1",
            f"fire:{decision.trigger_id}",
            "workflows:outlook:1",
            "cursor:7",
        ]

    async def test_an_outlook_poll_with_no_room_keeps_the_cursor(self):
        recorder = _Recorder()

        await _run(
            recorder,
            portal_key="microsoft",
            read=PolledEvents(events=(_event("outlook:m1"),), cursor={"history_id": "8"}),
            decisions=[],
            admitted=False,
        )

        assert "workflows:outlook:1" in recorder.steps and "cursor:8" not in recorder.steps

    async def test_an_unreadable_folder_switches_off_the_workflows_watching_it(self):
        recorder = _Recorder()

        await _run(
            recorder,
            portal_key="microsoft",
            read=PolledEvents(
                events=(), cursor={"history_id": "9"}, unreadable=frozenset({"|invoices"})
            ),
            decisions=[],
        )

        assert recorder.steps == [
            "poll",
            "disable:mailbox_folder_unreadable:['|invoices']",
            "disable_workflows:['|invoices']",
            "match:outlook:0",
            "workflows:outlook:0",
            "cursor:9",
        ]

    async def test_a_gmail_poll_reads_no_workflow_places_and_switches_no_workflow_off(self):
        recorder = _Recorder()

        await _run(
            recorder,
            read=PolledEvents(events=(), cursor={"history_id": "10"}, unreadable=frozenset({"|x"})),
            decisions=[],
            workflow_places={"|inbox": self._EARLY},
        )

        assert recorder.places == {} and recorder.html_places == set()
        assert not any(step.startswith("disable_workflows") for step in recorder.steps)


class TestOneMailboxIsOneTenant:
    """The isolation the tick did not have, and the reason it needs it.

    `poll_grant` answers `None` for every recoverable provider failure, so anything
    that raises out of it is a shape nobody anticipated - a MIME tree from an
    attacker-chosen email, a documented object arriving as `null`. Without the
    guard the tick dies on it and dies again every minute, so one malformed message
    in one organization's mailbox stops polling for every other organization on the
    deployment.
    """

    async def _run_two(self, first_raises: Exception | None):
        from app.worker.tasks import trigger_tasks

        recorder = _Recorder()
        one, two = _grant(portal_key="google"), _grant(portal_key="google")
        connections = MagicMock()
        connections.portal_poll_candidates = AsyncMock(return_value=[one.id, two.id])
        connections.claim_grant_to_poll = AsyncMock(side_effect=[one, two])
        connections.record_poll_processing_failure = AsyncMock()

        async def poll_grant(grant, *, places, html_places):
            recorder.steps.append(f"poll:{grant.id}")
            if grant is one and first_raises is not None:
                raise first_raises
            return PolledEvents(events=(), cursor={"history_id": "900"})

        async def store_cursor(grant, *, cursor):
            recorder.steps.append(f"cursor:{grant.id}")

        connections.poll_grant = poll_grant
        connections.store_poll_cursor = store_cursor
        triggers = MagicMock()
        triggers.polled_source_admissions = AsyncMock(return_value={uuid.uuid4(): uuid.uuid4()})
        triggers.prepare_polled_fires = AsyncMock(return_value=PolledFireBatch(decisions=[]))
        triggers.polled_places = AsyncMock(return_value={})

        session = MagicMock(scalar=AsyncMock(return_value=None))

        class _Ctx:
            async def __aenter__(self):
                return session

            async def __aexit__(self, *exc):
                return False

        with (
            patch.object(trigger_tasks, "get_worker_db_context", lambda: _Ctx()),
            patch("app.services.mcp_connection.McpConnectionService", return_value=connections),
            patch("app.services.agent_trigger.AgentTriggerService", return_value=triggers),
            patch(
                "app.services.workflow_exposure.WorkflowExposureService",
                return_value=_workflows(recorder),
            ),
        ):
            await trigger_tasks.poll_portal_grants()
        return recorder, one, two

    async def test_a_mailbox_that_raises_does_not_stop_the_others(self):
        recorder, one, two = await self._run_two(AttributeError("'NoneType' has no 'get'"))

        assert f"poll:{two.id}" in recorder.steps
        assert f"cursor:{two.id}" in recorder.steps
        # And the one that raised advanced no cursor: its window is unread.
        assert f"cursor:{one.id}" not in recorder.steps

    async def test_the_tick_finishes_rather_than_failing_the_job(self):
        # A raising sweep is a failed job and an alert; a logged grant is the
        # thing to fix. The distinction is the point of the guard.
        recorder, _, two = await self._run_two(RuntimeError("nobody saw this coming"))

        assert recorder.steps[-1] == f"cursor:{two.id}"


class TestWhichGrantsAreRead:
    async def test_only_polled_portals_are_claimed(self):
        """GitHub is pushed to and must never be polled: a tick that claimed it
        would spend a token exchange a minute to ask a question nobody asked."""
        from app.worker.tasks import trigger_tasks

        connections = MagicMock()
        connections.portal_poll_candidates = AsyncMock(return_value=[])
        session = MagicMock(scalar=AsyncMock(return_value=None))

        class _Ctx:
            async def __aenter__(self):
                return session

            async def __aexit__(self, *exc):
                return False

        with (
            patch.object(trigger_tasks, "get_worker_db_context", lambda: _Ctx()),
            patch("app.services.mcp_connection.McpConnectionService", return_value=connections),
        ):
            await trigger_tasks.poll_portal_grants()

        [call] = connections.portal_poll_candidates.await_args_list
        assert call.kwargs["portal_keys"] == [
            "google",
            "microsoft",
            "google_drive",
            "microsoft_files",
            "google_calendar",
            "outlook_calendar",
            "slack",
            "teams",
            "google_sheets",
            "imap",
            "odoo_contacts",
            "odoo_crm",
            "odoo_sales",
            "odoo_accounting",
            "odoo_inventory",
            "odoo_projects",
        ]


class TestMatchingAPollAgainstTriggers:
    async def _prepare(self, triggers, events):
        from app.services.agent_trigger import AgentTriggerService

        service = AgentTriggerService(MagicMock())
        service._polled_source_current = AsyncMock(return_value=True)
        with (
            patch("app.services.agent_trigger.agent_trigger_repo") as repo,
            patch("app.services.agent_trigger.trigger_dedupe") as dedupe,
        ):
            repo.list_active_for_event_source = AsyncMock(return_value=triggers)
            dedupe.claim_event_delivery = AsyncMock(return_value=True)
            batch = await service.prepare_polled_fires(
                organization_id=uuid.uuid4(), event_source="gmail", events=events
            )
            return batch.decisions

    def _trigger(self, config):
        from app.schemas.routine_sources import RoutineSourcePolicy

        policy = RoutineSourcePolicy(
            id=uuid.uuid4(),
            consented_by=uuid.uuid4(),
            reviewed_at=datetime.now(UTC),
            version_id=uuid.uuid4(),
            scope_hash="a" * 64,
            spec_hash="b" * 64,
        )
        return MagicMock(
            id=uuid.uuid4(),
            event_source="gmail",
            event_config=config,
            event_prompt_template=False,
            approved_sources=policy.model_dump(mode="json"),
        )

    async def test_one_message_can_fire_several_triggers(self):
        """Unlike a webhook, whose URL names exactly one. "Any message" and
        "marked important" on one mailbox is the shape the presets invite."""
        any_message = self._trigger({})
        important = self._trigger({"label": "IMPORTANT"})

        decisions = await self._prepare(
            [any_message, important], [_event(labels=["INBOX", "IMPORTANT"])]
        )

        assert {one.trigger_id for one in decisions} == {any_message.id, important.id}

    async def test_a_filter_that_does_not_match_fires_nothing(self):
        decisions = await self._prepare(
            [self._trigger({"subject_contains": "receipt"})], [_event(subject="Invoice")]
        )

        assert decisions == []

    async def test_the_context_the_fire_appends_is_rendered_once_per_trigger(self):
        decisions = await self._prepare([self._trigger({})], [_event()])

        assert "An email arrived" in decisions[0].event_context

    async def test_a_message_with_nul_still_fires_with_a_storable_context(self):
        decisions = await self._prepare(
            [self._trigger({})], [_event(subject="Inv\x00oice", rfc_message_id="<a\x00@b>")]
        )

        assert len(decisions) == 1
        assert "\x00" not in decisions[0].event_context
        assert "Subject: Invoice" in decisions[0].event_context

    async def test_no_triggers_on_the_source_is_no_work(self):
        """A connected mailbox with nothing watching it: the poll still advances the
        cursor, and this answers before a single filter is evaluated."""
        assert await self._prepare([], [_event()]) == []


class TestReadingAGrant:
    async def _poll(
        self,
        *,
        token,
        adapter_result=None,
        raises=None,
        needs_consent=False,
        renewed=None,
        refresh_left=True,
    ):
        from app.services.mcp_connection import McpConnectionService

        service = McpConnectionService(MagicMock())
        grant = _grant()
        adapter = MagicMock()
        if raises is not None:
            adapter.poll = AsyncMock(side_effect=raises)
        else:
            adapter.poll = AsyncMock(return_value=adapter_result)
        refresh = AsyncMock(return_value=renewed)
        payload = MagicMock(refresh_token="rt" if refresh_left else None)
        with (
            patch("app.services.mcp_connection.portals") as portals_module,
            patch("app.services.mcp_connection._oauth_access_token", AsyncMock(return_value=token)),
            patch(
                "app.services.mcp_connection.grant_needs_consent",
                MagicMock(return_value=needs_consent),
            ),
            patch("app.services.mcp_connection._refresh_under_lock", refresh),
            patch("app.services.mcp_connection._decode_payload", MagicMock(return_value=payload)),
            patch("app.services.mcp_connection.mcp_connection_repo") as repo,
        ):
            portals_module.get_adapter.return_value = adapter
            portals_module.PortalError = PortalUnreachable
            repo.update = AsyncMock()
            read = await service.poll_grant(grant)
            self.refresh, self.adapter = refresh, adapter
            return read, repo

    async def test_a_grant_whose_token_will_not_renew_is_marked_and_skipped(self):
        """A token endpoint that is down. Marked so the card says the mailbox
        stopped working, and tried again next tick."""
        read, repo = await self._poll(token=None)

        assert read is None
        assert repo.update.await_args.kwargs["update_data"]["last_status"] == "error"

    async def test_a_grant_only_a_new_consent_can_fix_is_revoked(self):
        """The refresh token is gone - refused as `invalid_grant` and dropped - so
        the card asks for a reconnect and the caller stops the triggers."""
        from app.services.mcp_connection import GRANT_REVOKED, RevokedGrant

        read, repo = await self._poll(token=None, needs_consent=True)

        assert isinstance(read, RevokedGrant)
        assert repo.update.await_args.kwargs["update_data"]["last_error"] == GRANT_REVOKED

    async def test_a_token_refused_again_after_a_refresh_is_revoked(self):
        """A 401 for a token this side still held to be good, and again for the one
        a refresh gave: an administrator withdrew consent. Asking again next
        minute would be refused again."""
        from app.services.mcp_connection import RevokedGrant

        read, _ = await self._poll(
            token="t", raises=PortalUnreachable(details={"status": 401}), renewed="t2"
        )

        assert isinstance(read, RevokedGrant)
        assert self.refresh.await_args.kwargs == {"rejected": "t"}
        assert self.adapter.poll.await_count == 2

    async def test_a_token_that_expired_early_is_refreshed_and_read_again(self):
        """Codex on #2195: a 401 proves only that this access token is unusable,
        not that the grant is - one refresh and one retry before any trigger stops."""
        read_ok = MagicMock()

        read, _ = await self._poll(
            token="t",
            raises=[PortalUnreachable(details={"status": 401}), read_ok],
            renewed="t2",
        )

        assert read is read_ok
        assert self.adapter.poll.await_args.kwargs["access_token"] == "t2"

    async def test_a_401_with_no_refresh_token_left_is_revoked(self):
        from app.services.mcp_connection import RevokedGrant

        read, _ = await self._poll(
            token="t", raises=PortalUnreachable(details={"status": 401}), refresh_left=False
        )

        assert isinstance(read, RevokedGrant)
        assert self.adapter.poll.await_count == 1

    async def test_a_401_whose_refresh_fails_for_now_is_tried_next_tick(self):
        """The token endpoint is down: nothing says the grant is dead."""
        read, repo = await self._poll(token="t", raises=PortalUnreachable(details={"status": 401}))

        assert read is None
        assert repo.update.await_args.kwargs["update_data"]["last_status"] == "error"

    async def test_a_provider_failure_says_nothing_of_the_providers_own_words(self):
        """A portal's error body echoes the request, and the request carries a
        bearer token (#423)."""
        read, repo = await self._poll(
            token="t", raises=PortalUnreachable(details={"status": 500, "secret": "tok"})
        )

        assert read is None
        recorded = repo.update.await_args.kwargs["update_data"]["last_error"]
        assert "tok" not in recorded
        assert "refused or could not be reached" in recorded

    async def test_a_working_read_clears_a_previous_failure(self):
        """A mailbox that started answering again stops saying it did not: the card
        reads `last_error`, so leaving it set would keep reporting a fixed problem."""
        from app.services.mcp_connection import McpConnectionService

        service = McpConnectionService(MagicMock())
        grant = _grant(last_status="error", last_error="The provider refused")
        adapter = MagicMock()
        adapter.poll = AsyncMock(return_value=PolledEvents(events=(), cursor={"history_id": "1"}))
        with (
            patch("app.services.mcp_connection.portals") as portals_module,
            patch("app.services.mcp_connection._oauth_access_token", AsyncMock(return_value="t")),
            patch("app.services.mcp_connection.mcp_connection_repo") as repo,
        ):
            portals_module.get_adapter.return_value = adapter
            portals_module.PortalError = PortalUnreachable
            repo.update = AsyncMock()
            read = await service.poll_grant(grant)

        assert read is not None
        assert repo.update.await_args.kwargs["update_data"] == {
            "last_status": "ok",
            "last_error": None,
        }

    async def test_a_read_that_was_already_working_writes_nothing(self):
        """No status write per minute per mailbox for a connection that is fine."""
        read, repo = await self._poll(
            token="t", adapter_result=PolledEvents(events=(), cursor={"history_id": "1"})
        )

        assert read is not None
        repo.update.assert_not_called()

    async def test_a_portal_with_no_adapter_is_not_polled(self):
        from app.services.mcp_connection import McpConnectionService

        service = McpConnectionService(MagicMock())
        with (
            patch("app.services.mcp_connection.portals") as portals_module,
            patch("app.services.mcp_connection.mcp_connection_repo") as repo,
        ):
            repo.update = AsyncMock()
            portals_module.get_adapter.return_value = None
            assert await service.poll_grant(_grant()) is None


class TestStoringTheCursor:
    async def test_it_writes_the_cursor_and_when_it_was_read(self):
        from app.services.mcp_connection import McpConnectionService

        service = McpConnectionService(MagicMock())
        with patch("app.services.mcp_connection.mcp_connection_repo") as repo:
            repo.update = AsyncMock()
            await service.store_poll_cursor(_grant(), cursor={"history_id": "900"})

        written = repo.update.await_args.kwargs["update_data"]
        assert written["poll_cursor"] == {"history_id": "900"}
        assert isinstance(written["last_checked_at"], datetime)


class TestClaimingGrants:
    async def test_it_asks_for_grants_due_by_their_own_interval(self):
        from app.services.mcp_connection import McpConnectionService

        service = McpConnectionService(MagicMock())
        with patch("app.services.mcp_connection.mcp_connection_repo") as repo:
            repo.portal_poll_candidates = AsyncMock(return_value=[])
            await service.portal_poll_candidates(portal_keys=["google"])

        asked = repo.portal_poll_candidates.await_args.kwargs
        assert asked["portal_keys"] == ["google"]
        assert asked["now"] <= datetime.now(UTC)


class TestTheRefusalsAroundIt:
    """The branches a poller only reaches when something is wrong."""

    async def test_a_manual_portal_is_never_blocked_from_connecting(self):
        """It needs no account: the *user* wires the relay."""
        from app.services import portal_catalog
        from app.services.agent_trigger import _connect_blocked_by

        manual = portal_catalog.PortalEntry(
            key="relay",
            name="Relay",
            description="…",
            category="productivity",
            event_source="webhook",
            delivery=portal_catalog.DeliveryMode.MANUAL,
            presets=(),
        )
        assert _connect_blocked_by(manual, oauth_apps=0) is None

    async def test_a_webhook_portal_with_no_catalog_entry_cannot_be_connected(self):
        """A grant is staged on an MCP catalog entry, so a portal with none has
        nowhere to put one - and offering Connect would only fail."""
        from app.services import portal_catalog
        from app.services.agent_trigger import _connect_blocked_by

        orphan = portal_catalog.PortalEntry(
            key="orphan",
            name="Orphan",
            description="…",
            category="productivity",
            event_source="webhook",
            delivery=portal_catalog.DeliveryMode.AUTO_WEBHOOK,
            presets=(),
        )
        assert _connect_blocked_by(orphan, oauth_apps=1) == "oauth_unavailable"

    async def test_a_target_listing_for_a_portal_with_no_adapter_is_empty(self):
        """A portal that names a target kind but ships no adapter: the picker falls
        back to free text rather than the create being blocked."""
        from app.services.agent_trigger import AgentTriggerService

        service = AgentTriggerService(MagicMock())
        service._polled_source_current = AsyncMock(return_value=True)
        service.agents = MagicMock(get=AsyncMock())
        with (
            patch("app.services.agent_trigger.portal_catalog") as catalog,
            patch("app.services.agent_trigger.portals") as portals_module,
        ):
            catalog.get_portal.return_value = MagicMock(target_kind="repo", read_scopes=())
            portals_module.get_adapter.return_value = None
            assert (
                await service.list_portal_targets(
                    MagicMock(), "whatever", uuid.uuid4(), agent_id=uuid.uuid4()
                )
                == []
            )

    async def test_a_message_a_trigger_already_saw_fires_it_no_second_time(self):
        """The claim is per trigger *and* per delivery, so a re-read of one message
        fires nothing again - which is what makes advancing the cursor last safe."""
        from app.services.agent_trigger import AgentTriggerService

        service = AgentTriggerService(MagicMock())
        service._polled_source_current = AsyncMock(return_value=True)
        trigger = MagicMock(id=uuid.uuid4(), event_config={})
        with (
            patch("app.services.agent_trigger.agent_trigger_repo") as repo,
            patch("app.services.agent_trigger.trigger_dedupe") as dedupe,
        ):
            repo.list_active_for_event_source = AsyncMock(return_value=[trigger])
            dedupe.claim_event_delivery = AsyncMock(return_value=False)
            decisions = await service.prepare_polled_fires(
                organization_id=uuid.uuid4(), event_source="gmail", events=[_event()]
            )

        assert decisions.decisions == []

    async def test_the_base_adapter_has_no_poll_at_all(self):
        """A portal is correct as manual the day it is added: the base raises rather
        than being abstract, so half a portal degrades instead of crashing."""
        from app.services.portals import WebhookRegistrationUnavailable
        from app.services.portals.base import PortalAdapter

        with pytest.raises(WebhookRegistrationUnavailable):
            await PortalAdapter().poll(access_token="t", cursor=None)


class TestWhereAnOutlookPollLooks:
    """The places the poller reads, and the triggers it stops (#1984)."""

    @staticmethod
    def _trigger(config: dict, *, minutes_ago: int, edited_minutes_ago: int | None = None):
        now = datetime.now(UTC).replace(microsecond=0)
        return MagicMock(
            id=uuid.uuid4(),
            event_config=config,
            created_at=now - timedelta(minutes=minutes_ago),
            updated_at=(
                None if edited_minutes_ago is None else now - timedelta(minutes=edited_minutes_ago)
            ),
        )

    async def _with(self, triggers, call):
        from app.services.agent_trigger import AgentTriggerService

        service = AgentTriggerService(MagicMock())
        service._polled_source_current = AsyncMock(return_value=True)
        with patch("app.services.agent_trigger.agent_trigger_repo") as repo:
            repo.list_active_for_event_source = AsyncMock(return_value=triggers)
            disabled = AsyncMock()
            with patch.object(AgentTriggerService, "_disable", disabled):
                result = await call(service)
        return result, disabled

    async def test_each_place_is_keyed_to_its_earliest_trigger(self):
        older = self._trigger({"folder": "inbox"}, minutes_ago=30)
        newer = self._trigger({"folder": "Inbox", "has_attachments": True}, minutes_ago=5)
        archive = self._trigger({"folder": "archive"}, minutes_ago=1)

        places, _ = await self._with(
            [newer, older, archive],
            lambda service: service.polled_places(
                organization_id=uuid.uuid4(), event_source="outlook"
            ),
        )

        assert places == {"|inbox": older.created_at, "|archive": archive.created_at}

    async def test_a_trigger_moved_to_another_folder_starts_there_from_the_move(self):
        """Codex on #2195: keyed to its creation, a month-old trigger moved to a
        folder nobody watched read that folder's month of mail as news."""
        moved = self._trigger(
            {"folder": "Invoices"}, minutes_ago=60 * 24 * 30, edited_minutes_ago=1
        )

        places, _ = await self._with(
            [moved],
            lambda service: service.polled_places(
                organization_id=uuid.uuid4(), event_source="outlook"
            ),
        )

        assert places == {"|invoices": moved.updated_at}

    async def test_a_source_read_whole_has_no_places(self):
        places, _ = await self._with(
            [self._trigger({"label": "INBOX"}, minutes_ago=1)],
            lambda service: service.polled_places(
                organization_id=uuid.uuid4(), event_source="gmail"
            ),
        )

        assert places == {}

    async def test_a_revoked_grant_stops_every_trigger_on_the_source(self):
        triggers = [self._trigger({}, minutes_ago=1), self._trigger({"folder": "x"}, minutes_ago=1)]

        stopped, disabled = await self._with(
            triggers,
            lambda service: service.disable_polled(
                organization_id=uuid.uuid4(), event_source="outlook", reason="revoked"
            ),
        )

        assert stopped == 2
        assert [call.kwargs["reason"] for call in disabled.await_args_list] == ["revoked"] * 2

    async def test_an_unreadable_place_stops_only_its_triggers(self):
        inbox = self._trigger({}, minutes_ago=1)
        shared = self._trigger({"mailbox": "ops@corp.test"}, minutes_ago=1)

        stopped, disabled = await self._with(
            [inbox, shared],
            lambda service: service.disable_polled(
                organization_id=uuid.uuid4(),
                event_source="outlook",
                reason="unreadable",
                places=frozenset({"ops@corp.test|inbox"}),
            ),
        )

        assert stopped == 1
        assert disabled.await_args.args == (shared,)


async def test_file_debounce_history_is_pruned_before_matching() -> None:
    from app.worker.tasks.trigger_tasks import _poll_one_grant

    now = datetime.now(UTC)
    grant = _grant(
        poll_cursor={
            "trigger_announced": {
                "good": now.isoformat(),
                "old": (now - timedelta(hours=1)).isoformat(),
                "invalid": "x",
                "naive": "2026-01-01T00:00:00",
                "wrong": 5,
            }
        }
    )
    triggers = MagicMock(
        polled_source_admissions=AsyncMock(return_value={uuid.uuid4(): uuid.uuid4()}),
        polled_places=AsyncMock(return_value={}),
        prepare_polled_fires=AsyncMock(return_value=PolledFireBatch(decisions=[])),
    )
    read = PolledEvents(events=(), cursor={})
    connections = MagicMock(poll_grant=AsyncMock(return_value=read), store_poll_cursor=AsyncMock())
    with (
        patch("app.services.agent_trigger.AgentTriggerService", return_value=triggers),
        patch("app.services.mcp_connection.McpConnectionService", return_value=connections),
    ):
        assert await _poll_one_grant(MagicMock(), grant, "google_drive") == 0
    assert read.cursor["trigger_announced"] == {"good": now.isoformat()}


@pytest.mark.parametrize("missing", [False, True])
async def test_one_poll_claim_is_rechecked_and_processing_failure_is_recorded(monkeypatch, missing):
    from app.services import mcp_connection as module

    grant, db = _grant(), MagicMock()
    expected = None if missing else grant
    claim = AsyncMock(return_value=expected)
    monkeypatch.setattr(module.mcp_connection_repo, "claim_portal_grant_to_poll", claim)
    monkeypatch.setattr(module.mcp_connection_repo, "get_by_id", AsyncMock(return_value=expected))
    connection_service = module.McpConnectionService(db)
    failure = AsyncMock()
    monkeypatch.setattr(connection_service, "_record_poll_failure", failure)
    assert (
        await connection_service.claim_grant_to_poll(connection_id=grant.id, portal_keys=["google"])
        is expected
    )
    assert claim.await_args.kwargs["connection_id"] == grant.id
    assert claim.await_args.kwargs["now"] <= datetime.now(UTC)
    await connection_service.record_poll_processing_failure(grant.id)
    assert failure.await_count == (0 if missing else 1)


@pytest.mark.parametrize("missing", [False, True])
async def test_a_claimed_candidate_without_a_pollable_source_is_skipped(monkeypatch, missing):
    from contextlib import asynccontextmanager

    from app.worker.tasks import trigger_tasks

    grant = _grant(portal_key="unknown")
    connections = MagicMock(
        portal_poll_candidates=AsyncMock(return_value=[grant.id]),
        claim_grant_to_poll=AsyncMock(return_value=None if missing else grant),
        record_poll_processing_failure=AsyncMock(),
    )

    @asynccontextmanager
    async def context():
        yield MagicMock()

    monkeypatch.setattr(trigger_tasks, "get_worker_db_context", context)
    monkeypatch.setattr(trigger_tasks, "_ensure_trigger_dedupe", AsyncMock())
    with patch("app.services.mcp_connection.McpConnectionService", return_value=connections):
        await trigger_tasks.poll_portal_grants()
    assert connections.record_poll_processing_failure.await_count == (0 if missing else 1)


async def test_revoking_one_account_never_stops_another_accounts_triggers(monkeypatch):
    from app.db.models.agent_trigger import AgentTrigger
    from app.services.agent_trigger import AgentTriggerService

    first, second = uuid.uuid4(), uuid.uuid4()
    rows = [
        AgentTrigger(id=uuid.uuid4(), connection_id=identifier) for identifier in [first, second]
    ]
    monkeypatch.setattr(
        "app.services.agent_trigger.agent_trigger_repo.list_active_for_event_source",
        AsyncMock(return_value=rows),
    )
    service = AgentTriggerService(MagicMock())
    stopped = AsyncMock()
    monkeypatch.setattr(service, "_disable", stopped)
    assert (
        await service.disable_polled(
            organization_id=uuid.uuid4(),
            event_source="outlook",
            connection_id=first,
            reason="revoked",
        )
        == 1
    )
    assert stopped.await_args.args[0] is rows[0]


async def test_worker_polling_configures_dedupe_and_delivery_limits_with_one_redis_client(
    monkeypatch,
):
    from app.services import rate_limit, trigger_dedupe
    from app.worker.tasks import trigger_tasks

    client = SimpleNamespace(connect=AsyncMock())
    factory = MagicMock(return_value=client)
    monkeypatch.setattr("app.clients.redis.RedisClient", factory)
    monkeypatch.setattr(trigger_dedupe, "is_configured", MagicMock(side_effect=[False, True]))
    dedupe, limits = MagicMock(), MagicMock()
    monkeypatch.setattr(trigger_dedupe, "configure", dedupe)
    monkeypatch.setattr(rate_limit, "configure", limits)
    await trigger_tasks._ensure_trigger_dedupe()
    await trigger_tasks._ensure_trigger_dedupe()
    factory.assert_called_once_with()
    client.connect.assert_awaited_once()
    dedupe.assert_called_once_with(client)
    limits.assert_called_once_with(client)
