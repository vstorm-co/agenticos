"""Decision 1's catalog: mandatory-ness and the read-time content gate (#1598)."""

from app.db.models.notification import NotificationEventType
from app.services.notification_catalog import (
    CONTENT_GATE,
    MANDATORY_EVENT_TYPES,
    ContentGate,
    content_gate_for,
    is_mandatory,
)
from app.services.notification_center import _COALESCED_SUMMARY


class TestMandatoryEventTypes:
    def test_security_configuration_and_paused_work_events_are_mandatory(self):
        """A paused kind of background job stops until an owner resumes it, so
        no preference may silence it (#2219)."""
        assert {
            NotificationEventType.SECURITY_EVENT,
            NotificationEventType.CONFIGURATION_CHANGED,
            NotificationEventType.BACKGROUND_TASK_PAUSED,
        } == MANDATORY_EVENT_TYPES
        assert is_mandatory(NotificationEventType.SECURITY_EVENT) is True
        assert is_mandatory(NotificationEventType.CONFIGURATION_CHANGED) is True
        assert is_mandatory(NotificationEventType.BACKGROUND_TASK_PAUSED) is True

    def test_every_other_event_type_is_not_mandatory(self):
        for event_type in NotificationEventType:
            if event_type in MANDATORY_EVENT_TYPES:
                continue
            assert is_mandatory(event_type) is False


class TestContentGate:
    def test_an_event_with_no_gate_defaults_to_none(self):
        for event_type in (
            NotificationEventType.BUDGET_EXCEEDED,
            NotificationEventType.RUN_COMPLETED,
            NotificationEventType.RUN_FAILED,
            NotificationEventType.ROUTINE_MOVED_WITH_AGENT,
            NotificationEventType.RESOURCE_OWNER_CHANGED,
        ):
            assert event_type not in CONTENT_GATE
            assert content_gate_for(event_type) is ContentGate.NONE

    def test_the_answer_to_a_binding_request_is_the_requesters_and_needs_no_gate(self):
        assert NotificationEventType.CHANNEL_BINDING_DECIDED not in CONTENT_GATE
        assert content_gate_for(NotificationEventType.CHANNEL_BINDING_DECIDED) is ContentGate.NONE

    def test_every_catalogued_event_type_resolves_to_its_gate(self):
        expected = {
            NotificationEventType.APPROVAL_REQUESTED: ContentGate.DEGRADE,
            NotificationEventType.USAGE_REPORT: ContentGate.RUNS_VIEW,
            NotificationEventType.AGENT_USAGE_REPORT: ContentGate.RUNS_VIEW,
            NotificationEventType.INGESTION_COMPLETED: ContentGate.COLLECTIONS_VIEW,
            NotificationEventType.INGESTION_FAILED: ContentGate.COLLECTIONS_VIEW,
            NotificationEventType.SECURITY_EVENT: ContentGate.ORG_ADMIN_OR_APP_ADMIN,
            NotificationEventType.CONFIGURATION_CHANGED: ContentGate.APP_ADMIN,
            NotificationEventType.ANNOUNCEMENT: ContentGate.ANNOUNCEMENT_AUDIENCE,
            NotificationEventType.ARTIFACT_OWNER_CHANGED: ContentGate.ARTIFACTS_VIEW,
            NotificationEventType.ARTIFACT_SHARE_REQUESTED: ContentGate.ARTIFACTS_VIEW,
            NotificationEventType.WORKFLOW_LOG_ALERT: ContentGate.WORKFLOWS_VIEW,
            NotificationEventType.CHANNEL_BINDING_REQUESTED: ContentGate.CHANNELS_MANAGE,
            NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED: ContentGate.HOUSEKEEPING_RESOURCE,
            NotificationEventType.HOUSEKEEPING_DIGEST: ContentGate.HOUSEKEEPING_DIGEST,
            NotificationEventType.HOUSEKEEPING_MEMBER_INACTIVE: ContentGate.HOUSEKEEPING_RESOURCE,
            NotificationEventType.CONTENT_REPORTED: ContentGate.MEMBERS_MANAGE,
            NotificationEventType.TABLE_CELLS_REVIEW: ContentGate.TABLES_VIEW,
        }
        for event_type, gate in expected.items():
            assert content_gate_for(event_type) is gate


class TestEveryMandatoryEventCanCoalesce:
    def test_each_one_has_a_sentence_for_its_own_overflow(self):
        """A mandatory event past its write budget is replaced by a coalesced
        row rather than dropped (#1762), and the replacement is looked up by
        event type. A third mandatory type added with no sentence would raise
        on the one path that exists to keep the guarantee."""
        assert set(_COALESCED_SUMMARY) == MANDATORY_EVENT_TYPES

    def test_no_other_event_type_has_one(self):
        """Nothing else is rate limited on the way in, so a sentence for it
        would be copy nobody can reach."""
        for event_type in NotificationEventType:
            if not is_mandatory(event_type):
                assert event_type not in _COALESCED_SUMMARY
