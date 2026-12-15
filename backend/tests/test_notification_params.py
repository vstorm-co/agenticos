"""What an inbox row hands the console to word itself, and nothing more."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.agents.capabilities.budget import BudgetExceeded, BudgetScope, usd
from app.db.models.notification import Notification, NotificationEventType
from app.schemas.notification import NotificationRead


def _row(event_type: NotificationEventType, context: dict[str, object] | None) -> Notification:
    return Notification(
        id=uuid4(),
        event_type=event_type.value,
        summary="English summary",
        context_url=None,
        render_context=context,
        read_at=None,
        created_at=datetime.now(UTC),
    )


def _params(event_type: NotificationEventType, context: dict[str, object] | None):
    return NotificationRead.from_row(_row(event_type, context), strip_context_url=False).params


def test_a_budget_stop_hands_over_its_numbers_and_none_of_the_rest():
    context = {
        "agent_name": "Probe agent",
        "scope": "agent",
        "limit_usd": "0.0005",
        "spent_usd": "0.0008",
        "reason": "Agent monthly budget exhausted: $0.0008 spent of $0.0005 limit",
        "run_url": "https://console.example/agents/1?org=2",
        "org_name": "Acme",
        "routine_failure_owner_id": str(uuid4()),
    }
    assert _params(NotificationEventType.BUDGET_EXCEEDED, context) == {
        "agent_name": "Probe agent",
        "scope": "agent",
        "limit_usd": "0.0005",
        "spent_usd": "0.0008",
    }


def test_a_department_s_budget_stop_names_the_department():
    context = {
        "agent_name": "Probe agent",
        "scope": "group",
        "limit_usd": "10",
        "spent_usd": "10.02",
        "subject": "Sales",
    }
    assert _params(NotificationEventType.BUDGET_EXCEEDED, context) == context


def test_an_approval_request_hands_over_only_the_agent_name():
    context = {
        "agent_name": "Memory probe",
        "approvals_url": "https://console.example/runs?tab=approvals",
        "tools": "remember",
        "asked_by": "",
    }
    assert _params(NotificationEventType.APPROVAL_REQUESTED, context) == {
        "agent_name": "Memory probe"
    }


def test_an_approval_parked_in_a_workflow_also_names_the_workflow():
    context = {
        "agent_name": "Memory probe",
        "workflow_name": "Inbound leads",
        "asked_by": "Asked in the workflow Inbound leads.",
    }
    assert _params(NotificationEventType.APPROVAL_REQUESTED, context) == {
        "agent_name": "Memory probe",
        "workflow_name": "Inbound leads",
    }


def test_a_department_warning_hands_over_its_share_as_text():
    context = {"group_name": "Sales", "share": 82, "limit": "100.00", "spent": "82.00"}
    assert _params(NotificationEventType.BUDGET_WARNING, context) == {
        "group_name": "Sales",
        "share": "82",
        "limit": "100.00",
    }


@pytest.mark.parametrize(
    ("event_type", "context"),
    [
        # Written before the numbers were kept: the English summary stands.
        (NotificationEventType.BUDGET_EXCEEDED, {"agent_name": "Probe", "reason": "cap"}),
        # Asked through a chat by somebody unverified: wording the console does not have.
        (
            NotificationEventType.APPROVAL_REQUESTED,
            {"agent_name": "Probe", "asked_by": "Asked in Slack by Ann (unverified)."},
        ),
        # A kind the console does not word.
        (NotificationEventType.RUN_FAILED, {"agent_name": "Probe"}),
        (NotificationEventType.BUDGET_EXCEEDED, None),
        # A value that is not a plain string or number.
        (
            NotificationEventType.APPROVAL_REQUESTED,
            {"agent_name": {"nested": "secret"}},
        ),
    ],
)
def test_no_params_where_the_console_cannot_word_the_row(event_type, context):
    assert _params(event_type, context) is None


def test_a_reader_served_another_wording_gets_no_params():
    row = _row(NotificationEventType.APPROVAL_REQUESTED, {"agent_name": "Probe", "asked_by": ""})
    read = NotificationRead.from_row(
        row, strip_context_url=True, summary_override="Probe's run is held, waiting on an approval"
    )
    assert read.params is None
    assert read.summary == "Probe's run is held, waiting on an approval"


@pytest.mark.parametrize(
    ("amount", "said"),
    [
        (Decimal("0.0005"), "$0.0005"),
        (Decimal("0.00005"), "$0.000050"),
        (Decimal("0"), "$0.00"),
        (Decimal("0.01"), "$0.01"),
        (Decimal("20"), "$20.00"),
    ],
)
def test_a_limit_below_a_cent_is_not_rounded_to_nothing(amount, said):
    assert usd(amount) == said


def test_a_refusal_names_a_sub_cent_limit_as_it_is():
    refusal = BudgetExceeded(
        limit_usd=Decimal("0.0005"), spent_usd=Decimal("0.0008"), scope=BudgetScope.AGENT
    )
    assert str(refusal) == "Agent monthly budget exhausted: $0.0008 spent of $0.0005 limit"


def test_a_workflow_approval_hands_over_its_title_and_a_step_s_own_notice_nothing():
    asked = {"approval_title": "Send the refund?"}
    assert _params(NotificationEventType.WORKFLOW_NOTIFICATION, asked) == {
        "approval_title": "Send the refund?"
    }
    assert _params(NotificationEventType.WORKFLOW_NOTIFICATION, {"text": "Deployed"}) is None


@pytest.mark.parametrize(
    ("event_type", "context", "served"),
    [
        (
            NotificationEventType.RUN_FAILED,
            {
                "wording": "run_failed",
                "agent_name": "Probe",
                "error": "Timed out",
                "run_url": "https://console.example/agents/1",
                "run_id": str(uuid4()),
            },
            {"wording": "run_failed", "agent_name": "Probe", "error": "Timed out"},
        ),
        (
            NotificationEventType.RUN_FAILED,
            {"wording": "routine_blocked", "routine_detail": "watch_auto_stopped", "failures": 3},
            {"wording": "routine_blocked", "routine_detail": "watch_auto_stopped", "failures": "3"},
        ),
        (
            NotificationEventType.RUN_FAILED,
            {
                "wording": "routine_blocked",
                "routine_detail": "run_partial",
                "partial_reason": "request_limit",
            },
            {
                "wording": "routine_blocked",
                "routine_detail": "run_partial",
                "partial_reason": "request_limit",
            },
        ),
        (
            NotificationEventType.BUDGET_EXCEEDED,
            {
                "wording": "routine_budget_paused",
                "routine_kind": "watch",
                "limit": "5.00",
                "spent": "5.10",
                "routine_budget_paused": True,
                "cause": "routine:watch:1:budget:2026-11-01",
            },
            {
                "wording": "routine_budget_paused",
                "routine_kind": "watch",
                "limit": "5.00",
                "spent": "5.10",
            },
        ),
        (
            NotificationEventType.INGESTION_COMPLETED,
            {
                "wording": "sync_completed",
                "collection_name": "Handbook",
                "ingested": 3,
                "updated": 0,
                "skipped": 1,
                "removed": 0,
                "failed": 0,
                "sync_url": "https://console.example/rag/1",
            },
            {
                "wording": "sync_completed",
                "collection_name": "Handbook",
                "ingested": "3",
                "updated": "0",
                "skipped": "1",
                "removed": "0",
                "failed": "0",
            },
        ),
        (
            NotificationEventType.SHARED_CHANGE_APPLIED,
            {
                "wording": "routine_access_expanded",
                "sources": "Linear, Sales drive",
                "routine_name": "Weekly digest",
                "routine_origin_id": str(uuid4()),
                "run_url": "https://console.example/routines",
            },
            {
                "wording": "routine_access_expanded",
                "sources": "Linear, Sales drive",
                "routine_name": "Weekly digest",
            },
        ),
        (
            NotificationEventType.SHARED_CHANGE_APPLIED,
            {"wording": "routine_access_expanded", "sources": "Linear"},
            {"wording": "routine_access_expanded", "sources": "Linear"},
        ),
        (
            NotificationEventType.CONFIGURATION_CHANGED,
            {"wording": "configuration_changed", "action": "settings.update", "url": "/admin"},
            {"wording": "configuration_changed"},
        ),
        (
            NotificationEventType.CONFIGURATION_CHANGED,
            {
                "wording": "configuration_changed",
                "action": "deployment.settings_updated",
                "actor_name": "Ada Admin",
                "fields": "maintenance mode",
                "url": "/admin",
            },
            {
                "wording": "configuration_changed",
                "actor_name": "Ada Admin",
                "fields": "maintenance mode",
            },
        ),
        (
            NotificationEventType.ROUTINE_MOVED_WITH_AGENT,
            {
                "wording": "routine_moved_with_agent",
                "agent_name": "Support",
                "actor_name": "Ada",
                "routine_name": "Weekly report",
                "routine_kind": "trigger",
                "moved": "archived",
                "agent_avatar": "https://example.com/a.png",
            },
            {
                "wording": "routine_moved_with_agent",
                "actor_name": "Ada",
                "agent_name": "Support",
                "routine_name": "Weekly report",
                "moved": "archived",
            },
        ),
        (
            NotificationEventType.RESOURCE_OWNER_CHANGED,
            {
                "wording": "resource_owner_given",
                "by_name": "Ada",
                "resource_kind": "routine",
                "resource_name": "Weekly report",
                "resource_id": "6f1c1f0e-1d7a-4f55-9a43-0c1c4b1c2a10",
                "paused": "true",
            },
            {
                "wording": "resource_owner_given",
                "by_name": "Ada",
                "resource_kind": "routine",
                "resource_name": "Weekly report",
                "paused": "true",
            },
        ),
        (
            NotificationEventType.RESOURCE_OWNER_CHANGED,
            {
                "wording": "resource_owner_taken",
                "by_name": "Ada",
                "resource_kind": "agent",
                "resource_name": "Support",
                "new_owner_name": "Grace",
            },
            {
                "wording": "resource_owner_taken",
                "by_name": "Ada",
                "resource_kind": "agent",
                "resource_name": "Support",
                "new_owner_name": "Grace",
            },
        ),
        (
            NotificationEventType.HOUSEKEEPING_MEMBER_INACTIVE,
            {
                "wording": "housekeeping_member_inactive",
                "resource_kind": "member",
                "resource_id": "6f1c1f0e-1d7a-4f55-9a43-0c1c4b1c2a10",
                "member_name": "Ada",
                "days": 45,
                "owned": 3,
            },
            {
                "wording": "housekeeping_member_inactive",
                "member_name": "Ada",
                "days": "45",
                "owned": "3",
            },
        ),
        (
            NotificationEventType.FINDING,
            {"wording": "morning", "findings": 0, "finished": 4, "learned": True, "url": "/x"},
            {"wording": "morning", "findings": "0", "finished": "4"},
        ),
        (
            NotificationEventType.SECURITY_EVENT,
            {"wording": "coalesced", "coalesced": "security_event", "action": "secret.created"},
            {"wording": "coalesced", "coalesced": "security_event"},
        ),
    ],
)
def test_a_worded_row_hands_over_its_wording_and_only_the_values_it_lists(
    event_type, context, served
):
    read = NotificationRead.from_row(_row(event_type, context), strip_context_url=False)
    assert read.params is None
    assert read.wording_params == served


@pytest.mark.parametrize(
    "context",
    [
        # A sentence this console does not know.
        {"wording": "something_new", "agent_name": "Probe"},
        # A required value missing.
        {"wording": "capability_requested", "agent_name": "Probe"},
        # A required value that is not plain text.
        {"wording": "briefing", "count": True},
        {"wording": "run_completed", "agent_name": {"nested": "secret"}},
    ],
)
def test_a_worded_row_the_console_cannot_word_keeps_its_english_summary(context):
    read = NotificationRead.from_row(
        _row(NotificationEventType.RUN_COMPLETED, context), strip_context_url=False
    )
    assert read.params is None
    assert read.wording_params is None


@pytest.mark.parametrize("wording", ["routine_budget_paused", "routine_blocked"])
def test_worded_budget_rows_do_not_expose_legacy_budget_params(wording: str):
    context = {
        "wording": wording,
        "routine_kind": "watch",
        "limit": "5",
        "spent": "6",
        "routine_detail": "run_budget",
    }
    read = NotificationRead.from_row(
        _row(NotificationEventType.BUDGET_EXCEEDED, context), strip_context_url=False
    )
    assert read.params is None  # An older console must retain the stored summary.
    assert read.wording_params is not None
    degraded = NotificationRead.from_row(
        _row(NotificationEventType.BUDGET_EXCEEDED, context),
        strip_context_url=True,
        summary_override="Redacted summary",
    )
    assert degraded.params is None
    assert degraded.wording_params is None


def test_notice_quote_is_typed_retained_and_removed_from_a_redacted_summary() -> None:
    from app.core.currency import ReportingQuote

    row = _row(
        NotificationEventType.BUDGET_EXCEEDED,
        {
            "reporting_quote": {"currency": "PLN", "units_per_usd": "4"},
            "agent_name": "Agent",
            "scope": "agent",
            "limit_usd": "25",
            "spent_usd": "26",
        },
    )
    read = NotificationRead.from_row(row, strip_context_url=False)
    assert read.reporting_quote == ReportingQuote(currency="PLN", units_per_usd="4")
    assert read.model_dump(mode="json")["reporting_quote"] == {
        "currency": "PLN",
        "units_per_usd": "4",
    }
    assert (
        NotificationRead.from_row(
            row, strip_context_url=True, summary_override="Attention needed"
        ).reporting_quote
        is None
    )
    legacy = _row(NotificationEventType.BUDGET_EXCEEDED, None)
    assert NotificationRead.from_row(legacy, strip_context_url=False).reporting_quote is None
