"""Telling a person something happened while they were not watching.

Every notification here is about a run nobody is looking at. A chat run that
stops on its budget says so on screen; the same run started by a Slack mention,
a schedule or an API call stops silently, and the first anyone hears of it is
when somebody asks why the agent went quiet. That gap is what this closes.

Four rules the callers depend on:

*Never raise into the caller.* A run that has already ended must not fail again
because a write here did. `NotificationCenterService.write(use_savepoint=True)`
absorbs a failure into a rolled-back savepoint and logs it, rather than
poisoning the transaction that just recorded the run's own outcome.

*Never block the caller.* Writing a row is a database insert already inside
the caller's own transaction - no mail server is contacted here at all.
Actually sending the resulting email, and retrying one that failed, is
`notification_delivery_sweep`'s job, off its own claimed queue.

*Never notify twice for the same fact.* A budget breach is reported once per
run, at the moment the run is recorded as stopped - not per model request that
was refused. Enforced by the database now: `occurrence_id` is the run id for
most of these (the parked approval ids for `approval_requested`, since a
resumed run can park again on a new gated call under the same run id; `(subject,
period, window_start)` for a report), unique per recipient.

*Never mail somebody who opted out.* Each kind of email here maps to one
preference on the user (`/settings/notifications`), consulted by the write
path per recipient, per channel - identity is resolved here, independent of
any preference; `NotificationCenterService` is what decides whether a
channel is actually enabled for the person it is for.

Who hears about an agent is the agent's own configuration
(:class:`~app.agents.spec.NotificationSpec`), because the alerts are about an
agent. A deployment-wide audience made the noisy agent and the one nobody may
miss the same setting, so the only way to quieten the first was to go deaf to the
second.

The one exception is the *organization's* monthly cap. That limit stops every
agent in the organization, its ceiling is set in the organization's settings and
an agent's author cannot raise it - so its alert goes to the people who can, and
no spec can redirect it.
"""

import hashlib
import json
import logging
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cache
from typing import Literal, TypedDict
from urllib.parse import urlencode
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.approval import private_approval_fields
from app.agents.capabilities.budget import BudgetScope
from app.agents.mcp import PLATFORM_MCP_PREFIX, tool_prefix
from app.agents.spec import AgentSpec, AlertAudience, AlertSpec
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.currency import sum_usd
from app.core.permissions import OrgRoleName, Perm
from app.core.redaction import scrubbed
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, PartialReason, RunStatus, RunSurface, ToolApproval
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.artifact import Artifact
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.case_generation import CaseGeneration, GenerationStatus
from app.db.models.context import ContextFile
from app.db.models.eval_run import EvalRun, EvalRunPurpose, EvalRunStatus
from app.db.models.eval_suite import EvalSuite, EvalSuiteResult, EvalSuiteResultStatus
from app.db.models.improvement import CriterionDetail
from app.db.models.mcp_connection import McpConnection
from app.db.models.notification import NotificationChannel, NotificationEventType
from app.db.models.promotion_gate import PromotionOverride
from app.db.models.rag_document import RAGDocument
from app.db.models.resource_grant import Visibility
from app.db.models.skill import Skill
from app.db.models.watch import Watch, WatchAttemptStatus
from app.db.models.workflow import Workflow
from app.db.models.workflow_log_alert import WorkflowLogAlertRule
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus
from app.repositories import agent as agent_repo
from app.repositories import agent_exposure as agent_exposure_repo
from app.repositories import agent_run as agent_run_repo
from app.repositories import agent_trigger as agent_trigger_repo
from app.repositories import channel_bot as channel_bot_repo
from app.repositories import channel_identity as channel_identity_repo
from app.repositories import conversation_member as conversation_member_repo
from app.repositories import eval_suite as eval_suite_repo
from app.repositories import group as group_repo
from app.repositories import member as member_repo
from app.repositories import notification as notification_repo
from app.repositories import organization as organization_repo
from app.repositories import user as user_repo
from app.repositories import watch as watch_repo
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.change_event import ChangeEvent
from app.schemas.eval_suite import EvalSuiteSummary, ThresholdReason
from app.schemas.housekeeping import HousekeepingDigest, HousekeepingDigestOrganization
from app.schemas.improvement import NextStepBlocked
from app.schemas.notification import CriterionSources, MovedCriterion
from app.services.authz import PrincipalService
from app.services.channels.base import platform_name
from app.services.currency import CurrencyService
from app.services.mcp_catalog import CATALOG
from app.services.notification_center import (
    APPROVABLE_BY,
    APPROVABLE_CALLS,
    NotificationCenterService,
    absolute_context_url,
)
from app.services.outcome import OutcomeService, routine_failure_cause
from app.services.spend import hour_start, month_start, organization_spend_since

logger = logging.getLogger(__name__)

_KEEP_STOPS_IT = "Keep it to stop this; Remind me later doesn't."
"""What a warning about a planned housekeeping action says stops it."""

# Who answers for the organization. Owners and admins because they answer for
# the spend; a builder can create an agent but is not who gets called when the
# organization's month runs out.
_ESCALATION_ROLES = [OrgRoleName.OWNER.value, OrgRoleName.ADMIN.value]

# The console page a security event's `context_url` opens, by the audited
# entry's `target_type` - the same resource an admin would go check. A type
# this plan's curated call sites never produce falls back to `/admin`.
_SECURITY_EVENT_PATH: dict[str, str] = {
    "secret": "/vault",
    "sandbox_connection": "/sandboxes",
    "user": "/admin/users",
}

# One static sentence per audited action, deliberately not built from
# `AppAdminAuditLog.details` - that JSONB is written by services with no
# obligation to keep every field safe for a broad, mandatory notification
# (`exceptions-security.md`'s "a value, not a row" rule is about API
# responses, but the same caution applies to an email every admin gets).
_SECURITY_EVENT_SUMMARY: dict[str, str] = {
    "admin.user.impersonate": "An administrator started impersonating a user.",
    "admin.user.impersonation_ended": "An administrator ended an impersonation session.",
    "admin.user.update": "An administrator updated a user account.",
    "admin.user.deployment_admin": "An administrator changed deployment admin access.",
    "admin.user.email_confirmation": "An administrator changed whether a user's email address is confirmed.",
    "admin.user.delete": "An administrator deleted a user account.",
    "secret.created": "A vault secret was created.",
    "secret.rotated": "A vault secret was rotated.",
    "secret.updated": "A vault secret was updated.",
    "secret.deleted": "A vault secret was deleted.",
    "secret.dropbox_revocation_failed": (
        "Dropbox did not revoke an authorization AgenticOS stopped using. "
        "Disconnect the app under Connected apps in that Dropbox account."
    ),
    "sandbox_connection.created": "A sandbox connection was created.",
    "sandbox_connection.deleted": "A sandbox connection was deleted.",
}


def approval_occurrence_id(approval_ids: Iterable[UUID]) -> str:
    """The key of the approval-request notification for exactly this set of approvals.

    A digest of the sorted ids, since `occurrence_id` is `String(255)` and a pause on
    seven or more calls overflows the joined ids.
    """
    return hashlib.sha256(":".join(sorted(str(i) for i in approval_ids)).encode()).hexdigest()


def agent_face(agent: Agent) -> dict[str, str | bool | int | None]:
    """Which agent a notification is about, kept so the inbox can draw its face.

    In `render_context` beside the name the email reads: the row is the one
    record of the event, and an id there is what lets the bell show the agent
    rather than a dot.
    """
    return {
        "agent_id": str(agent.id),
        "agent_slug": agent.slug,
        "agent_has_avatar": agent.has_avatar,
        "agent_avatar_color": agent.avatar_color,
    }


def _outcome_links(run: AgentRun) -> dict[str, str]:
    """Where the outcome this notification opens came from: the run, and the chat it is in.

    Kept in `render_context` with the rest, so the shared outcome can show its card in
    that chat and close when the run's approvals are decided (#2575).
    """
    links = {"run_id": str(run.id)}
    if run.routine_origin_id is not None:
        links.update(routine_origin_id=str(run.routine_origin_id), routine_kind=run.routine_kind)
    if run.routine_kind == "watch" and run.routine_origin_id is not None:
        links["cause"] = f"watch:{run.routine_origin_id}"
    if run.conversation_id is not None:
        links["conversation_id"] = str(run.conversation_id)
    policy = (run.routine_policy or {}).get("approved_sources")
    if isinstance(policy, dict) and policy.get("project_id") is not None:
        try:
            links["project_id"] = str(UUID(str(policy["project_id"])))
        except ValueError:
            links["project_id"] = ""  # An invalid stored binding remains ineligible for delivery.
    return links


def _security_event_summary(entry: AppAdminAuditLog) -> str:
    return _SECURITY_EVENT_SUMMARY.get(
        entry.action, f"A privileged action was recorded: {entry.action}"
    )


RoutineDetail = Literal[
    "run_failed",
    "run_budget",
    "run_guardrail",
    "run_partial",
    "trigger_auto_stopped",
    "computer_start_failed",
    "review_sources",
    "desktop_review",
    "computer_waiting",
    "source_changed",
    "agent_misconfigured",
    "chat_unavailable",
    "needs_agent",
    "access_revoked",
    "source_unavailable",
    "not_completed",
    "budget_paused",
    "delivery_unavailable",
    "watch_auto_stopped",
]
"""What a routine needing attention is told to do; the console words each in its language."""

_PARTIAL_REASON_WORDS: dict[str, str] = {
    PartialReason.REQUEST_LIMIT.value: "it reached its step limit",
    PartialReason.TOOL_CALLS_LIMIT.value: "it reached its tool-call limit",
    PartialReason.GOAL_UNMET.value: "it did not meet its goal",
    PartialReason.UNVERIFIED.value: "its work was not verified",
}
"""The English for each `partial_reason`; the console words them in its language."""

_ROUTINE_DETAIL: dict[RoutineDetail, str] = {
    "run_failed": "The run did not finish successfully. Review Activity before retrying.",
    "run_budget": "The run stopped on a spending limit. Review its budget and Activity.",
    "run_guardrail": "A guardrail stopped the run. Review Activity and its policy.",
    "run_partial": "The run finished with a partial answer: {reason}.",
    "trigger_auto_stopped": "Paused automatically after {failures} unsuccessful executions. "
    "Review Activity and resume when ready.",
    "computer_start_failed": "Three attempts to start on its computer failed before model "
    "admission. Review the failure before resuming.",
    "review_sources": "Review this routine's sources in its settings before running it again.",
    "desktop_review": "Review its device, folder and operations in the desktop app, then "
    "resume it.",
    "computer_waiting": "Waiting for its approved computer. Reconnect it or review this "
    "routine's folder permission in the desktop app.",
    "source_changed": "A reviewed source is unavailable or changed. Inspect its connection "
    "and the routine's sources.",
    "agent_misconfigured": "The agent cannot run with its current configuration. Review its "
    "published version and routine settings.",
    "chat_unavailable": "Its answer is in Activity, but its chosen chat is unavailable.",
    "needs_agent": "Select its agent and approve its sources.",
    "access_revoked": "Review its account connection and current access.",
    "source_unavailable": "Its source cannot currently be read.",
    "not_completed": "Its check did not complete successfully; review Activity.",
    "budget_paused": "Its check reached a run limit; review Activity and its budget.",
    "delivery_unavailable": "Its source chat is unavailable. Review its delivery destination.",
    "watch_auto_stopped": "Paused automatically after {failures} unsuccessful checks. Review "
    "Activity and resume when ready.",
}

ReportPeriod = Literal["weekly", "monthly"]

_PERIOD_DAYS: dict[ReportPeriod, int] = {"weekly": 7, "monthly": 30}

BUDGET_WARNING_SHARE = Decimal("0.8")
"""How much of a department's month is spent before its lead hears about it."""

ROUTINE_EXCERPT_CHARS = 200
"""How much of a routine's answer its notification carries - enough to decide to open it."""

APPROVAL_EMAIL_CALLS = 3
"""How many parked calls an approval email spells out; it counts the rest."""

APPROVAL_EMAIL_VALUE_CHARS = 140
"""How much of one argument an approval email quotes before it stops."""

# The arguments an approval email quotes are the ones the console's approval card
# shows before its Details fold (`frontend/src/lib/approval-view.ts`): where the
# call sends or writes, and the one argument that says what it is about. These
# lists are that file's, in its order.
_DESTINATION_ARGS = (
    "to",
    "cc",
    "bcc",
    "recipient",
    "recipients",
    "email",
    "channel",
    "channel_id",
    "chat_id",
    "owner",
    "repo",
    "repository",
    "url",
    "start_url",
    "host",
    "path",
    "file_path",
    "account",
)
_TELLING_ARGS = (
    "command",
    "cmd",
    "query",
    "q",
    "url",
    "path",
    "file_path",
    "title",
    "subject",
    "name",
    "to",
    "text",
    "content",
    "message",
    "prompt",
    "task",
)
_WRAPPER_ARGS = ("task", "record", "data", "draft", "payload", "values")

# An argument named like a credential is never quoted, whatever its value looks
# like: the redactor finds a key by its shape, and `"password": "hunter2"` has none.
_CREDENTIAL_NAME = re.compile(
    r"pass(?:word|wd|phrase)|secret|token|api_?key|access_?key|private_?key|authori[sz]ation"
    r"|cookie|credential",
    re.IGNORECASE,
)
_OPAQUE_ID = re.compile(r"^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$", re.IGNORECASE)


class ApprovalEmailField(TypedDict):
    label: str
    value: str


class ApprovalEmailCall(TypedDict):
    """One parked call as an approval email shows it, kept in `render_context`."""

    action: str
    tool: str
    account: str
    delegate: str
    fields: list[ApprovalEmailField]
    more: str


@cache
def _catalog_services() -> dict[str, str]:
    """Each catalog server's tool prefix, and the name people know it by."""
    return {tool_prefix(entry.key): entry.name for entry in CATALOG}


def _sentence(words: Sequence[str]) -> str:
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def approval_action(tool_id: str) -> str:
    """What a parked call does, in words, the way the console's approval card says it.

    `agenticos_publish_agent` reads "Publish agent in AgenticOS", a catalog server's
    `notion_notion-search` "Search in Notion", and any other tool its name spelled
    out - `send_email` is "Send email". A prefix names a service only where the
    catalog knows it or the rest carries the hyphens MCP servers use and this
    platform's own tools never do; otherwise `send_email` would be "Email in Send".
    """
    service, _, rest = tool_id.partition("_")
    services = _catalog_services()
    if rest and (service == PLATFORM_MCP_PREFIX or service in services or "-" in rest):
        words = [word for word in re.split(r"[-_]+", rest) if word and word.lower() != service]
        if words:
            name = "AgenticOS" if service == PLATFORM_MCP_PREFIX else services.get(service)
            return f"{_sentence(words)} in {name or service.capitalize()}"
    return _sentence([word for word in re.split(r"[-_]+", tool_id) if word]) or tool_id


def _plain(value: object) -> str:
    """A scalar argument as one line of text; empty for anything else."""
    if isinstance(value, str) or (isinstance(value, int | float) and not isinstance(value, bool)):
        return " ".join(str(value).split())
    return ""


def _quoted(value: object) -> str | None:
    """An argument's value as an email may quote it, or `None` when it says nothing.

    One line, with any credential the redactor finds replaced and every invisible or
    direction-changing character written out - an email is a reason to approve, and
    text that reads differently from what the call will be given must not be one.
    An id that is only an id names nothing to the reader and is left for the console.
    """
    if isinstance(value, list):
        text = ", ".join(part for part in map(_plain, value) if part)
    else:
        text = _plain(value)
    if not text or _OPAQUE_ID.match(text):
        return None
    shown = "".join(
        f"\\u{{{ord(char):04X}}}" if unicodedata.category(char) in ("Cc", "Cf") else char
        for char in scrubbed(text)
    )
    if len(shown) <= APPROVAL_EMAIL_VALUE_CHARS:
        return shown
    return f"{shown[: APPROVAL_EMAIL_VALUE_CHARS - 1].rstrip()}…"


def _says_something(value: object) -> bool:
    """Whether the console lists an argument at all: it leaves out the empty ones."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(map(_says_something, value))
    if isinstance(value, dict):
        return any(map(_says_something, value.values()))
    return True


def _label(path: str) -> str:
    """`payload.file_path` as the console titles an argument: "Payload", "File Path", joined
    by a single right-pointing angle quotation mark."""
    return " \u203a ".join(
        " ".join(word.capitalize() for word in re.split(r"[-_]+", part) if word)
        for part in path.split(".")
    )


def _approval_fields(args: Mapping[str, object]) -> tuple[list[ApprovalEmailField], int]:
    """The arguments a decision is made on, and how many others stay in the console.

    Where the call goes first - at the top level, then inside the objects a call wraps
    its subject in - and then the one argument that says what it is about.
    """
    scopes: list[tuple[str, Mapping[str, object]]] = [("", args)]
    scopes += [
        (f"{wrapper}.", nested)
        for wrapper in _WRAPPER_ARGS
        if isinstance(nested := args.get(wrapper), dict)
    ]
    shown: dict[str, str] = {}

    def show(path: str, name: str, value: object) -> bool:
        quoted = None if _CREDENTIAL_NAME.search(name) else _quoted(value)
        if quoted is not None:
            shown.setdefault(path, quoted)
        return quoted is not None

    for prefix, scope in scopes:
        for name in _DESTINATION_ARGS:
            show(f"{prefix}{name}", name, scope.get(name))
    candidates = [
        (f"{prefix}{name}", name, scope.get(name))
        for prefix, scope in scopes
        for name in _TELLING_ARGS
    ]
    # The agent's own `reason` for asking is never what the call is about.
    candidates += [(name, name, value) for name, value in args.items() if name != "reason"]
    for path, name, value in candidates:
        if isinstance(value, str) and show(path, name, value):
            break
    left = sum(1 for name, value in args.items() if name not in shown and _says_something(value))
    fields = [ApprovalEmailField(label=_label(path), value=value) for path, value in shown.items()]
    return fields, left


def approval_email_calls(approvals: Sequence[ToolApproval]) -> list[ApprovalEmailCall]:
    """The first few parked calls as an approval email shows them.

    Built when the run parks and kept in `render_context`, like the rest of what the
    email reads. The keys a capability marks private are never in it, whoever reads
    it: the queue shows them only to somebody who may see the run, and who that is
    cannot be settled for an email written once for every recipient.
    """
    # Imported here: the approvals service reaches this module through its chat handback.
    from app.services.approvals import withhold

    calls: list[ApprovalEmailCall] = []
    for approval in approvals[:APPROVAL_EMAIL_CALLS]:
        args, _ = withhold(
            private_approval_fields(approval.capability_tool_id),
            tool_args=approval.tool_args,
            context=None,
        )
        fields, left = _approval_fields(args)
        calls.append(
            ApprovalEmailCall(
                action=approval_action(approval.tool_id),
                tool=approval.tool_id,
                account=approval.account or "",
                delegate=approval.subagent_name or "",
                fields=fields,
                more=f"{left} more {'argument' if left == 1 else 'arguments'} in the console"
                if left
                else "",
            )
        )
    return calls


def _wanted(calls: Sequence[ApprovalEmailCall], total: int) -> str:
    """What the agent wants to do, to follow "wants to" in a sentence; empty for no call."""
    if total > 1:
        return f"make {total} tool calls"
    if not calls:
        return ""
    action = calls[0]["action"]
    return action[:1].lower() + action[1:]


def onlooker_approval_calls(calls: object) -> list[ApprovalEmailCall]:
    """Stored approval-email calls as somebody who may not decide them reads them.

    What each call is and which account it acts as - all the tool list ever told
    them - and nothing it would be given or who is asking: without
    `approvals:decide` the queue shows them none of that. A row stored before the
    calls were kept has none, and its email falls back to the tool list.
    """
    if not isinstance(calls, list):
        return []
    return [
        ApprovalEmailCall(
            action=str(call.get("action", "")),
            tool=str(call.get("tool", "")),
            account=str(call.get("account", "")),
            delegate="",
            fields=[],
            more="",
        )
        for call in calls
        if isinstance(call, dict)
    ]


OwnedKind = Literal["agent", "workflow", "collection", "skill", "dataset", "routine", "eval_suite"]
"""What can change hands (:mod:`app.services.ownership`), by the key its notice carries."""

_OWNED_NOUNS: dict[OwnedKind, str] = {
    "agent": "agent",
    "workflow": "workflow",
    "collection": "knowledge base",
    "skill": "skill",
    "dataset": "dataset",
    "routine": "routine",
    "eval_suite": "eval suite",
}


class NotificationService:
    """Resolves who hears about a run, and writes the notification (#1598).

    Everything that used to be a spawned email here now ends in a
    `NotificationCenterService.write()` call - a durable, deduplicated,
    per-recipient row, not a fire-and-forget send. `docs/design/notification-
    center-plan.md`, Decisions 2-4, has the full reasoning; the short version
    is that a run's `finally` block deserves a write it can trust happened,
    not a coroutine handed to the background and never checked again. Actually
    sending the resulting email - re-deriving the approval split, retrying a
    transient failure - is `notification_delivery_sweep`'s job, not this one.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._center = NotificationCenterService(db)

    async def budget_exceeded(
        self,
        run: AgentRun,
        *,
        agent: Agent,
        spec: AgentSpec,
        reason: str,
        scope: BudgetScope,
        limit_usd: Decimal | None = None,
        spent_usd: Decimal | None = None,
        subject: str | None = None,
    ) -> set[UUID]:
        """The run stopped because a limit was reached.

        Which limit decides who hears. An agent's own cap is its author's to
        raise, so the agent's `budget` alert says who is told - by default the
        admins and the owner. The organization's cap is nobody's to raise from a
        spec: it stopped this run and is about to stop every other one, so it
        goes to the administrators regardless of what any agent asks for. A
        department's is set by an administrator and is its lead's to argue for,
        so it reaches both (#2072).
        """
        if scope is BudgetScope.RUN:
            # A ceiling one caller set for one run - a workflow step's - is
            # reported by that caller: the workflow run fails with it.
            return set()
        if scope is BudgetScope.ORGANIZATION:
            recipients = await self._administrator_ids(run.organization_id)
        elif scope is BudgetScope.GROUP:
            groups = await self._capped_groups(run)
            recipients = await self._department_audience(
                run.organization_id, [group.id for group in groups]
            )
        else:
            recipients = await self._audience_ids(
                spec.notifications.budget,
                organization_id=run.organization_id,
                owner_user_id=agent.owner_user_id,
                initiator_user_id=run.user_id,
            )
        if not recipients:
            return set()

        quote = await CurrencyService(self.db).reporting_quote(run.organization_id)
        budget_reason = (
            f"{scope.value} budget exhausted "
            f"({CurrencyService.amount(quote, spent_usd)} spent; "
            f"{CurrencyService.amount(quote, limit_usd)} limit)."
            if limit_usd is not None and spent_usd is not None
            else reason
        )
        budget_summary = f"{agent.name} stopped: {budget_reason}"
        native_context: dict[str, str] = {}
        owner: UUID | None = None
        incident_reason: Literal["run", "check", "delivery"] = "run"
        clock = run.ended_at or run.started_at
        if (
            run.routine_origin_id is not None
            and run.parent_run_id is None
            and clock is not None
            and scope is BudgetScope.AGENT
        ):
            if run.routine_kind == "trigger":
                trigger = await agent_trigger_repo.get_by_id(
                    self.db, run.routine_origin_id, fresh=True, for_update=True
                )
                if (
                    trigger is not None
                    and trigger.organization_id == run.organization_id
                    and trigger.is_active
                    and (run.user_id is None or run.user_id == trigger.created_by_user_id)
                ):
                    owner = trigger.created_by_user_id
            elif run.routine_kind == "watch":
                watch = await watch_repo.get_by_id(
                    self.db, run.routine_origin_id, fresh=True, for_update=True
                )
                if (
                    watch is not None
                    and watch.organization_id == run.organization_id
                    and watch.is_active
                    and run.user_id == watch.user_id
                ):
                    owner = watch.user_id
                    incident_reason = "check"
            if owner is not None:
                kind: Literal["trigger", "watch"] = (
                    "watch" if run.routine_kind == "watch" else "trigger"
                )
                cause = routine_failure_cause(kind, run.routine_origin_id, incident_reason)
                if owner in recipients and kind == "trigger":
                    latest = await agent_run_repo.latest_terminal_for_trigger(
                        self.db,
                        organization_id=run.organization_id,
                        trigger_id=run.routine_origin_id,
                    )
                    if latest != run.id:
                        recipients.discard(owner)
                if owner in recipients and kind == "watch":
                    activation = run.routine_activation_at or run.started_at
                    if (
                        watch is not None
                        and watch.last_attempt_at is not None
                        and (activation is None or watch.last_attempt_at > activation)
                    ):
                        recipients.discard(owner)
                if owner in recipients:
                    occurrence = await OutcomeService(self.db).routine_failure_occurrence(
                        organization_id=run.organization_id,
                        user_id=owner,
                        cause=cause,
                        observed_at=clock,
                        summary=budget_summary,
                        run_id=run.id,
                    )
                    if occurrence is None:
                        recipients.discard(owner)
                native_context = {
                    "routine_failure_owner_id": str(owner),
                    "routine_origin_id": str(run.routine_origin_id),
                    "routine_kind": kind,
                    "routine_failure_reason": incident_reason,
                    "routine_observed_at": clock.isoformat(),
                    "cause": cause,
                    **_outcome_links(run),
                }
                native_context["cause"] = cause
        if not recipients:
            return set()
        organization = await organization_repo.get_by_id(self.db, run.organization_id)
        organization_name = organization.name if organization else "your organization"
        run_path = self._link(f"/agents/{agent.id}", run.organization_id)
        render_context = {
            "reporting_quote": quote.model_dump(mode="json"),
            "agent_name": agent.name,
            **agent_face(agent),
            "org_name": organization_name,
            "reason": budget_reason,
            "spent": f"{run.cost_usd:.2f}" if run.cost_usd is not None else "0.00",
            "reported_spent": CurrencyService.amount(
                quote, None if run.cost_is_partial else run.cost_usd
            ),
            # The refusal's own numbers, which the console words in the reader's
            # language; `reason` above is the same sentence in English.
            **(
                {"scope": scope.value, "limit_usd": str(limit_usd), "spent_usd": str(spent_usd)}
                if limit_usd is not None and spent_usd is not None
                else {}
            ),
            # Which department's cap, when it was one: a person can be in several.
            **({"subject": subject} if subject else {}),
            "run_url": absolute_context_url(run_path),
            "app_name": settings.PROJECT_NAME,
            **native_context,
        }
        written = await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.BUDGET_EXCEEDED,
            # The hourly breaker refuses every unattended run until the hour ends,
            # and the owner hears once an hour, not once a refused fire.
            occurrence_id=(
                f"{agent.id}:hour:{hour_start(clock):%Y-%m-%dT%H}"
                if scope is BudgetScope.HOUR
                else str(run.id)
            ),
            summary=budget_summary,
            context_url=run_path,
            render_context=render_context,
            organization_id=run.organization_id,
            # `finish` cannot afford a write failure here to poison the
            # transaction that just recorded the run's own outcome.
            use_savepoint=True,
        )

        return {notification.recipient_user_id for notification in written}

    async def department_budget_warnings(self, run: AgentRun) -> None:
        """Warn when a department this run's person is in has used 80% of its month (#2072).

        Checked after every run, because any run can be the one that crosses.
        Once per department per month: the occurrence is the department and the
        month, so the run that crosses tells its lead and the administrators and
        every later one is a no-op insert.
        """
        for group in await self._capped_groups(run):
            spent = await agent_run_repo.sum_cost_since(
                self.db,
                organization_id=run.organization_id,
                since=month_start(),
                group_id=group.id,
            )
            if spent < group.monthly_budget_usd * BUDGET_WARNING_SHARE:
                continue
            recipients = await self._department_audience(run.organization_id, [group.id])
            share = int(spent / group.monthly_budget_usd * 100)
            quote = await CurrencyService(self.db).reporting_quote(run.organization_id)
            await self._center.write(
                recipients=list(recipients),
                event_type=NotificationEventType.BUDGET_WARNING,
                occurrence_id=f"{group.id}:{month_start():%Y-%m}",
                summary=(
                    f"{group.name} has used {share}% of its "
                    f"{CurrencyService.amount(quote, group.monthly_budget_usd)} monthly budget."
                ),
                context_url=self._link(f"/groups/{group.id}", run.organization_id),
                render_context={
                    "reporting_quote": quote.model_dump(mode="json"),
                    "group_name": group.name,
                    "spent": f"{spent:.2f}",
                    "limit": str(group.monthly_budget_usd),
                    "share": share,
                },
                organization_id=run.organization_id,
                use_savepoint=True,
            )

    async def _capped_groups(self, run: AgentRun) -> list[group_repo.CappedGroup]:
        """The capped departments of whoever started the run; none for a run nobody did."""
        if run.user_id is None:
            return []
        return await group_repo.capped_groups_for_member(
            self.db, organization_id=run.organization_id, user_id=run.user_id
        )

    async def _department_audience(self, organization_id: UUID, group_ids: list[UUID]) -> set[UUID]:
        """The administrators, and whoever leads these departments."""
        administrators = await self._administrator_ids(organization_id)
        return administrators | set(await group_repo.lead_ids(self.db, group_ids))

    async def approval_requested(
        self, run: AgentRun, *, agent: Agent, spec: AgentSpec, approvals: list[ToolApproval]
    ) -> None:
        """A tool call is parked and the run is waiting on a person.

        The default audience is whoever started the run *and* the administrators,
        which covers the case that made this necessary: a scheduled or channel
        run has no initiator, and a queue nobody is told about is a run that sits
        parked until it is noticed. An agent whose approvals should only ever
        reach the person who asked says so in its spec.

        Room calls reach only current members of the room, including when
        the agent names administrators. The inbox and delivery worker recheck
        this membership before showing the notice.

        **Written once per recipient, regardless of who may actually decide.**
        `approvals:decide` belongs to `owner`, `admin` and `operator`; a builder
        starting their own agent from the chat is the ordinary initiator and
        holds none of it. Splitting the audience into "gets the request" and
        "gets the fact" used to happen here, at write time - now it happens at
        send time (`notification_delivery_sweep`), against each recipient's
        *current* standing rather than a snapshot from the moment the run
        parked: `render_context` carries everything either email variant
        needs, and the sweep picks the key. The inbox read path makes the same
        choice independently, for the same reason (Decision 7).
        """
        recipients = await self._audience_ids(
            spec.notifications.approvals,
            organization_id=run.organization_id,
            owner_user_id=agent.owner_user_id,
            initiator_user_id=run.user_id,
        )
        # Imported here: the approvals service reaches this module through its chat handback.
        from app.services.approvals import runs_as_its_person

        own = [
            str(approval.id)
            for approval in approvals
            if runs_as_its_person(
                always_asks=approval.always_asks, platform_call=approval.platform_call
            )
        ]
        # Only the run's person may approve their platform call, so they are told of it
        # whatever audience the agent's approval alert names, or none.
        person = (
            run.user_id
            if own
            and run.user_id is not None
            and await member_repo.list_member_ids_for(
                self.db, organization_id=run.organization_id, user_ids=[run.user_id]
            )
            else None
        )
        room_context: dict[str, list[str]] = {}
        # The room it runs in, and those a task or a follow-up quotes.
        rooms = [
            *([run.conversation_id] if run.was_in_room is True else []),
            *(run.source_room_ids or ()),
        ]
        for room_id in rooms:
            if room_id is None:
                return
            eligible = await conversation_member_repo.room_recipients(
                self.db,
                organization_id=run.organization_id,
                room_id=room_id,
                recipients=recipients | ({person} if person is not None else set()),
            )
            recipients.intersection_update(eligible)
            if person not in eligible:
                person = None
            room_context.setdefault("approval_room_ids", []).append(str(room_id))
        if person is not None:
            recipients.discard(person)
        elif not recipients:
            return

        # The queue, not the agent. This addressed `/agents/{id}` - the
        # Builder - where there is nothing to approve, so the one email whose
        # whole purpose is "somebody has to decide, now" landed a search away
        # from the decision while the run aged towards `expire_stale` (#935).
        # Not `&run=`: the Approve and Reject controls are on the queue row,
        # and below `lg` a focused run replaces the list - which would hide
        # them from the reader most likely to be on a phone.
        approvals_path = self._link("/runs?tab=approvals", run.organization_id)
        # With the account where the call names one: two mailboxes make "send mail"
        # a question the email should answer before anybody opens the queue.
        tools = [
            f"{approval.tool_id} ({approval.account})" if approval.account else approval.tool_id
            for approval in approvals
        ]
        # A workflow's step is waiting on the call too: say which workflow (#3938).
        workflow = (
            await self._workflow_of(run) if run.surface == RunSurface.WORKFLOW.value else None
        )
        asked_by, summary = await self._asked_by(run, agent, workflow=workflow)
        calls = approval_email_calls(approvals)
        left = len(approvals) - len(calls)
        render_context = {
            "agent_name": agent.name,
            **({"workflow_name": workflow} if workflow is not None else {}),
            **agent_face(agent),
            **_outcome_links(run),
            **room_context,
            "tools": ", ".join(tools) if tools else "a tool call",
            "wants_to": _wanted(calls, len(approvals)),
            "calls": calls,
            "calls_more": f"{left} more {'call' if left == 1 else 'calls'} in the console"
            if left
            else "",
            "asked_by": asked_by,
            "on_behalf_of": await self._on_behalf_of(run),
            "approvals_url": absolute_context_url(approvals_path),
            "app_name": settings.PROJECT_NAME,
        }
        occurrence_id = approval_occurrence_id(approval.id for approval in approvals)
        if person is not None:
            # In the conversation the call was asked in its card comes back; a run asked
            # in none waits in their Inbox, which lists it with or without the permission.
            own_path = self._link(
                "/inbox" if run.conversation_id is None else f"/chat?id={run.conversation_id}",
                run.organization_id,
            )
            await self._center.write(
                recipients=[person],
                event_type=NotificationEventType.APPROVAL_REQUESTED,
                occurrence_id=occurrence_id,
                summary=summary,
                context_url=own_path,
                render_context={
                    **render_context,
                    "approvals_url": absolute_context_url(own_path),
                    APPROVABLE_BY: str(person),
                    APPROVABLE_CALLS: own,
                },
                organization_id=run.organization_id,
                use_savepoint=True,
            )
            if not recipients:
                return
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.APPROVAL_REQUESTED,
            # The approval ids, not the run id (the design's own occurrence
            # key for this event): a resumed run can park again on a new
            # gated call while keeping the same `AgentRun.id`, and the dedup
            # constraint would otherwise discard the second request as a
            # repeat of the first, leaving the new approval to age towards
            # `expire_stale` with nobody told it exists. Every `ToolApproval`
            # is a fresh row with its own id, so a digest of the sorted set
            # is unique to this exact pause even when the run id repeats -
            # a digest rather than the joined ids themselves, since
            # `occurrence_id` is `String(255)` and seven or more approvals
            # parking at once already overflows a plain colon-joined list.
            occurrence_id=occurrence_id,
            summary=summary,
            context_url=approvals_path,
            render_context=render_context,
            organization_id=run.organization_id,
            use_savepoint=True,
        )

    async def _on_behalf_of(self, run: AgentRun) -> str:
        """Whose run is waiting, as the approvals queue names them; empty for nobody's.

        Not the publisher a chat stranger's run stands in for: they asked nothing,
        and `asked_by` names who did.
        """
        if run.user_id is None or run.initiated_by_publisher_fallback:
            return ""
        user = await user_repo.get_by_id(self.db, run.user_id)
        if user is None:
            return ""
        return user.full_name or user.email

    async def _asked_by(
        self, run: AgentRun, agent: Agent, *, workflow: str | None
    ) -> tuple[str, str]:
        """The sentence naming who asked, and the in-app summary, for an approval.

        A chat message from an unlinked person runs as the binding's publisher,
        so "your approval" would be wrong for the publisher who gets this and
        the email would otherwise never say a stranger asked. Wording only: the
        audience is still resolved from `run.user_id`.
        """
        summary = f"{agent.name} is waiting on your approval"
        if run.surface == RunSurface.WORKFLOW.value:
            if workflow is None:
                return "", summary
            return (
                f"Asked in the workflow {workflow}.",
                f"{agent.name} is waiting on your approval in {workflow}",
            )
        if not (run.initiated_by_publisher_fallback and run.channel_identity_id is not None):
            return "", summary
        identity = await channel_identity_repo.get_by_id(self.db, run.channel_identity_id)
        if identity is None:
            return "", summary
        platform = platform_name(identity.platform)
        name = agent_run_repo.chat_account_name(identity)
        asked = f"asked in {platform} by {name} (unverified)"
        bot_name = await self._chat_bot_name(run)
        through = f", through {bot_name}" if bot_name else ""
        return (
            f"Asked in {platform} by {name} (unverified){through}.",
            f"{agent.name} is waiting on an approval {asked}",
        )

    async def _workflow_of(self, run: AgentRun) -> str | None:
        """The name of the workflow whose agent step owns `run`, or none once it is gone."""
        node = await workflow_run_repo.find_node_run_for_agent_run(
            self.db, run.id, organization_id=run.organization_id
        )
        if node is None:
            return None
        workflows = await workflow_run_repo.workflows_for_runs(
            self.db,
            run_ids={node.workflow_run_id},
            organization_id=run.organization_id,
            public_only=False,
        )
        workflow = workflows.get(node.workflow_run_id)
        return workflow.name if workflow is not None else None

    async def _chat_bot_name(self, run: AgentRun) -> str | None:
        """The bot the run's chat reached the agent through, or none once it is unbound."""
        if run.exposure_id is None:
            return None
        exposure = await agent_exposure_repo.get(
            self.db, run.exposure_id, organization_id=run.organization_id
        )
        if exposure is None:
            return None
        bot = await channel_bot_repo.get_for_org(
            self.db, exposure.channel_bot_id, organization_id=run.organization_id
        )
        return bot.name if bot else None

    async def run_completed(self, run: AgentRun, *, agent: Agent) -> None:
        """A run finished on a surface nobody was watching live.

        `WEB` is excluded at the call site (`AgentRunnerService._notify`),
        where the surface is already in hand - the same distinction this
        module's own docstring draws: a chat run says so on screen, the same
        run fired by a schedule, a channel mention or an API call stops
        silently. The audience is whoever started it; a run with nobody
        attached (should one ever reach here) tells nobody rather than
        resolving to the whole administration for a fact nobody asked to
        follow.

        A run whose `user_id` is only the publisher standing in for an
        anonymous visitor - a public embed, a hosted page, an unlinked
        channel message - is excluded the same way: that person did not
        start this run, and a busy public surface would otherwise mail its
        publisher after every stranger's turn (`initiated_by_publisher_fallback`,
        the same distinction `sender_present` already draws at assembly time
        for exactly this reason, #1469).
        """
        if run.user_id is None or run.initiated_by_publisher_fallback:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=run.organization_id, user_ids=[run.user_id]
        )
        if not recipients:
            return
        run_path = self._link(f"/agents/{agent.id}", run.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.RUN_COMPLETED,
            occurrence_id=str(run.id),
            summary=f"{agent.name} finished a run.",
            context_url=run_path,
            render_context={
                "wording": "run_completed",
                "agent_name": agent.name,
                **agent_face(agent),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(run_path),
            },
            organization_id=run.organization_id,
            use_savepoint=True,
        )

    async def routine_finished(
        self,
        run: AgentRun,
        *,
        agent: Agent,
        routine_name: str | None,
        creator_id: UUID | None,
        answer: str,
        source_conversation_id: UUID | None = None,
    ) -> None:
        """A routine finished, told to whoever set it up with the start of what it said (#2301).

        `run_completed` names the agent and nothing else, which for a routine is
        the one fact the person already knew: they asked for it every Monday. The
        first lines of the answer are what makes the notification worth opening,
        and the creator is told whether or not the routine fires as them - a
        routine that runs as nobody still belongs to the person who made it.
        """
        if creator_id is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=run.organization_id, user_ids=[creator_id]
        )
        if not recipients:
            return
        name = routine_name or agent.name
        excerpt = " ".join(answer.split())
        if len(excerpt) > ROUTINE_EXCERPT_CHARS:
            excerpt = excerpt[: ROUTINE_EXCERPT_CHARS - 1].rstrip() + "…"
        target = (
            "/routines" if source_conversation_id is None else f"/chat/{source_conversation_id}"
        )
        path = self._link(target, run.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.RUN_COMPLETED,
            occurrence_id=str(run.id),
            summary=f"{name}: {excerpt}" if excerpt else f"{name} finished.",
            context_url=path,
            render_context={
                "wording": "routine_finished",
                "agent_name": agent.name,
                "routine_name": name,
                **_outcome_links(run),
                **(
                    {"conversation_id": str(source_conversation_id)}
                    if source_conversation_id is not None
                    else {}
                ),
                "excerpt": excerpt,
                **agent_face(agent),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(path),
            },
            organization_id=run.organization_id,
            use_savepoint=True,
        )

    async def routine_moved_with_agent(
        self,
        *,
        organization_id: UUID,
        owner_user_id: UUID | None,
        actor_user_id: UUID,
        routine_id: UUID,
        routine_kind: Literal["trigger", "watch"],
        routine_name: str | None,
        agent: Agent,
        restored: bool,
    ) -> None:
        """Tell somebody their routine or watch went into, or came out of, the archive with its agent.

        Only somebody other than the person who archived or restored the agent is
        told: that person saw the list in the confirmation. In-app only, because
        nothing went wrong and nothing has to be done today.
        """
        if owner_user_id is None or owner_user_id == actor_user_id:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[owner_user_id]
        )
        if not recipients:
            return
        actor = await user_repo.get_by_id(self.db, actor_user_id)
        actor_name = (actor.full_name or actor.email) if actor is not None else "Somebody"
        name = routine_name or "Your routine"
        summary = (
            f"{actor_name} restored the agent {agent.name}; {name} is back, paused."
            if restored
            else f"{actor_name} archived the agent {agent.name}; {name} was archived with it."
        )
        moment = "restored" if restored else "archived"
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.ROUTINE_MOVED_WITH_AGENT,
            occurrence_id=f"agent:{agent.id}:{moment}:{routine_kind}:{routine_id}:"
            f"{datetime.now(UTC).isoformat()}",
            summary=summary,
            context_url=self._link("/routines", organization_id),
            render_context={
                "wording": "routine_moved_with_agent",
                "agent_name": agent.name,
                "actor_name": actor_name,
                "routine_name": name,
                "routine_kind": routine_kind,
                "moved": moment,
                **agent_face(agent),
            },
            organization_id=organization_id,
            channels={NotificationChannel.IN_APP},
            use_savepoint=True,
        )

    async def routine_budget_paused(
        self,
        *,
        organization_id: UUID,
        owner_user_id: UUID | None,
        routine_id: UUID,
        routine_kind: Literal["trigger", "watch"],
        name: str | None,
        limit: Decimal,
        spent: Decimal,
        period_start: datetime,
    ) -> None:
        """Tell the owner once per monthly limit, without inventing a failed run."""
        if owner_user_id is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[owner_user_id]
        )
        if not recipients:
            return
        budget_name = (
            "your monthly proactive-work budget"
            if routine_kind == "watch"
            else "its monthly routine budget"
        )
        remedy = (
            "Ask an administrator to review the limit"
            if routine_kind == "watch"
            else "Increase the limit"
        )
        cause = f"routine:{routine_kind}:{routine_id}:budget:{period_start.date().isoformat()}"
        path = self._link("/routines", organization_id)
        quote = await CurrencyService(self.db).reporting_quote(organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.BUDGET_EXCEEDED,
            occurrence_id=f"{cause}:{limit.normalize()}",
            summary=(
                f"{name or 'Your routine'} is waiting: {budget_name} of "
                f"{CurrencyService.amount(quote, limit)} is used up "
                f"({CurrencyService.amount(quote, spent)} spent). {remedy} "
                "or wait for the next month to resume."
            ),
            context_url=path,
            render_context={
                "wording": "routine_budget_paused",
                "reporting_quote": quote.model_dump(mode="json"),
                **({"routine_name": name} if name else {}),
                "routine_budget_paused": True,
                "routine_origin_id": str(routine_id),
                "routine_kind": routine_kind,
                "cause": cause,
                "limit": str(limit),
                "spent": str(spent),
                "period_start": period_start.isoformat(),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def routine_blocked(
        self,
        *,
        organization_id: UUID,
        owner_user_id: UUID | None,
        routine_id: UUID,
        routine_kind: Literal["trigger", "watch"],
        reason: Literal["run", "check", "delivery"],
        name: str | None,
        detail: RoutineDetail,
        observed_at: datetime,
        failures: int = 0,
        run: AgentRun | None = None,
        conversation_id: UUID | None = None,
        budget: bool = False,
        external_delivery: bool = True,
        auto_stopped_at: datetime | None = None,
        partial_reason: str | None = None,
    ) -> None:
        """Keep continuing failures quiet while their single case remains actionable.

        `detail` names one of the platform's own sentences, never a provider exception or
        prompt; an automatic stop counts the `failures` that caused it. A routine with
        no name is called "Your routine".
        """
        if owner_user_id is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[owner_user_id]
        )
        if not recipients:
            return
        said = _ROUTINE_DETAIL[detail].format(
            failures=failures,
            reason=_PARTIAL_REASON_WORDS.get(partial_reason or "", "see Activity for why"),
        )
        summary = f"{name or 'Your routine'} needs attention: {said}"
        cause = routine_failure_cause(routine_kind, routine_id, reason)
        occurrence = await OutcomeService(self.db).routine_failure_occurrence(
            organization_id=organization_id,
            user_id=owner_user_id,
            cause=cause,
            observed_at=observed_at,
            summary=summary,
            run_id=run.id if run is not None else None,
            escalation_at=auto_stopped_at,
        )
        if occurrence is None:
            return
        path = self._link("/routines", organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.BUDGET_EXCEEDED
            if budget
            else NotificationEventType.RUN_FAILED,
            occurrence_id=occurrence,
            summary=summary,
            context_url=path,
            render_context={
                "wording": "routine_blocked",
                "routine_detail": detail,
                **({"routine_name": name} if name else {}),
                **({"failures": failures} if failures else {}),
                **({"partial_reason": partial_reason} if partial_reason else {}),
                "cause": cause,
                "routine_origin_id": str(routine_id),
                "routine_kind": routine_kind,
                "routine_failure_reason": reason,
                "routine_observed_at": observed_at.isoformat(),
                **(
                    {"routine_auto_stopped_at": auto_stopped_at.isoformat()}
                    if auto_stopped_at is not None
                    else {}
                ),
                **(
                    {"routine_failure_owner_id": str(owner_user_id), "routine_budget_result": True}
                    if budget
                    else {}
                ),
                **({"run_id": str(run.id)} if run is not None else {}),
                **(
                    {"conversation_id": str(conversation_id)} if conversation_id is not None else {}
                ),
            },
            organization_id=organization_id,
            channels=None if external_delivery else {NotificationChannel.IN_APP},
            use_savepoint=True,
        )

    async def routine_access_expanded(self, trigger: AgentTrigger, *, sources: list[str]) -> None:
        """A routine that trusts its agent now reaches more than its creator last saw.

        Told to the creator alone, once per expansion: the ceiling moves with it.
        `sources` are the names the routine's own review shows, never content.
        """
        if trigger.created_by_user_id is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db,
            organization_id=trigger.organization_id,
            user_ids=[trigger.created_by_user_id],
        )
        if not recipients:
            return
        named = ", ".join(sources[:5]) + (
            f" and {len(sources) - 5} more" if len(sources) > 5 else ""
        )
        path = self._link("/routines", trigger.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.SHARED_CHANGE_APPLIED,
            occurrence_id=f"routine-access:{trigger.id}:{uuid4()}",
            summary=(
                f"{trigger.name or 'Your routine'} trusts its agent and now also reaches: {named}"
            ),
            context_url=path,
            render_context={
                "wording": "routine_access_expanded",
                "sources": named,
                **({"routine_name": trigger.name} if trigger.name else {}),
                "routine_origin_id": str(trigger.id),
                "routine_kind": "trigger",
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(path),
            },
            organization_id=trigger.organization_id,
            use_savepoint=True,
        )

    async def watch_blocked(
        self,
        watch: Watch,
        status: WatchAttemptStatus,
        *,
        run: AgentRun | None = None,
        observed_at: datetime | None = None,
        external_delivery: bool = True,
    ) -> None:
        details: dict[WatchAttemptStatus, RoutineDetail] = {
            WatchAttemptStatus.NEEDS_AGENT: "needs_agent",
            WatchAttemptStatus.ACCESS_REVOKED: "access_revoked",
            WatchAttemptStatus.SOURCE_UNAVAILABLE: "source_unavailable",
            WatchAttemptStatus.NOT_COMPLETED: "not_completed",
            WatchAttemptStatus.BUDGET_PAUSED: "budget_paused",
            WatchAttemptStatus.DELIVERY_UNAVAILABLE: "delivery_unavailable",
        }
        if watch.ends_at is not None and watch.ends_at <= datetime.now(UTC):
            await OutcomeService(self.db).resolve_routine_attention(
                organization_id=watch.organization_id,
                user_id=watch.user_id,
                routine_id=watch.id,
                routine_kind="watch",
            )
            return
        detail = details.get(status)
        stopped = watch.auto_stopped_at
        if stopped is not None and status is WatchAttemptStatus.DELIVERY_UNAVAILABLE:
            return
        if (not watch.is_active and stopped is None) or detail is None:
            return
        if stopped is not None:
            detail = "watch_auto_stopped"
        clock = (
            stopped
            or observed_at
            or (run.routine_activation_at or run.started_at if run is not None else None)
            or watch.last_attempt_at
        )
        if clock is None:
            return
        await self.routine_blocked(
            organization_id=watch.organization_id,
            owner_user_id=watch.user_id,
            routine_id=watch.id,
            routine_kind="watch",
            reason="delivery" if status is WatchAttemptStatus.DELIVERY_UNAVAILABLE else "check",
            name=watch.title,
            detail=detail,
            failures=watch.consecutive_failures if stopped is not None else 0,
            observed_at=clock,
            budget=status is WatchAttemptStatus.BUDGET_PAUSED,
            external_delivery=external_delivery,
            run=run,
            conversation_id=watch.source_conversation_id,
            auto_stopped_at=stopped,
        )

    async def routine_result(
        self, run: AgentRun, *, budget_recipients: set[UUID] | None = None
    ) -> None:
        """A shared runner terminal callback covers initial and resumed routine runs."""
        if (
            run.parent_run_id is not None
            or run.routine_origin_id is None
            or run.routine_kind not in ("trigger", "watch")
        ):
            return
        terminal = {
            RunStatus.COMPLETED.value,
            RunStatus.FAILED.value,
            RunStatus.LOOP_STOPPED.value,
            RunStatus.BUDGET_EXCEEDED.value,
            RunStatus.GUARDRAIL_BLOCKED.value,
        }
        if run.status not in terminal:
            return
        opened = False
        try:
            async with self.db.begin_nested():
                opened = True
                await self._routine_result(
                    run,
                    origin_id=run.routine_origin_id,
                    budget_recipients=budget_recipients or set(),
                )
        except SQLAlchemyError as error:
            if not opened or not self.db.is_active:
                raise
            logger.warning(
                "routine_health_write_failed",
                extra={"run_id": str(run.id), "error_type": type(error).__name__},
            )

    async def _routine_result(
        self, run: AgentRun, *, origin_id: UUID, budget_recipients: set[UUID]
    ) -> None:
        whole = run.status == RunStatus.COMPLETED.value and run.partial_reason is None
        if run.routine_kind == "watch":
            if run.status == RunStatus.COMPLETED.value:
                # The watch validates its source receipt and reading first, delivers the
                # summary and records a partial answer as needing attention itself.
                return
            watch = await watch_repo.get_by_id(self.db, origin_id, fresh=True, for_update=True)
            if (
                watch is None
                or watch.organization_id != run.organization_id
                or run.user_id != watch.user_id
            ):
                return
            activation = run.routine_activation_at or run.started_at
            if (
                watch.auto_stopped_at is None
                and watch.last_attempt_at is not None
                and (activation is None or watch.last_attempt_at > activation)
            ):
                return
            await self.watch_blocked(
                watch,
                WatchAttemptStatus.BUDGET_PAUSED
                if run.status == RunStatus.BUDGET_EXCEEDED.value
                else WatchAttemptStatus.NOT_COMPLETED,
                run=run,
                external_delivery=watch.user_id not in budget_recipients,
            )
            return
        trigger = await agent_trigger_repo.get_by_id(
            self.db, origin_id, fresh=True, for_update=True
        )
        if (
            trigger is None
            or trigger.organization_id != run.organization_id
            or (run.user_id is not None and run.user_id != trigger.created_by_user_id)
        ):
            return
        if trigger.ends_at is not None and trigger.ends_at <= datetime.now(UTC):
            await OutcomeService(self.db).resolve_routine_attention(
                organization_id=trigger.organization_id,
                user_id=trigger.created_by_user_id,
                routine_id=trigger.id,
                routine_kind="trigger",
            )
            return
        if not trigger.is_active and trigger.auto_stopped_at is None:
            return
        latest = await agent_run_repo.latest_terminal_for_trigger(
            self.db, organization_id=run.organization_id, trigger_id=trigger.id
        )
        if latest != run.id and trigger.auto_stopped_at is None:
            return
        clock = trigger.auto_stopped_at or run.ended_at or run.started_at
        if clock is None:
            return
        if whole:
            if trigger.auto_stopped_at is not None:
                return
            await OutcomeService(self.db).resolve_routine_failure(
                organization_id=run.organization_id,
                user_id=trigger.created_by_user_id,
                routine_id=trigger.id,
                routine_kind="trigger",
                reason="run",
                recovered_at=run.ended_at or run.started_at,
            )
            return
        detail: RoutineDetail = "run_failed"
        if run.status == RunStatus.COMPLETED.value:
            detail = "run_partial"  # Not `whole`, so the answer is partial.
        elif run.status == RunStatus.BUDGET_EXCEEDED.value:
            detail = "run_budget"
        elif run.status == RunStatus.GUARDRAIL_BLOCKED.value:
            detail = "run_guardrail"
        if trigger.auto_stopped_at is not None:
            detail = "trigger_auto_stopped"
        await self.routine_blocked(
            organization_id=run.organization_id,
            owner_user_id=trigger.created_by_user_id,
            routine_id=trigger.id,
            routine_kind="trigger",
            reason="run",
            name=trigger.name,
            detail=detail,
            failures=trigger.consecutive_failures if trigger.auto_stopped_at is not None else 0,
            observed_at=clock,
            budget=run.status == RunStatus.BUDGET_EXCEEDED.value,
            external_delivery=trigger.created_by_user_id not in budget_recipients,
            run=run,
            conversation_id=run.conversation_id,
            auto_stopped_at=trigger.auto_stopped_at,
            partial_reason=run.partial_reason if detail == "run_partial" else None,
        )

    async def capability_requested(
        self,
        *,
        agent: Agent,
        capability_name: str,
        capability_id: str,
        reason: str,
        requester_id: UUID,
        requester_name: str,
    ) -> None:
        """Somebody asked for a capability one of the owner's agents lacks (#2301).

        To the agent's owner, who decides; one occurrence per agent, capability
        and asker, so asking twice tells the owner once. The link opens the
        agent's Toolbox, where switching it on is one click.
        """
        if agent.owner_user_id is None or agent.owner_user_id == requester_id:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=agent.organization_id, user_ids=[agent.owner_user_id]
        )
        if not recipients:
            return
        path = self._link(f"/agents/{agent.id}?highlight=agent-capabilities", agent.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.CAPABILITY_REQUESTED,
            occurrence_id=f"{agent.id}:{capability_id}:{requester_id}",
            summary=f"{requester_name} asked for {capability_name} in {agent.name}: {reason}",
            context_url=path,
            render_context={
                "wording": "capability_requested",
                "agent_name": agent.name,
                **agent_face(agent),
                "capability_name": capability_name,
                "reason": reason,
                "requester_name": requester_name,
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(path),
            },
            organization_id=agent.organization_id,
            actor_user_id=requester_id,
            use_savepoint=True,
        )

    async def suggestions_ready(
        self, *, organization_id: UUID, user_id: UUID, count: int, now: datetime
    ) -> None:
        """The night's look at somebody's week found things worth proposing (#2301).

        One row however many there are, and one a day at most: the occurrence is
        the person and the date, so a second sweep the same morning adds nothing.
        The link opens the starter agent's empty chat, where the cards wait.
        """
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[user_id]
        )
        if not recipients:
            return
        path = self._link("/chat?agent=agenticos", organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.SUGGESTION,
            occurrence_id=f"{user_id}:{now.date().isoformat()}",
            summary=(
                "AgenticOS has a new suggestion for you."
                if count == 1
                else f"AgenticOS has {count} new suggestions for you."
            ),
            context_url=path,
            render_context={
                "wording": "suggestions_ready",
                "count": count,
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(path),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def finding(
        self,
        *,
        organization_id: UUID,
        user_id: UUID,
        finding_id: UUID,
        title: str,
        conversation_id: UUID | None = None,
        run_id: UUID | None = None,
        watch_id: UUID | None = None,
        external_delivery: bool = True,
        routine_id: UUID | None = None,
        routine_kind: Literal["trigger", "watch"] = "watch",
        revision: str | None = None,
    ) -> None:
        """A watch found something its person asked to hear about at once (#2301).

        One row per finding - the finding's own id is the occurrence - so a
        second look that finds it again, already recorded, sends nothing. The
        rest of what a watch finds waits for the morning briefing.
        """
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[user_id]
        )
        if not recipients:
            return
        path = self._link("/inbox", organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.FINDING,
            channels={NotificationChannel.IN_APP} if not external_delivery else None,
            occurrence_id=str(finding_id)
            if revision is None
            else f"{finding_id}:{hashlib.sha256(revision.encode()).hexdigest()[:32]}",
            summary=title,
            context_url=path,
            render_context={
                "finding_id": str(finding_id),
                **(
                    {"routine_origin_id": str(routine_id), "routine_kind": routine_kind}
                    if routine_id is not None
                    else {}
                ),
                **(
                    {"routine_origin_id": str(watch_id), "routine_kind": "watch"}
                    if watch_id is not None
                    else {}
                ),
                **(
                    {"conversation_id": str(conversation_id)} if conversation_id is not None else {}
                ),
                **({"run_id": str(run_id)} if run_id is not None else {}),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def briefing(
        self,
        *,
        organization_id: UUID,
        user_id: UUID,
        count: int,
        now: datetime,
        finished: int = 0,
        waiting: int = 0,
        problems: int = 0,
        learned: int = 0,
    ) -> None:
        """A person's morning briefing (#2301, #3959).

        `count` is what their watches found; the rest is the day's part, when
        Daily briefing & suggestions is on: how many of their unattended runs
        finished overnight, what waits for them, how many failed or hit a budget,
        and how many things their agents newly remembered. Without the day's part it reads as before.

        The same event as an urgent finding - one switch for everything watches
        say - and one row a day: the occurrence is the person and the date.
        """
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[user_id]
        )
        if not recipients:
            return
        if finished or waiting or problems or learned:
            parts = (
                ("found by watches", count),
                ("finished overnight", finished),
                ("waiting for you", waiting),
                ("failed or stopped overnight", problems),
                ("new in your memory", learned),
            )
            summary = "Morning briefing - " + ", ".join(
                f"{label}: {value}" for label, value in parts if value
            )
            render_context: dict[str, object] = {
                "wording": "morning",
                "findings": count,
                "finished": finished,
                "waiting": waiting,
                "problems": problems,
                "learned": learned,
            }
        else:
            summary = (
                "Your watches found 1 new thing."
                if count == 1
                else f"Your watches found {count} new things."
            )
            render_context = {"wording": "briefing", "count": count}
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.FINDING,
            occurrence_id=f"briefing:{user_id}:{now.date().isoformat()}",
            summary=summary,
            context_url=self._link("/inbox", organization_id),
            render_context=render_context,
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def briefing_needs_model(
        self, *, organization_id: UUID, user_id: UUID, now: datetime
    ) -> None:
        """Daily briefing & suggestions is on with no model chosen (#3959).

        Said with the morning briefing to a person who may choose the model, once
        a day, and linked to where it is chosen: a new organization starts with
        the setting on, and suggestions wait for a model until somebody picks one.
        """
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[user_id]
        )
        if not recipients:
            return
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.FINDING,
            occurrence_id=f"briefing-model:{user_id}:{now.date().isoformat()}",
            summary="Suggestions are on but no model is chosen yet. Choose one in AI & services.",
            context_url=self._link(
                f"/orgs/{organization_id}/members?tab=assistant", organization_id
            ),
            render_context={"wording": "briefing_needs_model"},
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def run_failed(self, run: AgentRun, *, agent: Agent, error: str | None) -> None:
        """The mirror of `run_completed`, for the run that did not finish
        cleanly - same audience, same surface exclusion, same publisher-
        fallback exclusion, a different fact."""
        if run.routine_origin_id is not None and run.routine_kind in ("trigger", "watch"):
            return  # The routine callback owns its creator's incident, including resumes.
        if run.user_id is None or run.initiated_by_publisher_fallback:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=run.organization_id, user_ids=[run.user_id]
        )
        if not recipients:
            return
        run_path = self._link(f"/agents/{agent.id}", run.organization_id)
        # Directly verified (a standalone script exercising both branches
        # through this exact call path prints the two distinct summaries
        # below) - not a gap in the test, a gap in the tool: the same class of
        # trace loss `NotificationCenterService.write`'s and
        # `NotificationDeliveryService.send_and_settle`'s `except` blocks hit,
        # this time on a plain conditional expression sitting immediately
        # before the `await` that crosses into `_center.write`'s own greenlet
        # boundary, rather than inside a handler wrapping one.
        summary = (
            f"{agent.name}'s run failed: {error}" if error else f"{agent.name}'s run failed."
        )  # pragma: no cover
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.RUN_FAILED,
            occurrence_id=str(run.id),
            summary=summary,
            context_url=run_path,
            render_context={
                "wording": "run_failed",
                **({"error": error} if error else {}),
                "agent_name": agent.name,
                **agent_face(agent),
                **_outcome_links(run),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(run_path),
            },
            organization_id=run.organization_id,
            use_savepoint=True,
        )

    async def answered_while_away(
        self,
        run: AgentRun,
        *,
        agent: Agent,
        conversation_id: UUID,
        error: str | None,
        use_savepoint: bool = True,
    ) -> None:
        """A chat turn finished after the person who asked it left (#2108).

        The one `WEB` run that does tell somebody: `_notify` leaves chat out
        because a person watching the stream sees the ending on screen, and this
        person closed the tab, switched off the app or lost the connection
        before it came. It reuses `run_completed` and `run_failed`, so the
        preferences a person already set for those are the ones honoured, and it
        links to the conversation rather than the agent - the answer is what
        they are coming back for.
        """
        if run.user_id is None:  # pragma: no cover - a chat turn always has its person
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=run.organization_id, user_ids=[run.user_id]
        )
        if not recipients:
            return
        chat_path = self._link(f"/chat?id={conversation_id}", run.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=(
                NotificationEventType.RUN_FAILED if error else NotificationEventType.RUN_COMPLETED
            ),
            occurrence_id=str(run.id),
            summary=(
                f"{agent.name} could not finish its answer: {error}"
                if error
                else f"{agent.name} answered while you were away."
            ),
            context_url=chat_path,
            render_context={
                **(
                    {"wording": "answer_failed", "error": error}
                    if error
                    else {"wording": "answered_while_away"}
                ),
                "agent_name": agent.name,
                **agent_face(agent),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(chat_path),
            },
            organization_id=run.organization_id,
            use_savepoint=use_savepoint,
        )

    async def workflow_finished(self, run: WorkflowRun, *, workflow_name: str) -> None:
        """A workflow run its person asked to hear about ended (#3959 review).

        An agent that started it stopped waiting before it ended, so nobody would
        otherwise know. It reuses `run_completed` and `run_failed`, whose
        preferences the person already set, names how the run ended, never its
        output or error, and links to the run.
        """
        if run.execution_principal_user_id is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db,
            organization_id=run.organization_id,
            user_ids=[run.execution_principal_user_id],
        )
        if not recipients:
            return
        succeeded = run.status == WorkflowRunStatus.SUCCEEDED.value
        path = self._link(f"/workflows/{run.workflow_id}/runs/{run.id}", run.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=(
                NotificationEventType.RUN_COMPLETED
                if succeeded
                else NotificationEventType.RUN_FAILED
            ),
            occurrence_id=str(run.id),
            summary=(
                f"{workflow_name} finished."
                if succeeded
                else f"{workflow_name} did not finish: {run.status.replace('_', ' ')}."
            ),
            context_url=path,
            render_context={
                **(
                    {"wording": "workflow_finished"}
                    if succeeded
                    else {"wording": "workflow_failed", "status": run.status}
                ),
                "workflow_name": workflow_name,
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(path),
            },
            organization_id=run.organization_id,
            use_savepoint=True,
        )

    async def ingestion_failed(self, doc: RAGDocument, *, attempt: int, error_message: str) -> None:
        """One document did not parse or index cleanly.

        The only per-document notification there is, and there used to be two.
        A document that indexed *successfully* wrote one as well - "\'x.pdf\'
        finished ingesting." - which is a notification about nothing having
        gone wrong, one per file, in a feature whose ordinary use is dropping
        thirty files into a collection at once. It buried the rows that
        actually needed reading and was the loudest producer the inbox had.
        Success is now reported where it is asked for: the document's own
        status in the collection, and `sync_completed` below for the
        whole-attempt figure of a connector run.

        The audience is whoever uploaded it, falling back to the
        organization's administrators when null: a synced document, or one a
        CLI ingest tracked, has no personal uploader to tell individually. A
        document tracked outside any organization at all has no administrators
        to fall back to either, and tells nobody rather than resolving to an
        empty scope.

        `attempt` is passed in rather than read off `doc` here, the same
        "carried from dispatch, not read back" rule Decision 1 states for why
        the occurrence id is `(doc_id, attempt)` and not `(doc_id,
        doc.ingestion_attempt)`.
        """
        if doc.organization_id is None:
            return
        recipients = await self._ingestion_audience(doc.initiated_by_user_id, doc.organization_id)
        if not recipients:
            return
        doc_path = self._collection_link(doc.knowledge_base_id, doc.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.INGESTION_FAILED,
            occurrence_id=f"{doc.id}:{attempt}",
            summary=f"'{doc.filename}' failed to ingest: {error_message}",
            context_url=doc_path,
            render_context={
                "wording": "ingestion_failed",
                "error_message": error_message,
                "filename": doc.filename,
                "collection_name": doc.collection_name,
                "collection_id": str(doc.knowledge_base_id) if doc.knowledge_base_id else "",
                "app_name": settings.PROJECT_NAME,
                "doc_url": absolute_context_url(doc_path),
            },
            organization_id=doc.organization_id,
            use_savepoint=True,
        )

    async def sync_completed(
        self,
        *,
        organization_id: UUID,
        initiator_user_id: UUID | None,
        occurrence_id: str,
        collection_name: str,
        collection_id: UUID | None,
        ingested: int,
        updated: int,
        skipped: int,
        removed: int,
        failed: int,
    ) -> None:
        """A connector sync's whole-attempt outcome.

        The aggregate no per-document event can give, and since the
        per-document success notice was dropped it is the only place an
        ordinary, entirely successful ingestion is reported at all. That is
        deliberate rather than an oversight: a sync is something a person
        started and is waiting on, so one line saying how it went is an answer
        to a question they asked - where a line per file was an interruption
        nobody asked for. It fires on every ordinary completion regardless of
        `failed`, including a sync that found nothing new.
        """
        recipients = await self._ingestion_audience(initiator_user_id, organization_id)
        if not recipients:
            return
        collection_path = self._collection_link(collection_id, organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.INGESTION_COMPLETED,
            occurrence_id=occurrence_id,
            summary=(
                f"Sync of '{collection_name}' finished: {ingested} ingested, "
                f"{updated} updated, {skipped} skipped, {removed} removed, {failed} failed."
            ),
            context_url=collection_path,
            render_context={
                "wording": "sync_completed",
                "ingested": ingested,
                "updated": updated,
                "skipped": skipped,
                "removed": removed,
                "failed": failed,
                "collection_name": collection_name,
                "collection_id": str(collection_id) if collection_id else "",
                "app_name": settings.PROJECT_NAME,
                "sync_url": absolute_context_url(collection_path),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def sync_failed(
        self,
        *,
        organization_id: UUID,
        initiator_user_id: UUID | None,
        occurrence_id: str,
        collection_name: str,
        collection_id: UUID | None,
        error: str,
    ) -> None:
        """The whole-attempt mirror of `sync_completed`, for a sync that
        never produced a single per-document event to explain why - a
        refused connector, a source with no collection, an organization
        already over its budget before the first file downloaded."""
        recipients = await self._ingestion_audience(initiator_user_id, organization_id)
        if not recipients:
            return
        collection_path = self._collection_link(collection_id, organization_id)
        # A source with no collection assigned has no name to quote, and the
        # empty `collection_name` it passes is the read gate's own marker for
        # that case rather than a value to render (`_collections_visible`).
        subject = f"'{collection_name}'" if collection_name else "a source with no collection"
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.INGESTION_FAILED,
            occurrence_id=occurrence_id,
            summary=f"Sync of {subject} failed: {error}",
            context_url=collection_path,
            render_context={
                "wording": "sync_failed",
                "error": error,
                "collection_name": collection_name,
                "collection_id": str(collection_id) if collection_id else "",
                "app_name": settings.PROJECT_NAME,
                "sync_url": absolute_context_url(collection_path),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def artifact_version_published(
        self,
        *,
        recipients: list[UUID],
        organization_id: UUID,
        artifact_id: UUID,
        title: str,
        version_number: int,
        actor_user_id: UUID | None,
    ) -> None:
        """A page somebody follows got a new version (#1977).

        `recipients` are followers the caller has already checked can still
        read the page; the inbox checks again at read time
        (`ContentGate.ARTIFACTS_VIEW`), so access lost in between hides the row.
        One occurrence per version, so a retried publish tells nobody twice.
        """
        if not recipients:
            return
        page_path = self._link(f"/apps/{artifact_id}", organization_id)
        await self._center.write(
            recipients=recipients,
            event_type=NotificationEventType.ARTIFACT_VERSION_PUBLISHED,
            occurrence_id=f"{artifact_id}:{version_number}",
            summary=f"'{title}' has a new version (v{version_number}).",
            context_url=page_path,
            render_context={
                "wording": "artifact_version_published",
                "artifact_id": str(artifact_id),
                "artifact_title": title,
                "version": version_number,
            },
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            use_savepoint=True,
        )

    async def resource_shared(
        self,
        *,
        recipients: list[UUID],
        organization_id: UUID,
        resource_kind: str,
        resource_id: UUID,
        name: str,
        path: str,
        group_name: str,
        actor_user_id: UUID | None,
    ) -> None:
        """Something was shared with a group the recipients are in (#2072).

        One occurrence per resource and group, so sharing the same thing twice
        tells nobody twice. The summary names what and with which group; the
        link opens it.
        """
        if not recipients:
            return
        await self._center.write(
            recipients=recipients,
            event_type=NotificationEventType.RESOURCE_SHARED,
            occurrence_id=f"{resource_kind}:{resource_id}:{group_name}",
            summary=f"'{name}' was shared with {group_name}.",
            context_url=self._link(path, organization_id),
            render_context={
                "wording": "resource_shared",
                "resource_kind": resource_kind,
                "resource_id": str(resource_id),
                "resource_name": name,
                "group_name": group_name,
            },
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            use_savepoint=True,
        )

    async def conversation_shared(
        self,
        *,
        recipient: UUID,
        organization_id: UUID,
        conversation_id: UUID,
        title: str | None,
        sharer: str,
        actor_user_id: UUID,
    ) -> None:
        """A conversation was shared with one person.

        One occurrence per conversation and recipient, so sharing it again after
        a revoke does not tell them twice. The link opens the conversation.
        """
        shown = title or "A conversation"
        await self._center.write(
            recipients=[recipient],
            event_type=NotificationEventType.RESOURCE_SHARED,
            occurrence_id=f"conversation:{conversation_id}:{recipient}",
            summary=f"{sharer} shared '{shown}' with you.",
            context_url=self._link(f"/chat?id={conversation_id}", organization_id),
            render_context={
                "wording": "conversation_shared",
                **({"conversation_title": title} if title else {}),
                "resource_kind": "conversation",
                "resource_id": str(conversation_id),
                "resource_name": shown,
                "shared_by": sharer,
            },
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            use_savepoint=True,
        )

    async def mentioned(
        self,
        *,
        recipient: UUID,
        organization_id: UUID,
        conversation_id: UUID,
        message_id: UUID,
        title: str | None,
        author: str,
        excerpt: str,
        actor_user_id: UUID,
    ) -> None:
        """Somebody named the recipient with `@` in a chat they can open (#3746).

        One occurrence per message and recipient, so a message naming somebody
        twice tells them once. The link opens the chat at that message, and the
        row is read only while the recipient can still open the chat.
        """
        shown = title or "a conversation"
        await self._center.write(
            recipients=[recipient],
            event_type=NotificationEventType.MENTIONED,
            occurrence_id=f"message:{message_id}:{recipient}",
            summary=f"{author} mentioned you in '{shown}'.",
            context_url=self._link(
                f"/chat?id={conversation_id}&message={message_id}", organization_id
            ),
            render_context={
                "wording": "mentioned",
                **({"conversation_title": title} if title else {}),
                **({"excerpt": excerpt} if excerpt else {}),
                "resource_kind": "conversation",
                "resource_id": str(conversation_id),
                "mentioned_by": author,
            },
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            use_savepoint=True,
        )

    async def housekeeping_pause_planned(
        self,
        *,
        organization_id: UUID,
        action_id: UUID,
        resource_kind: Literal["routine", "knowledge_base"],
        resource_id: UUID,
        resource_name: str,
        answerable_user_id: UUID | None,
        days: int,
        due_at: datetime,
    ) -> None:
        """Housekeeping will pause an unread routine or an unsearched base's syncs on `due_at`.

        Sent once per planned pause, to whoever answers for the resource while they
        may still act on it, and otherwise to the organization's owners and admins who
        may. Nobody else is told: the warning names the resource and offers to keep it.
        """
        candidates = [answerable_user_id] if answerable_user_id is not None else []
        recipients = await self._may_act(organization_id, resource_kind, resource_id, candidates)
        if not recipients:
            recipients = await self._may_act(
                organization_id,
                resource_kind,
                resource_id,
                await member_repo.list_member_ids_by_role(
                    self.db, organization_id=organization_id, roles=_ESCALATION_ROLES
                ),
            )
        if not recipients:
            return
        due_on = due_at.date().isoformat()
        if resource_kind == "routine":
            summary = (
                f"Housekeeping will pause the routine '{resource_name}' on {due_on}: "
                f"nobody has read its output for {days} days. {_KEEP_STOPS_IT}"
            )
            path = "/routines?show=review"
        else:
            summary = (
                f"Housekeeping will pause the scheduled syncs of '{resource_name}' on {due_on}: "
                f"nobody has searched it for {days} days. {_KEEP_STOPS_IT}"
            )
            path = "/rag?show=review"
        await self._center.write(
            recipients=sorted(recipients),
            event_type=NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED,
            occurrence_id=f"housekeeping_pause:{action_id}",
            summary=summary,
            context_url=self._link(path, organization_id),
            render_context={
                "wording": "housekeeping_pause_planned",
                "resource_kind": resource_kind,
                "resource_id": str(resource_id),
                "resource_name": resource_name,
                "days": days,
                "due_on": due_on,
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def housekeeping_pause_settled(
        self,
        action_id: UUID,
        *,
        organization_id: UUID,
        outcome: Literal["done", "called_off"],
        reason: str | None = None,
    ) -> None:
        """Tell whoever was warned of a planned pause that it was made, or will not be.

        Their warning is marked resolved and read. Nothing is sent where nobody was
        warned. `reason` says why a pause was called off: kept, paused, policy_off,
        used or gone.
        """
        warnings = await notification_repo.by_occurrence(
            self.db,
            event_type=NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED,
            occurrence_id=f"housekeeping_pause:{action_id}",
        )
        if not warnings:
            return
        now = datetime.now(UTC)
        await notification_repo.set_resolved(
            self.db, notifications=warnings, outcome=outcome, at=now
        )
        context = warnings[0].render_context or {}
        kind = "routine" if context.get("resource_kind") == "routine" else "knowledge_base"
        name = str(context.get("resource_name", ""))
        what = f"the routine '{name}'" if kind == "routine" else f"the scheduled syncs of '{name}'"
        if outcome == "done":
            summary = f"Housekeeping paused {what}, as it warned. Resume it if it is still needed."
        else:
            summary = f"Housekeeping will no longer pause {what}."
        await self._center.write(
            recipients=sorted({warning.recipient_user_id for warning in warnings}),
            event_type=NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED,
            # A pause given back by undoing a keep can be called off again.
            occurrence_id=f"housekeeping_pause:{action_id}:done"
            if outcome == "done"
            else f"housekeeping_pause:{action_id}:called_off:{now.isoformat()}",
            summary=summary,
            context_url=self._link("/routines" if kind == "routine" else "/rag", organization_id),
            render_context={
                "wording": f"housekeeping_pause_{outcome}",
                "resource_kind": kind,
                "resource_id": str(context.get("resource_id", "")),
                "resource_name": name,
                "reason": reason or "other",
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def housekeeping_failed(
        self,
        *,
        organization_id: UUID,
        resource_kind: Literal["routine", "knowledge_base", "api_key"],
        resource_id: UUID,
        resource_name: str,
        at: datetime,
        recipients: Sequence[UUID] | None = None,
    ) -> None:
        """Tell the organization's owners and admins housekeeping could not pause or revoke
        something it warned about. It tries again on its next pass; one note a night.

        `recipients` is the set `hold_housekeeping_failure_audience` locked, when the
        caller took it before its audit entries.
        """
        if recipients is None:
            recipients = await member_repo.list_member_ids_by_role(
                self.db, organization_id=organization_id, roles=_ESCALATION_ROLES
            )
        if not recipients:
            return
        if resource_kind == "api_key":
            event_type = NotificationEventType.API_KEY_REVOCATION
            summary = f"Housekeeping could not revoke the API key {resource_name}."
            path = "/settings/api-keys"
            context: dict[str, str] = {
                "wording": "api_key_revoke_failed",
                "key_name": resource_name,
            }
        else:
            event_type = NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED
            what = "routine" if resource_kind == "routine" else "scheduled syncs of"
            summary = f"Housekeeping could not pause the {what} '{resource_name}'."
            path = "/routines" if resource_kind == "routine" else "/rag"
            context = {
                "wording": "housekeeping_pause_failed",
                "resource_kind": resource_kind,
                "resource_name": resource_name,
            }
        await self._center.write(
            recipients=sorted(recipients),
            event_type=event_type,
            occurrence_id=f"housekeeping_failed:{resource_id}:{at.date().isoformat()}",
            summary=f"{summary} It will try again on its next pass.",
            context_url=self._link(path, organization_id),
            render_context=context,
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def hold_housekeeping_failure_audience(self, organization_id: UUID) -> list[UUID]:
        """The owners and admins `housekeeping_failed` writes to, their user rows held, for a
        caller that may write to them after its first audit entry."""
        audience = sorted(
            await member_repo.list_member_ids_by_role(
                self.db, organization_id=organization_id, roles=_ESCALATION_ROLES
            )
        )
        await user_repo.hold_key_share(self.db, audience)
        return audience

    async def housekeeping_pause_restored(self, action_id: UUID) -> None:
        """A pause called off and planned again: its warning stands, the note saying otherwise goes."""
        warnings = await notification_repo.by_occurrence(
            self.db,
            event_type=NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED,
            occurrence_id=f"housekeeping_pause:{action_id}",
        )
        await notification_repo.set_resolved(
            self.db, notifications=warnings, outcome=None, at=datetime.now(UTC)
        )
        notes = await notification_repo.by_occurrence(
            self.db,
            event_type=NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED,
            occurrence_id=f"housekeeping_pause:{action_id}:called_off:",
            prefix=True,
        )
        await notification_repo.dismiss_ids(
            self.db, ids=[note.id for note in notes], dismissed_at=datetime.now(UTC)
        )

    async def housekeeping_member_inactive(
        self,
        *,
        organization_id: UUID,
        finding_id: UUID,
        membership_id: UUID,
        member_name: str,
        days: int,
        owned: int,
    ) -> None:
        """Housekeeping suggests reviewing a member who has not acted here for `days` days.

        Sent once per suggestion, to the members whose role manages members and who may
        review this one; never to the member it is about. Names the person and how much
        they own, never what they did.
        """
        recipients = await self._may_act(
            organization_id,
            "member",
            membership_id,
            await member_repo.list_member_ids_holding(
                self.db, organization_id=organization_id, perm=Perm.MEMBERS_MANAGE
            ),
        )
        if not recipients:
            return
        summary = f"{member_name} has not been active here for {days} days."
        if owned:
            summary += f" Review the {owned} {'item' if owned == 1 else 'items'} they own."
        await self._center.write(
            recipients=sorted(recipients),
            event_type=NotificationEventType.HOUSEKEEPING_MEMBER_INACTIVE,
            occurrence_id=f"housekeeping_member_inactive:{finding_id}",
            summary=summary,
            context_url=self._link(f"/housekeeping?item=member:{membership_id}", organization_id),
            render_context={
                "wording": "housekeeping_member_inactive",
                "resource_kind": "member",
                "resource_id": str(membership_id),
                "member_name": member_name,
                "days": days,
                "owned": owned,
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def _may_act(
        self,
        organization_id: UUID,
        resource_type: str,
        resource_id: UUID,
        user_ids: Iterable[UUID],
    ) -> set[UUID]:
        """Those of `user_ids` who are active members and may act on the resource now."""
        from app.services.housekeeping.visibility import actionable_ids

        allowed: set[UUID] = set()
        for user_id in user_ids:
            ctx = await PrincipalService(self.db).for_member(
                organization_id=organization_id, user_id=user_id
            )
            if ctx is not None and resource_id in await actionable_ids(
                self.db, ctx, resource_type, [resource_id]
            ):
                allowed.add(user_id)
        return allowed

    async def housekeeping_digest(
        self,
        digest: HousekeepingDigest,
        *,
        organization_id: UUID,
        recipient_id: UUID,
        occurrence_id: str,
    ) -> bool:
        """One member's weekly housekeeping digest, in the inbox and by email.

        Worded by what is the reader's own to review, and by the organization's part
        when nothing is, in the reader's console language. Returns whether a row was
        written; this week's occurrence already written for the reader writes nothing.
        """
        # Imported here: the housekeeping package imports this module.
        from app.services.housekeeping.digest_i18n import email_phrases, item_saving_line

        locale = digest.locale
        organization = digest.organization or HousekeepingDigestOrganization(
            count=0, estimated_monthly_usd=None, types=[], keeps_expiring=0
        )
        personal = digest.count > 0 or digest.organization is None
        if personal:
            count, saving = digest.count, digest.estimated_monthly_usd
            reported = digest.estimated_monthly_reported
        else:
            count = organization.count + organization.keeps_expiring
            saving = organization.estimated_monthly_usd
            reported = organization.estimated_monthly_reported
        quote = await CurrencyService(self.db).reporting_quote(organization_id)

        def url(path: str) -> str:
            return absolute_context_url(self._link(path, organization_id))

        def amount(usd: Decimal | None) -> str:
            return CurrencyService.amount(quote, usd) if usd is not None else ""

        def total(reported: Decimal | None) -> str:
            return CurrencyService.reported(quote, reported) if reported is not None else ""

        def things_to(number: int) -> str:
            return f"{number} {'thing' if number == 1 else 'things'}" if number else ""

        summary = (
            f"Housekeeping: {things_to(count)} to review in {digest.organization_name}"
            if personal
            else f"Housekeeping: {things_to(count)} to look at across {digest.organization_name}"
        )
        dashboard = self._link(digest.path, organization_id)
        written = await self._center.write(
            recipients=[recipient_id],
            event_type=NotificationEventType.HOUSEKEEPING_DIGEST,
            occurrence_id=occurrence_id,
            summary=summary,
            context_url=dashboard,
            render_context={
                "reporting_quote": quote.model_dump(mode="json"),
                "lang": locale,
                "wording": "housekeeping_digest" if personal else "housekeeping_digest_org",
                "org_name": digest.organization_name,
                "as_of": digest.as_of.isoformat(),
                "count": count,
                **({"saving": f"{saving:.2f}"} if saving is not None else {}),
                **({"saving_reported": f"{reported:.2f}"} if reported is not None else {}),
                "personal_phrase": things_to(digest.count),
                "amounts": digest.estimated_monthly_usd is not None
                or any(item.estimated_monthly_usd is not None for item in digest.items),
                "items": [
                    {
                        "resource_type": item.resource_type,
                        "resource_id": str(item.resource_id),
                        "name": item.name,
                        "reason": item.reason,
                        "url": url(item.path),
                        "item_saving": amount(item.estimated_monthly_usd),
                        "item_saving_line": item_saving_line(
                            locale, amount(item.estimated_monthly_usd)
                        ),
                    }
                    for item in digest.items
                ],
                "types": [
                    {"label": kind.label, "count": kind.count, "url": url(kind.path)}
                    for kind in digest.types
                ],
                "organization": digest.organization is not None,
                "org_count": organization.count,
                "org_types": [
                    {"label": kind.label, "count": kind.count, "org_url": url(kind.path)}
                    for kind in organization.types
                ],
                "keeps_expiring": organization.keeps_expiring,
                "dashboard_url": absolute_context_url(dashboard),
                "app_name": settings.PROJECT_NAME,
                **email_phrases(
                    locale,
                    org=digest.organization_name,
                    count=digest.count,
                    saving=total(digest.estimated_monthly_reported),
                    org_count=organization.count,
                    org_saving=total(organization.estimated_monthly_reported),
                    keeps_expiring=organization.keeps_expiring,
                    app=settings.PROJECT_NAME,
                    as_of=digest.as_of.date().isoformat(),
                ),
            },
            organization_id=organization_id,
            channels={NotificationChannel.IN_APP, NotificationChannel.EMAIL},
            use_savepoint=True,
        )
        return bool(written)

    async def mentioned_in_app(
        self,
        *,
        recipient: UUID,
        app: Artifact,
        comment: UUID,
        version_id: UUID | None,
        author: UUID,
    ) -> None:
        """Link to the selected thread. The notification carries no comment body or draft content."""
        version = f"&version={version_id}" if version_id else "&draft=1"
        await self._center.write(
            recipients=[recipient],
            event_type=NotificationEventType.MENTIONED,
            occurrence_id=f"app-comment:{comment}:{recipient}",
            summary=f"You were mentioned in a comment on '{app.title}'.",
            context_url=self._link(
                f"/apps/{app.id}?comment={comment}{version}", app.organization_id
            ),
            render_context={
                "resource_kind": "app_comment",
                "artifact_id": str(app.id),
                "version_id": str(version_id) if version_id else None,
                "comment_id": str(comment),
            },
            organization_id=app.organization_id,
            actor_user_id=author,
            use_savepoint=True,
        )

    async def mentioned_in_comment(
        self,
        *,
        recipient: UUID,
        organization_id: UUID,
        table_id: UUID,
        record_id: UUID,
        comment_id: UUID,
        record_title: str,
        author: str,
        excerpt: str,
        actor_user_id: UUID | None,
    ) -> None:
        """Somebody named the recipient with `@` in a comment on a record they can open (#3900).

        One occurrence per comment and recipient, so an edit that names them again
        tells them once. The link opens the record's page at the comment, and the row
        is read only while the recipient can still open the table.
        """
        await self._center.write(
            recipients=[recipient],
            event_type=NotificationEventType.MENTIONED,
            occurrence_id=f"comment:{comment_id}:{recipient}",
            summary=f"{author} mentioned you in a comment on '{record_title}'.",
            context_url=self._link(
                f"/tables/{table_id}/records/{record_id}?comment={comment_id}", organization_id
            ),
            render_context={
                "wording": "comment_mentioned",
                "record_title": record_title,
                **({"excerpt": excerpt} if excerpt else {}),
                "resource_kind": "table_record",
                "resource_id": str(record_id),
                "table_id": str(table_id),
                "mentioned_by": author,
            },
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            use_savepoint=True,
        )

    async def table_cells_review(
        self,
        *,
        recipient: UUID,
        organization_id: UUID,
        table_id: UUID,
        table_name: str,
        column_id: UUID,
        column_label: str,
        count: int,
    ) -> None:
        """An agent filling a column left cells it was unsure of (#3900).

        Told to the member the fill ran as, once per column a day: the occurrence is
        the column and the day, so a column filled several times in a day is one item
        to review, not one per fill or per cell. Read only while they can still open
        the table.
        """
        day = datetime.now(UTC).date().isoformat()
        await self._center.write(
            recipients=[recipient],
            event_type=NotificationEventType.TABLE_CELLS_REVIEW,
            occurrence_id=f"cells-review:{column_id}:{day}",
            summary=f"{count} cells of '{column_label}' in '{table_name}' need your review.",
            context_url=self._link(f"/tables/{table_id}?review={column_id}", organization_id),
            render_context={
                "wording": "table_cells_review",
                "table_name": table_name,
                "column_label": column_label,
                "count": str(count),
                "resource_kind": "table",
                "table_id": str(table_id),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def mcp_server_down(
        self, connection: McpConnection, *, organization_id: UUID, since: datetime
    ) -> None:
        """An organization's MCP server stopped answering (#2100).

        Once per outage: the occurrence is the server and the moment the outage
        began, and only the check or run that opened it calls this. Until it is
        back, every agent bound to it runs without its tools - which a person
        would otherwise first learn from an agent that quietly cannot do
        something any more.
        """
        await self._center.write(
            recipients=list(await self._mcp_audience(connection, organization_id)),
            event_type=NotificationEventType.MCP_SERVER_DOWN,
            occurrence_id=f"{connection.id}:{since.isoformat()}",
            summary=(
                f"The MCP server {connection.name} stopped answering. Agents bound to it "
                "run without its tools until it is back."
            ),
            context_url=self._link("/mcp-servers", organization_id),
            render_context={"wording": "mcp_server_down", "server_name": connection.name},
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def mcp_server_recovered(
        self, connection: McpConnection, *, organization_id: UUID, since: datetime
    ) -> None:
        """The server answers again, closing the outage `mcp_server_down` opened (#2100).

        Keyed on the same outage, so its end is announced once and the next
        outage, with a start of its own, alerts again.
        """
        await self._center.write(
            recipients=list(await self._mcp_audience(connection, organization_id)),
            event_type=NotificationEventType.MCP_SERVER_RECOVERED,
            occurrence_id=f"{connection.id}:{since.isoformat()}",
            summary=f"The MCP server {connection.name} is answering again.",
            context_url=self._link("/mcp-servers", organization_id),
            render_context={"wording": "mcp_server_recovered", "server_name": connection.name},
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def eval_run_finished(self, run: EvalRun, *, at_quote: bool = False) -> None:
        """Announce a terminal eval; only a manual check notifies its requester.

        Suite and improvement checks have their own terminal notification, so
        every child finishing must not produce another inbox entry. Answers,
        grading notes and provider errors never enter this notice. `at_quote` is a
        run that stopped at the price it was started at rather than at a budget,
        and its notice says so.
        """
        from app.services import change_feed

        if run.status in {EvalRunStatus.QUEUED.value, EvalRunStatus.RUNNING.value}:
            return
        spawn_after_commit(
            self.db,
            change_feed.publish(
                ChangeEvent(
                    organization_id=run.organization_id,
                    resource="eval_run",
                    id=run.agent_id,
                    action="updated",
                    surface="run",
                    actor_user_id=run.created_by_user_id,
                    actor_name=None,
                )
            ),
            name=f"eval-run-finished:{run.id}",
        )
        if await eval_suite_repo.awaits_run(self.db, run.id, organization_id=run.organization_id):
            # The suite service imports this module.
            from app.services.eval_suite import wake_sweep

            await wake_sweep(self.db)
        if (run.proposal_check or {}).get("improvement_run_id") is not None:
            # The pipeline imports this module.
            from app.services.improvement_pipeline import ImprovementPipelineService

            await ImprovementPipelineService(self.db).check_finished(run)
        if run.purpose != EvalRunPurpose.MANUAL.value or run.proposal_check is not None:
            return
        await self._evaluation_finished(
            organization_id=run.organization_id,
            user_id=run.created_by_user_id,
            event_type=NotificationEventType.EVAL_RUN_FINISHED,
            occurrence_id=run.id,
            status=run.status,
            reason=_AT_QUOTE if at_quote else None,
            summary=(
                "Your test stopped at the price you accepted."
                if at_quote
                else _EVAL_SUMMARY.get(run.status, "Your test has ended.")
            ),
            path=f"/agents/{run.agent_id}/evals/{run.id}",
        )

    async def case_generation_finished(self, generation: CaseGeneration) -> None:
        """Tell the requester their proposed questions are ready or generation failed."""
        if generation.status == GenerationStatus.RUNNING.value:
            return
        await self._evaluation_finished(
            organization_id=generation.organization_id,
            user_id=generation.requested_by_user_id,
            event_type=NotificationEventType.CASE_GENERATION_FINISHED,
            occurrence_id=generation.id,
            status=generation.status,
            summary=_GENERATION_SUMMARY.get(
                generation.status, "Writing your test questions has ended."
            ),
            path=f"/datasets/{generation.dataset_id}?tab=generated",
        )

    async def _evaluation_finished(
        self,
        *,
        organization_id: UUID,
        user_id: UUID | None,
        event_type: NotificationEventType,
        occurrence_id: UUID,
        status: str,
        summary: str,
        path: str,
        reason: str | None = None,
    ) -> None:
        if user_id is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=[user_id]
        )
        link = self._link(path, organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=event_type,
            occurrence_id=str(occurrence_id),
            summary=summary,
            context_url=link,
            render_context={
                "status": status,
                **({} if reason is None else {"reason": reason}),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(link),
            },
            organization_id=organization_id,
            use_savepoint=True,
        )

    async def improvement_finished(
        self,
        *,
        agent: Agent,
        run_id: UUID,
        user_id: UUID | None,
        status: str,
        reason: str | None,
        end: str,
        next_step_blocked: NextStepBlocked | None = None,
        verdict: str | None = None,
        criteria: Sequence[CriterionDetail] = (),
        criterion_sources: CriterionSources | None = None,
    ) -> None:
        """One end of a session - each end once, however often it is reported.

        A session ends more than once: stopped on its budget, continued, then
        ready. `end` names which end this is, so the next one is not taken for a
        repeat of the last. No question or answer text is put in the notification.
        `criteria` must be filtered for the recipient's current access by the caller.
        `next_step_blocked` says why a stop's next step cannot be taken.
        `verdict` and `criteria` are the kept attempt's once one is offered or
        decided, the latest attempt's before: the criteria it moved are named
        when no whole question decided it.
        """
        if user_id is None:
            return
        moved = moved_criteria(verdict, criteria)
        if moved and criterion_sources is None:
            raise ValueError("Criterion notification evidence requires its source provenance")
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=agent.organization_id, user_ids=[user_id]
        )
        path = self._link(f"/agents/{agent.id}/improve/{run_id}", agent.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.IMPROVEMENT_FINISHED,
            occurrence_id=f"{run_id}:{end}",
            summary=_improvement_summary(
                agent.name, status, reason, blocked=next_step_blocked, criteria=moved
            ),
            context_url=path,
            render_context={
                "agent_name": agent.name,
                **agent_face(agent),
                "status": status,
                "reason": reason,
                "criteria": moved,
                **(
                    {"criterion_sources": criterion_sources.model_dump(mode="json")}
                    if moved and criterion_sources is not None
                    else {}
                ),
                "next_step_blocked": None
                if next_step_blocked is None
                else next_step_blocked.model_dump(),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(path),
            },
            organization_id=agent.organization_id,
            use_savepoint=True,
        )

    async def eval_suite_reevaluated(
        self, suite: EvalSuite, result: EvalSuiteResult, *, agent: Agent
    ) -> None:
        """A changed verdict after human review; no automatic promotion or answer text."""
        summary = EvalSuiteSummary.model_validate(result.summary) if result.summary else None
        if summary is None or summary.review is None:
            return
        recipients = await member_repo.list_member_ids_for(
            self.db,
            organization_id=suite.organization_id,
            user_ids=[suite.owner_user_id] if suite.owner_user_id else [],
        )
        if not recipients:
            return
        review = summary.review
        path = self._link(f"/agents/{agent.id}/evals/{result.eval_run_id}", suite.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.EVAL_SUITE_REEVALUATED,
            occurrence_id=f"{result.id}:{review.at.isoformat()}",
            summary=f"{suite.name} on {agent.name}: {review.previous_verdict} → {result.status} after review. Promotion requires a person.",
            context_url=path,
            render_context={
                "wording": "eval_suite_reevaluated",
                "previous_verdict": review.previous_verdict,
                "agent_name": agent.name,
                **agent_face(agent),
                "suite_name": suite.name,
                "status": result.status,
                "run_url": absolute_context_url(path),
                "app_name": settings.PROJECT_NAME,
            },
            organization_id=suite.organization_id,
            use_savepoint=True,
        )

    async def eval_suite_failed(
        self, suite: EvalSuite, result: EvalSuiteResult, *, agent: Agent
    ) -> None:
        """A suite's run fell below its threshold, could not run, or passed uncompared.

        Its owner hears once per run of such results on a version - the caller
        sends only the first - and the occurrence is that first result, so a
        retried write is a no-op. A failure names the cases that broke, so the
        owner knows what to open before they open anything.
        """
        recipients = await member_repo.list_member_ids_for(
            self.db,
            organization_id=suite.organization_id,
            user_ids=[suite.owner_user_id] if suite.owner_user_id else [],
        )
        if not recipients:
            return
        summary = EvalSuiteSummary.model_validate(result.summary) if result.summary else None
        path = (
            f"/agents/{agent.id}/evals/{result.eval_run_id}"
            if result.eval_run_id is not None
            else f"/agents/{agent.id}?tab=evals"
        )
        failing = [case.input for case in summary.failing_cases] if summary else []
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.EVAL_SUITE_FAILED,
            occurrence_id=f"{suite.id}:{result.id}",
            summary=_suite_summary(suite, result, agent=agent, summary=summary),
            context_url=self._link(path, suite.organization_id),
            render_context={
                **_suite_wording(result, summary),
                "agent_name": agent.name,
                **agent_face(agent),
                "suite_name": suite.name,
                "status": result.status,
                "reason": result.reason,
                "version": result.version_number,
                "failing_cases": failing,
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(self._link(path, suite.organization_id)),
            },
            organization_id=suite.organization_id,
            use_savepoint=True,
        )

    async def promotion_overridden(
        self,
        override: PromotionOverride,
        *,
        agent: Agent,
        version: AgentVersion,
        owners: list[UUID],
    ) -> None:
        """A version was promoted onto an environment past eval suites that had not passed.

        The owners of those suites hear it - they set the bar that was waved
        aside - and the occurrence is the override, so a retried write is a
        no-op.
        """
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=override.organization_id, user_ids=owners
        )
        if not recipients:
            return
        overridden = [guard["suite_name"] for guard in override.gate if guard["state"] != "passed"]
        path = f"/agents/{agent.id}?tab=history"
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.PROMOTION_OVERRIDDEN,
            occurrence_id=str(override.id),
            summary=(
                f"v{version.version} of {agent.name} went to {override.environment_name} "
                f"without passing {', '.join(overridden)}: {_clip(override.reason)}"
            ),
            context_url=self._link(path, override.organization_id),
            render_context={
                "wording": "promotion_overridden",
                "suite_names": ", ".join(overridden),
                "agent_name": agent.name,
                **agent_face(agent),
                "environment_name": override.environment_name,
                "version": version.version,
                "suites": overridden,
                "reason": override.reason,
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(self._link(path, override.organization_id)),
            },
            organization_id=override.organization_id,
            use_savepoint=True,
        )

    async def shared_change_applied(
        self,
        *,
        agent: Agent,
        kind: Literal["context", "skill"],
        resource: ContextFile | Skill,
        occurrence: str,
        actor_user_id: UUID | None,
    ) -> None:
        """A change to a context file or skill an agent reads went live for it.

        The agent's owner hears it - unless they applied it themselves - and is
        pointed at the agent's evals, where the suites it queued run. The file's
        or skill's content is never in it. Its name is only when the owner can see
        the resource anyway - it is the organization's, or theirs - since an
        agent may read a private one somebody else shared with its publisher.
        """
        owners = [agent.owner_user_id] if agent.owner_user_id not in (None, actor_user_id) else []
        recipients = await member_repo.list_member_ids_for(
            self.db, organization_id=agent.organization_id, user_ids=owners
        )
        if not recipients:
            return
        what = "context file" if kind == "context" else "skill"
        named = (
            resource.visibility == Visibility.ORG.value
            or resource.owner_user_id == agent.owner_user_id
        )
        path = f"/agents/{agent.id}?tab=evals"
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.SHARED_CHANGE_APPLIED,
            occurrence_id=f"{occurrence}:{agent.id}",
            summary=(
                f"A change to the {what} {resource.name} went live for {agent.name}"
                if named
                else f"A change to a {what} it reads went live for {agent.name}"
            ),
            context_url=self._link(path, agent.organization_id),
            render_context={
                "wording": "shared_change_applied",
                "agent_name": agent.name,
                **agent_face(agent),
                "kind": kind,
                **({"name": resource.name} if named else {}),
                "app_name": settings.PROJECT_NAME,
                "run_url": absolute_context_url(self._link(path, agent.organization_id)),
            },
            organization_id=agent.organization_id,
            use_savepoint=True,
        )

    async def _mcp_audience(self, connection: McpConnection, organization_id: UUID) -> set[UUID]:
        """Whoever manages the organization's servers, and whoever owns an agent bound to this one.

        Owners are read off the agents' drafts and scoped to the organization's
        members, so an agent whose owner has left notifies the administrators
        alone.
        """
        bound = await agent_repo.binding_mcp_connections(
            self.db, organization_id=organization_id, connection_ids=[connection.id]
        )
        owners = [
            agent.owner_user_id for agent in bound[connection.id] if agent.owner_user_id is not None
        ]
        members = await member_repo.list_member_ids_for(
            self.db, organization_id=organization_id, user_ids=owners
        )
        return await self._administrator_ids(organization_id) | set(members)

    async def hold_security_audience(self, organization_id: UUID | None) -> list[UUID]:
        """Lock the rows `security_event` is about to reference, before the
        audit chain lock is taken, and return them.

        Returned rather than resolved twice, and the write takes what is
        returned: `FOR KEY SHARE` does not conflict with the non-key update
        `create-app-admin` performs, so an admin promoted between the two
        queries would appear only in the second - a recipient whose row nothing
        had locked, which is the cycle this method exists to close, reopened one
        row wide.

        Called immediately *before* the `record_audit` whose entry this will
        notify about, and never after it. `record_audit` holds a
        transaction-scoped lock on the organization's audit chain, and the
        notification write that follows reaches for a key-share lock on every
        recipient's `users` row - while `UserService.admin_update` takes those
        rows exclusively *first* and the chain lock second (and
        `UserService.admin_delete` the deleted account's own row). Two transactions,
        the same two locks, opposite orders: Postgres aborts one, and the side
        that loses can lose its mandatory security notification inside the
        per-recipient savepoint while the audit entry commits regardless
        (#1763).

        The audience depends on the organization alone, so it can be resolved
        before the entry exists. That costs one extra query on an
        administrator's action, which is the price of the order being total
        rather than conventional.
        """
        audience = sorted(await self._security_audience(organization_id))
        await user_repo.hold_key_share(self.db, audience)
        return audience

    async def hold_configuration_audience(self) -> list[UUID]:
        """The same, for `configuration_changed`, whose audience is always the
        deployment's app admins - which is exactly the set `admin_update` locks
        exclusively, so this is the half of #1763 with the shortest cycle."""
        audience = sorted(await member_repo.list_app_admin_ids(self.db))
        await user_repo.hold_key_share(self.db, audience)
        return audience

    async def security_event(
        self, entry: AppAdminAuditLog, *, recipients: Sequence[UUID] | None = None
    ) -> None:
        """A privileged or access-changing action just landed in the audit
        trail - the security half of Decision 1's two mandatory events.

        Wired at exactly the `record_audit` call sites this plan curates as
        genuinely security-sensitive - impersonation starting and ending, an
        organization's own secrets and sandbox connections, and an app
        admin's user management - not every `record_audit` call site the
        codebase has. That call records nearly the whole product's ordinary
        audit trail (an agent published, a skill renamed, a run exported),
        and firing a mandatory, un-optable notification for every one of
        those would turn routine CRUD into a security alert nobody asked for.

        Mandatory means no preference can silence it, which is exactly what
        makes rate limiting worth it: an actor alternating one secret's
        description back and forth produces a distinct `AppAdminAuditLog` row,
        and therefore a distinct notification, on every write, with no
        `occurrence_id` to collapse them. `NotificationCenterService.write`
        already carries this guard - `actor_user_id` is what turns it on for a
        mandatory event type, keyed on `(actor_user_id, event_type)`; the
        audit entry, already written by the time this runs, is never affected
        by the notification being skipped.
        """
        # The set `hold_security_audience` locked, when the caller took it:
        # resolving it a second time here is what lets an admin promoted in
        # between arrive as a recipient whose row nothing holds (#1763).
        recipients = (
            list(recipients)
            if recipients is not None
            else sorted(await self._security_audience(entry.organization_id))
        )
        if not recipients:
            return
        path = _SECURITY_EVENT_PATH.get(entry.target_type or "", "/admin")
        link_path = self._deployment_or_org_link(path, entry.organization_id)
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.SECURITY_EVENT,
            occurrence_id=str(entry.id),
            summary=_security_event_summary(entry),
            context_url=link_path,
            render_context={
                "wording": "security_event",
                "action": entry.action,
                "app_name": settings.PROJECT_NAME,
                "url": absolute_context_url(link_path),
            },
            organization_id=entry.organization_id,
            # The real administrator, not `entry.actor_user_id` bare - an
            # impersonated write records the impersonated account as the
            # actor (`record_audit`'s own `entry.actor_user_id`/
            # `impersonator_user_id` split), so keying the rate limit on it
            # alone gives every impersonated target its own fresh budget and
            # never actually bounds the administrator doing the impersonating.
            actor_user_id=entry.impersonator_user_id or entry.actor_user_id,
            use_savepoint=True,
        )

    async def background_task_paused(
        self, kind: str, *, organization_name: str | None, reason: str, paused_at: datetime
    ) -> None:
        """A kind of background job kept killing its workers and is paused (#2219).

        To the deployment's owners - the app admins - in the app and by email,
        whatever their preferences: work of that kind is piling up from now on
        and nothing restarts it but one of them, from the Background jobs page.
        Once per pause: the occurrence is the kind and the moment it paused.
        Paused for one organization, it says which - the rest still run (#2248).
        """
        recipients = sorted(await member_repo.list_app_admin_ids(self.db))
        if not recipients:
            return
        link_path = "/admin/background-jobs"
        await self._center.write(
            recipients=recipients,
            event_type=NotificationEventType.BACKGROUND_TASK_PAUSED,
            occurrence_id=f"{kind}:{organization_name or ''}:{paused_at.isoformat()}",
            summary=(
                f"Background jobs of the kind {kind} are paused"
                + ("" if organization_name is None else f" for {organization_name}")
                + f": {reason}. Resume them on the Background jobs page once the cause is fixed."
            ),
            context_url=link_path,
            render_context={
                "wording": "background_task_paused",
                "kind": kind,
                "organization_name": organization_name,
                "reason": reason,
                "app_name": settings.PROJECT_NAME,
                "url": absolute_context_url(link_path),
            },
            organization_id=None,
            use_savepoint=True,
        )

    async def configuration_changed(
        self, entry: AppAdminAuditLog, *, recipients: Sequence[UUID] | None = None
    ) -> None:
        """The mirror of `security_event`, wired at `deployment_settings.py`'s
        three `record_audit` calls, every one of them `action=
        "deployment.settings_updated"`. Always deployment-wide - a setting
        has no organization to attribute the change to - so the audience is
        always the deployment's own app admins, never `org_admins`. Rate
        limited by the same real-administrator key `security_event` uses,
        under its own event type's bucket - an actor's settings changes never eat
        into the allowance a security event from the same actor would need.
        """
        # `hold_configuration_audience`'s locked set, for the reason
        # `security_event` above gives.
        recipients = (
            list(recipients)
            if recipients is not None
            else sorted(await member_repo.list_app_admin_ids(self.db))
        )
        if not recipients:
            return
        # The real administrator, for the reason `security_event` above gives
        # in full: an impersonated settings change records the impersonated
        # account as the actor, so the bare actor gives one human a fresh
        # allowance per account they can act as - and it is that human the
        # row names as the one who changed it.
        actor_id = entry.impersonator_user_id or entry.actor_user_id
        actor = None if actor_id is None else await user_repo.get_by_id(self.db, actor_id)
        actor_name = None if actor is None else actor.full_name or actor.email
        details = entry.details or {}
        raw_fields = details.get("fields")
        fields = (
            ", ".join(str(field).replace("_", " ") for field in raw_fields)
            if isinstance(raw_fields, list)
            else None
        ) or None
        changed = (
            "The deployment's settings were updated"
            if actor_name is None
            else f"{actor_name} changed the deployment's settings"
        )
        link_path = "/admin/settings"
        await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.CONFIGURATION_CHANGED,
            occurrence_id=str(entry.id),
            summary=f"{changed}: {fields}." if fields else f"{changed}.",
            context_url=link_path,
            render_context={
                "wording": "configuration_changed",
                "action": entry.action,
                "actor_name": actor_name,
                "fields": fields,
                "app_name": settings.PROJECT_NAME,
                "url": absolute_context_url(link_path),
            },
            organization_id=None,
            actor_user_id=actor_id,
            use_savepoint=True,
        )

    async def usage_report(
        self, organization_id: UUID, *, period: ReportPeriod, window_start: datetime
    ) -> bool:
        """What the organization's agents spent over the window.

        Returns whether anything was written. An organization that ran nothing
        gets no report: one that says "0 runs, $0.00" every week is the report
        people filter into a folder, and then the one that mattered goes there
        too.

        The breakdown answers who ran and how often; the **total comes from
        `app.services.spend`**, which is the same number the organization's budget
        is enforced against. Summing the breakdown instead made this email
        disagree with that budget in both directions at once - it counted every
        delegated run twice, because a delegate's tokens are already inside its
        parent's cost, and it left out what ingestion spent embedding documents.
        A bill nobody can reconcile is worse than no bill.

        `window_start` is the caller's, not `datetime.now(UTC)` taken here: the
        occurrence id below is `(organization_id, period, window_start)`, and a
        flow retried after a partial failure must compute the *same* id on its
        second attempt or the dedup constraint has nothing to catch - every
        organization already notified once would be notified again.
        """
        since = window_start - timedelta(days=_PERIOD_DAYS[period])
        rows = await agent_run_repo.cost_breakdown(
            self.db, organization_id=organization_id, since=since, until=window_start
        )
        if not rows:
            return False

        recipients = await self._administrator_ids(organization_id)
        if not recipients:
            return False

        # After the audience, not before: an organization whose last admin left
        # still has runs, and pricing a report nobody will read is two queries
        # spent on a write that does not happen. `until=window_start`, not
        # left open to "now": the dedup key below is keyed on `window_start`
        # alone, and a report that ran late would otherwise total a window
        # wider than the one its own occurrence id names.
        total = await organization_spend_since(self.db, organization_id, since, until=window_start)
        organization = await organization_repo.get_by_id(self.db, organization_id)
        organization_name = organization.name if organization else "your organization"
        last_day = (window_start - timedelta(microseconds=1)).date()
        report_period = f"{since.date().isoformat()}..{last_day.isoformat()}"
        dashboard_path = self._link(f"/dashboard?view=org&period={report_period}", organization_id)
        quote = await CurrencyService(self.db).reporting_quote(organization_id)
        render_context = {
            "reporting_quote": quote.model_dump(mode="json"),
            "reported_total": CurrencyService.amount(quote, total),
            "wording": "usage_report",
            "period": "week" if period == "weekly" else "month",
            "org_name": organization_name,
            "total": f"{total:.2f}",
            "runs": str(sum(row[3] for row in rows)),
            "agents": str(len({row[0] for row in rows})),
            "dashboard_url": absolute_context_url(dashboard_path),
            "app_name": settings.PROJECT_NAME,
        }
        written = await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.USAGE_REPORT,
            occurrence_id=f"{organization_id}:{period}:{window_start.isoformat()}",
            summary=f"Usage report for {organization_name}",
            context_url=dashboard_path,
            render_context=render_context,
            organization_id=organization_id,
            # The report flow shares one session across every organization in
            # the estate (`report_tasks._run_reports`) - a write failure here
            # must not poison the loop's remaining iterations.
            use_savepoint=True,
        )
        return bool(written)

    async def agent_usage_report(
        self,
        agent: Agent,
        spec: AgentSpec,
        *,
        period: ReportPeriod,
        window_start: datetime,
    ) -> bool:
        """What this one agent spent over the window, to its own audience.

        Opt-in per agent and off by default. The organization-wide report above
        is the one an owner wants; this is for the agent somebody is
        specifically answerable for - a client's agent, the one wired into a
        channel - where "how much did *that* cost this week" is the question, and
        reading it off an estate-wide total is not an answer.

        Silent when the agent did not run, for the same reason the
        organization's report is. `window_start` carries the same
        retry-stability reason as `usage_report`'s.

        This is the one place `include_delegations` is asked for, and the reason it
        is the mirror image of the organization's report above: the runs this agent
        was *delegated into* are the only record of what it cost, so leaving them
        out would report a delegate as having spent nothing. It is not the
        organization's bill and must not be read as one - the same money appears in
        whichever parent delegated it.
        """
        alert = spec.notifications.usage
        if not alert.enabled:
            return False

        since = window_start - timedelta(days=_PERIOD_DAYS[period])
        rows = await agent_run_repo.cost_breakdown(
            self.db,
            organization_id=agent.organization_id,
            since=since,
            until=window_start,
            include_delegations=True,
        )
        mine = [row for row in rows if row[0] == agent.id]
        if not mine:
            return False

        recipients = await self._audience_ids(
            alert,
            organization_id=agent.organization_id,
            owner_user_id=agent.owner_user_id,
            # A report covers a period, not a run. `NotificationSpec` refuses
            # `initiator` here for that reason, so there is never one to pass.
            initiator_user_id=None,
        )
        if not recipients:
            return False

        organization = await organization_repo.get_by_id(self.db, agent.organization_id)
        organization_name = organization.name if organization else "your organization"
        dashboard_path = self._link(f"/agents/{agent.id}", agent.organization_id)
        quote = await CurrencyService(self.db).reporting_quote(agent.organization_id)
        render_context = {
            "reporting_quote": quote.model_dump(mode="json"),
            "reported_total": CurrencyService.amount(quote, sum_usd(row[2] for row in mine)),
            "wording": "agent_usage_report",
            "agent_name": agent.name,
            "period": "week" if period == "weekly" else "month",
            "org_name": organization_name,
            "total": f"{sum_usd(row[2] for row in mine):.2f}",
            "runs": str(sum(row[3] for row in mine)),
            "agents": agent.name,
            "dashboard_url": absolute_context_url(dashboard_path),
            "app_name": settings.PROJECT_NAME,
        }
        written = await self._center.write(
            recipients=list(recipients),
            event_type=NotificationEventType.AGENT_USAGE_REPORT,
            occurrence_id=f"{agent.id}:{period}:{window_start.isoformat()}",
            summary=f"Usage report for {agent.name}",
            context_url=dashboard_path,
            render_context=render_context,
            organization_id=agent.organization_id,
            use_savepoint=True,
        )
        return bool(written)

    async def artifact_owner_changed(
        self,
        artifact: Artifact,
        *,
        previous_owner_id: UUID | None,
        new_owner_id: UUID,
        by_user_id: UUID,
        by_name: str,
        new_owner_name: str,
    ) -> None:
        """A page changed hands: the old owner is told they gave it up, the new one that it
        is theirs and its data waits for their confirmation.

        Each says which page and who switched it, never what the page shows. A page
        with no owner left has no one to tell of giving it up, and whoever made the
        switch (`by_user_id`) is never told of their own act.
        """
        path = self._link(f"/apps/{artifact.id}", artifact.organization_id)
        title = artifact.title or artifact.name
        # A page can change hands again, and the same pair twice: the instant makes each
        # switch its own fact for the dedup key.
        occurrence = f"{artifact.id}:{datetime.now(UTC).isoformat()}"
        render_context = {
            "artifact_id": str(artifact.id),
            "app_name": settings.PROJECT_NAME,
            "page_url": absolute_context_url(path),
            # Lets the old owner read this row after the switch took their access.
            "previous_owner_id": str(previous_owner_id) if previous_owner_id else None,
            "by_name": by_name,
            "title": title,
        }
        told: list[tuple[UUID, str, dict[str, str]]] = [
            (
                new_owner_id,
                f"{by_name} made you the owner of {title}. Its data stays hidden from "
                "others until you confirm it.",
                {"wording": "artifact_owner_given"},
            )
        ]
        if previous_owner_id is not None:
            told.append(
                (
                    previous_owner_id,
                    f"{by_name} made {new_owner_name} the owner of {title}.",
                    {"wording": "artifact_owner_taken", "new_owner_name": new_owner_name},
                )
            )
        for user_id, summary, wording in told:
            if user_id == by_user_id:
                continue
            await self._center.write(
                recipients=[user_id],
                event_type=NotificationEventType.ARTIFACT_OWNER_CHANGED,
                occurrence_id=occurrence,
                summary=summary,
                context_url=path,
                render_context={**render_context, **wording},
                organization_id=artifact.organization_id,
            )

    async def resource_owner_changed(
        self,
        *,
        organization_id: UUID,
        resource_kind: OwnedKind,
        resource_id: UUID,
        resource_name: str,
        path: str,
        previous_owner_id: UUID | None,
        new_owner_id: UUID,
        by_user_id: UUID,
        paused: bool = False,
    ) -> None:
        """Something changed hands: the new owner is told it is theirs, the previous one
        that it went to somebody else. Whoever moved it is never told of their own act,
        and a previous owner who is no longer a member is not told at all.

        Each says which thing and who moved it, never what it holds. A routine the
        transfer stopped says so to its new owner, who resumes it.
        """
        recipients = set(
            await member_repo.list_member_ids_for(
                self.db,
                organization_id=organization_id,
                user_ids=[uid for uid in (new_owner_id, previous_owner_id) if uid is not None],
            )
        )
        recipients.discard(by_user_id)
        if not recipients:
            return
        names = await member_repo.get_names_for_users(
            self.db, organization_id=organization_id, user_ids=[by_user_id, new_owner_id]
        )
        by_name = names.get(by_user_id) or "Somebody"
        new_owner_name = names.get(new_owner_id) or "another member"
        noun = _OWNED_NOUNS[resource_kind]
        occurrence = f"{resource_kind}:{resource_id}:{datetime.now(UTC).isoformat()}"
        context_url = self._link(path, organization_id)
        common = {
            "by_name": by_name,
            "resource_kind": resource_kind,
            "resource_name": resource_name,
            "resource_id": str(resource_id),
        }
        told: list[tuple[UUID, str, dict[str, str]]] = []
        if new_owner_id in recipients:
            stopped = " It is paused until you resume it." if paused else ""
            told.append(
                (
                    new_owner_id,
                    f"{by_name} made you the owner of the {noun} {resource_name}.{stopped}",
                    {"wording": "resource_owner_given", **({"paused": "true"} if paused else {})},
                )
            )
        if previous_owner_id is not None and previous_owner_id in recipients:
            told.append(
                (
                    previous_owner_id,
                    f"{by_name} made {new_owner_name} the owner of the {noun} {resource_name}.",
                    {"wording": "resource_owner_taken", "new_owner_name": new_owner_name},
                )
            )
        for user_id, summary, wording in told:
            await self._center.write(
                recipients=[user_id],
                event_type=NotificationEventType.RESOURCE_OWNER_CHANGED,
                occurrence_id=occurrence,
                summary=summary,
                context_url=context_url,
                render_context={**common, **wording},
                organization_id=organization_id,
            )

    async def artifact_share_requested(
        self,
        artifact: Artifact,
        *,
        request_id: UUID,
        kind: str,
        requester_name: str,
        recipients: Sequence[UUID],
    ) -> None:
        """Somebody asked for a page to be shared, or for a version of it to be confirmed.

        Told to those who decide it (see :func:`app.services.artifact_requests.deciders`).
        Names the page, the requester and what they asked, never what the page reads.
        """
        # `requests=open` opens the page's Requests section, in the console and from an email.
        path = self._link(f"/apps/{artifact.id}?requests=open", artifact.organization_id)
        title = artifact.title or artifact.name
        summary = {
            "audience": f"{requester_name} asked to share {title} with more people.",
            "access": f"{requester_name} asked for access to {title}.",
            "version": (
                f"{requester_name} changed the data {title} shows. Others see the earlier "
                "version until you approve it."
            ),
        }[kind]
        render_context = {
            "artifact_id": str(artifact.id),
            "request_id": str(request_id),
            "kind": kind,
            "app_name": settings.PROJECT_NAME,
            "page_url": absolute_context_url(path),
        }
        for user_id in recipients:
            await self._center.write(
                recipients=[user_id],
                event_type=NotificationEventType.ARTIFACT_SHARE_REQUESTED,
                occurrence_id=str(request_id),
                summary=summary,
                context_url=path,
                render_context=render_context,
                organization_id=artifact.organization_id,
            )

    @staticmethod
    def _binding_ask(kind: str, *, agent_name: str, bot_name: str) -> str:
        """What a binding request asks, in the words a notification names it by."""
        return {
            "bind": f"bind {agent_name} to {bot_name}",
            "environment": f"change the environment {agent_name} answers with on {bot_name}",
            "resume": f"resume {agent_name} on {bot_name}",
        }[kind]

    async def channel_binding_requested(
        self,
        *,
        organization_id: UUID,
        request_id: UUID,
        kind: str,
        agent_name: str,
        bot_name: str,
        requester_name: str,
        recipients: Sequence[UUID],
    ) -> None:
        """Somebody asked to put an agent behind a bot that answers people with no account.

        Told to those who may decide it (see
        :func:`app.services.channel_binding_requests.deciders`). Names the agent, the bot
        and the requester, never a customer and never the note, which the deciders read in
        the console.
        """
        path = self._link("/channels?requests=open", organization_id)
        ask = self._binding_ask(kind, agent_name=agent_name, bot_name=bot_name)
        render_context = {
            "request_id": str(request_id),
            "kind": kind,
            "app_name": settings.PROJECT_NAME,
            "page_url": absolute_context_url(path),
        }
        for user_id in recipients:
            await self._center.write(
                recipients=[user_id],
                event_type=NotificationEventType.CHANNEL_BINDING_REQUESTED,
                occurrence_id=str(request_id),
                summary=f"{requester_name} asked to {ask}. The bot answers people with no account.",
                context_url=path,
                render_context=render_context,
                organization_id=organization_id,
            )

    async def channel_binding_decided(
        self,
        *,
        organization_id: UUID,
        request_id: UUID,
        kind: str,
        approved: bool,
        agent_id: UUID,
        agent_name: str,
        bot_name: str,
        requester_id: UUID,
    ) -> None:
        """Tell the one who asked that their request to bind an agent was decided."""
        path = self._link(f"/agents/{agent_id}", organization_id)
        ask = self._binding_ask(kind, agent_name=agent_name, bot_name=bot_name)
        await self._center.write(
            recipients=[requester_id],
            event_type=NotificationEventType.CHANNEL_BINDING_DECIDED,
            occurrence_id=str(request_id),
            summary=f"Your request to {ask} was {'approved' if approved else 'declined'}.",
            context_url=path,
            render_context={
                "request_id": str(request_id),
                "kind": kind,
                "approved": approved,
                "app_name": settings.PROJECT_NAME,
                "page_url": absolute_context_url(path),
            },
            organization_id=organization_id,
        )

    async def content_reported(
        self,
        *,
        organization_id: UUID,
        report_id: UUID,
        reason: str,
        agent_answer: bool,
        blocked_author: bool,
        reporter_name: str,
        recipients: Sequence[UUID],
    ) -> None:
        """Somebody reported a message, and perhaps blocked who wrote it.

        Told to those who decide reports (see
        :data:`app.services.content_reports.MEMBERS_MANAGE_ROLES`). Names the reporter
        and the reason, never the message, which the deciders read in the console.
        """
        path = self._link(f"/orgs/{organization_id}/members?tab=reports", organization_id)
        what = "an agent's answer" if agent_answer else "a member's message"
        summary = f"{reporter_name} reported {what} as {reason}."
        if blocked_author:
            summary = f"{reporter_name} reported {what} as {reason} and blocked its author."
        render_context = {
            "report_id": str(report_id),
            "reason": reason,
            "app_name": settings.PROJECT_NAME,
            "page_url": absolute_context_url(path),
        }
        for user_id in recipients:
            await self._center.write(
                recipients=[user_id],
                event_type=NotificationEventType.CONTENT_REPORTED,
                occurrence_id=str(report_id),
                summary=summary,
                context_url=path,
                render_context=render_context,
                organization_id=organization_id,
            )

    async def workflow_log_alert(
        self,
        rule: WorkflowLogAlertRule,
        workflow: Workflow,
        *,
        firing_id: UUID,
        count: int,
    ) -> None:
        """A workflow's log crossed a rule's threshold: told to the rule's audience.

        Names the workflow, the rule and how many lines matched, never the lines - the
        Logs page the link opens shows them, to whoever may still view the workflow.
        The audience resolves as an agent alert's does (`admins`, `owner`, `chosen`):
        the owner and the chosen members only while they still belong.
        """
        recipients = await self._audience_ids(
            AlertSpec(
                to=[AlertAudience(audience) for audience in rule.audience],
                user_ids=list(rule.user_ids),
            ),
            organization_id=workflow.organization_id,
            owner_user_id=workflow.owner_user_id,
            initiator_user_id=None,
        )
        if not recipients:
            return
        query: list[tuple[str, str]] = []
        if rule.node_instance_id is not None:
            query.append(("step", str(rule.node_instance_id)))
        query.extend(("outcome", outcome) for outcome in rule.outcomes)
        # The log page shows test runs unless told otherwise; an alert counts real runs.
        query.append(("test", "0"))
        path = self._link(
            f"/workflows/{workflow.id}/logs?{urlencode(query)}", workflow.organization_id
        )
        minutes = rule.window_minutes
        window = f"{minutes // 60} hours" if minutes >= 120 else f"{minutes} minutes"
        await self._center.write(
            recipients=sorted(recipients),
            event_type=NotificationEventType.WORKFLOW_LOG_ALERT,
            occurrence_id=str(firing_id),
            summary=(
                f"{rule.name}: {count} {'occurrence' if count == 1 else 'occurrences'} in the log "
                f"of {workflow.name} in the last {window}."
            ),
            context_url=path,
            render_context={
                "wording": "workflow_log_alert",
                "rule_name": rule.name,
                "count": count,
                "workflow_name": workflow.name,
                "window_minutes": minutes,
                "workflow_id": str(workflow.id),
                "rule_id": str(rule.id),
                "app_name": settings.PROJECT_NAME,
                "page_url": absolute_context_url(path),
            },
            organization_id=workflow.organization_id,
        )

    async def api_key_revocation(
        self, key: ApiKey, *, unused_days: int, revoke_on: datetime | None = None
    ) -> None:
        """Tell a key's owner the unused-key policy will revoke it on `revoke_on`, or has.

        `unused_days` is how long the key has gone unused so far, which a warning
        sent a week early gives as less than the policy's limit. Once per warning -
        a use clears it, and a later warning is a new one - and once per revocation.
        The link opens the keys to review, where the warning offers Keep and Revoke now.
        """
        path = self._link("/settings/api-keys?show=review", key.organization_id)
        if revoke_on is not None:
            warned_at = key.auto_revoke_warned_at or revoke_on
            occurrence_id = f"{key.id}:warning:{warned_at.isoformat()}"
            summary = (
                f"Your API key {key.name} has not been used for {unused_days} days and will be "
                f"revoked on {revoke_on.date().isoformat()}. A revoked key cannot be restored. "
                f"{_KEEP_STOPS_IT}"
            )
            render_context: dict[str, str] = {
                "wording": "api_key_revocation_warning",
                "revoke_on": revoke_on.date().isoformat(),
            }
        else:
            occurrence_id = f"{key.id}:revoked"
            summary = (
                f"Your API key {key.name} was revoked: it had not been used for {unused_days} days. "
                "Create a new key if you still need one."
            )
            render_context = {"wording": "api_key_revoked"}
            warnings = await notification_repo.by_occurrence(
                self.db,
                event_type=NotificationEventType.API_KEY_REVOCATION,
                occurrence_id=f"{key.id}:warning:",
                prefix=True,
            )
            await notification_repo.set_resolved(
                self.db,
                notifications=[
                    warning
                    for warning in warnings
                    if "resolved" not in (warning.render_context or {})
                ],
                outcome="done",
                at=datetime.now(UTC),
            )
        await self._center.write(
            recipients=[key.user_id],
            event_type=NotificationEventType.API_KEY_REVOCATION,
            occurrence_id=occurrence_id,
            summary=summary,
            context_url=path,
            render_context={
                **render_context,
                "key_name": key.name,
                "days": unused_days,
                "app_name": settings.PROJECT_NAME,
                "url": absolute_context_url(path),
            },
            organization_id=key.organization_id,
        )

    async def api_key_revocation_called_off(
        self, key: ApiKey, *, warned_at: datetime, reason: str
    ) -> None:
        """Tell a key's owner a revocation they were warned of will not happen, and why.

        Their warning is marked resolved and read. `reason` is kept, used, policy_off or
        later, for a longer limit that moved the revocation more than a week away.
        """
        occurrence = f"{key.id}:warning:{warned_at.isoformat()}"
        warnings = await notification_repo.by_occurrence(
            self.db, event_type=NotificationEventType.API_KEY_REVOCATION, occurrence_id=occurrence
        )
        if not warnings:
            return
        await notification_repo.set_resolved(
            self.db, notifications=warnings, outcome="called_off", at=datetime.now(UTC)
        )
        path = self._link("/settings/api-keys", key.organization_id)
        await self._center.write(
            recipients=[key.user_id],
            event_type=NotificationEventType.API_KEY_REVOCATION,
            occurrence_id=f"{key.id}:called_off:{warned_at.isoformat()}",
            summary=f"Your API key {key.name} will no longer be revoked.",
            context_url=path,
            render_context={
                "wording": "api_key_revocation_called_off",
                "key_name": key.name,
                "reason": reason,
                "app_name": settings.PROJECT_NAME,
                "url": absolute_context_url(path),
            },
            organization_id=key.organization_id,
        )

    def _link(self, path: str, organization_id: UUID) -> str:
        """A console path that says which organization it is about.

        Every alert URL used to be organization-agnostic, and the page it opens
        acts on whichever organization the reader last used - `apiClient` stamps
        `X-Organization-Id` from a selection persisted per browser. So somebody in
        two organizations who was last working in Globex opened the approval alert
        for a run in Acme and read *Globex's* queue: very likely empty, and
        reading as "nothing is waiting" about a run that is parked and ageing
        towards `ApprovalService.expire_stale` (#1204).

        `?org=` is the parameter, decided here rather than at four call sites, and
        the console adopts it the way it already adopts the id in `/orgs/{id}` -
        a page that names an organization *is* that organization (#1032).

        The separator is chosen from the path because one of the four already
        carries a query: the approvals link is `/runs?tab=approvals` (#935), and
        appending a second `?` to it names no organization at all - the console
        reads `tab=approvals?org=...` as the tab.

        A path and not a URL, because the console is what reads this one: the
        value is stored in `notifications.context_url`, and a destination
        carrying an origin is somewhere else entirely as far as the router is
        concerned - so the click reloaded the whole document to reach a page
        the reader was usually already standing inside, throwing away the query
        cache and racing the mark-read write against the unload. The one reader
        with no origin to resolve a path against is an email, and
        `absolute_context_url` is where that origin goes back on - which is why
        every `*_url` in a `render_context` here is absolute and every
        `context_url` beside it is not.
        """
        separator = "&" if "?" in path else "?"
        return f"{path}{separator}org={organization_id}"

    def _collection_link(self, collection_id: UUID | None, organization_id: UUID) -> str:
        """A collection's own page, or the RAG list when there is no specific
        one - `knowledge_base_id` is nullable (a document a sync recorded
        against no linked knowledge base), and the fallback still opens
        somewhere useful rather than a broken link."""
        path = f"/rag/{collection_id}" if collection_id is not None else "/rag"
        return self._link(path, organization_id)

    def _deployment_or_org_link(self, path: str, organization_id: UUID | None) -> str:
        """`_link`, minus the `?org=` when there is none to name - an
        app-admin audience row (impersonation, an app admin's own user
        management) has no organization at all, and `?org=None` would name
        one that does not exist."""
        if organization_id is None:
            return path
        return self._link(path, organization_id)

    async def _ingestion_audience(
        self, initiator_user_id: UUID | None, organization_id: UUID
    ) -> set[UUID]:
        """Whoever personally asked for this ingestion or sync, falling back
        to the organization's administrators when nobody did - a synced
        document, or a scheduled sync, has no natural person to name."""
        if initiator_user_id is not None:
            return await member_repo.list_member_ids_for(
                self.db, organization_id=organization_id, user_ids=[initiator_user_id]
            )
        return await self._administrator_ids(organization_id)

    async def _administrator_ids(self, organization_id: UUID) -> set[UUID]:
        """Everyone who administers this deployment or this organization.

        The organization's owners and admins, plus the deployment's app admins -
        who hold no membership row and would be missed by a query scoped to
        one. Identity only, no preference filter (Decision 2): the write path
        resolves who a row is *for* first, and applies a channel's preference
        afterward, per recipient.
        """
        by_role = await member_repo.list_member_ids_by_role(
            self.db, organization_id=organization_id, roles=_ESCALATION_ROLES
        )
        app_admins = await member_repo.list_app_admin_ids(self.db)
        return set(by_role) | set(app_admins)

    async def _security_audience(self, organization_id: UUID | None) -> set[UUID]:
        """`org_admins` when the entry belongs to one organization, else the
        deployment's own app admins - never both, unlike `_administrator_ids`.
        An organization's own owner/admin has no standing over another
        organization's secret, so an org-scoped `security_event` reaches only
        that organization's escalation roles; an app-admin-audience row
        (impersonation, an app admin's own user management) has no
        organization to scope owners/admins by at all.
        """
        if organization_id is not None:
            by_role = await member_repo.list_member_ids_by_role(
                self.db, organization_id=organization_id, roles=_ESCALATION_ROLES
            )
            return set(by_role)
        return set(await member_repo.list_app_admin_ids(self.db))

    async def _audience_ids(
        self,
        alert: AlertSpec,
        *,
        organization_id: UUID,
        owner_user_id: UUID | None,
        initiator_user_id: UUID | None,
    ) -> set[UUID]:
        """Every person one alert resolves to, deduplicated.

        A disabled alert resolves to nobody, and that is the whole of what
        disabling means - there is no fallback audience.

        **Anything keyed on a person is scoped to this organization's members.**
        `chosen` ids are written by whoever may edit the agent, so without that
        scoping an author could name a user id from another tenant and have
        them notified of this organization's name, the agent's name and what a
        run spent. The `admins` audience is the deliberate exception: it
        includes the deployment's app admins, who hold no membership row
        anywhere.
        """
        if not alert.enabled:
            return set()

        recipients: set[UUID] = set()

        # Role-derived, and deliberately wider than the organization: an app
        # admin holds no membership row and administers the deployment.
        if AlertAudience.ADMINS in alert.to:
            recipients.update(await self._administrator_ids(organization_id))

        # Person-derived, and every one of these is membership-scoped. The ids
        # differ in where they come from - a column on the agent, a column on the
        # run, a list in the spec - and only the last is author-supplied, but they
        # go through one resolver so the scoping cannot be got right in two places
        # and wrong in the third.
        named: list[UUID] = []
        if AlertAudience.OWNER in alert.to and owner_user_id is not None:
            named.append(owner_user_id)
        if AlertAudience.INITIATOR in alert.to and initiator_user_id is not None:
            named.append(initiator_user_id)
        if AlertAudience.CHOSEN in alert.to:
            named.extend(alert.user_ids)
            named.extend(
                member.user_id
                for member in await group_repo.audience_members(
                    self.db, organization_id=organization_id, group_ids=alert.group_ids
                )
            )

        if named:
            recipients.update(
                await member_repo.list_member_ids_for(
                    self.db, organization_id=organization_id, user_ids=named
                )
            )

        return recipients


_SHOWN_CASES = 5


def _clip(text: str, limit: int = 200) -> str:
    """One line of a person's text, short enough for a notification's summary."""
    line = " ".join(text.split())
    return line if len(line) <= limit else f"{line[: limit - 1]}…"


def _suite_summary(
    suite: EvalSuite, result: EvalSuiteResult, *, agent: Agent, summary: EvalSuiteSummary | None
) -> str:
    """One line saying which suite, on what, why - and, for a failure, which cases. A
    pass is told only when it ran uncompared, and says why."""
    on = f"{agent.name} v{result.version_number}" if result.version_number else agent.name
    deciding = result.status in (
        EvalSuiteResultStatus.FAILED.value,
        EvalSuiteResultStatus.INCONCLUSIVE.value,
    )
    if result.status == EvalSuiteResultStatus.PASSED.value and summary and summary.message:
        return f"{suite.name} passed on {on}. {summary.message}"
    if not deciding:
        why = (summary.message if summary and summary.message else None) or (result.reason or "")
        return f"{suite.name} did not run on {on}: {why.rstrip('.')}."
    failed = result.status == EvalSuiteResultStatus.FAILED.value
    reasons = summary.reasons if summary else []
    if reasons:
        said = "; ".join(_reason_text(reason) for reason in reasons)
    elif summary and summary.message:
        said = summary.message.rstrip(".")
    else:
        said = "below its threshold"
    line = f"{suite.name} {'failed' if failed else 'could not decide'} on {on}: {said}."
    cases = _listed_cases(result, summary)
    if cases:
        named = ", ".join(f"'{text}'" for text in cases[:_SHOWN_CASES])
        more = len(cases) - _SHOWN_CASES
        label = "Failing" if failed else "Undecided"
        line += f" {label}: {named}" + (f" and {more} more." if more > 0 else ".")
    return line


def _listed_cases(result: EvalSuiteResult, summary: EvalSuiteSummary | None) -> list[str]:
    """The cases a failed suite's line names - an undecided one names only those it could not grade."""
    failed = result.status == EvalSuiteResultStatus.FAILED.value
    return [
        case.input
        for case in (summary.failing_cases if summary else [])
        if failed or case.kind in ("ungraded", "incomplete")
    ]


def _suite_wording(
    result: EvalSuiteResult, summary: EvalSuiteSummary | None
) -> dict[str, str | int]:
    """The values a failed or undecided suite's line is worded from in the reader's language.

    Only a line built from threshold reasons: a pass with a note, a suite that did not
    run and a failure explained by a message carry English of their own, and keep it.
    """
    if result.status not in (
        EvalSuiteResultStatus.FAILED.value,
        EvalSuiteResultStatus.INCONCLUSIVE.value,
    ):
        return {}
    reasons = summary.reasons if summary else []
    if not reasons and summary and summary.message:
        return {}
    cases = _listed_cases(result, summary)
    shown = ", ".join(f"'{text}'" for text in cases[:_SHOWN_CASES])
    return {
        "wording": "eval_suite_failed",
        "reasons": json.dumps([reason.model_dump(mode="json") for reason in reasons]),
        **({"version": result.version_number} if result.version_number else {}),
        **({"cases": shown} if cases else {}),
        **({"more_cases": len(cases) - _SHOWN_CASES} if len(cases) > _SHOWN_CASES else {}),
    }


def _reason_text(reason: ThresholdReason) -> str:
    value = reason.value or 0
    limit = reason.limit or 0
    match reason.code:
        case "pass_rate_below":
            return f"pass rate {value:.0%} is below {limit:.0%}"
        case "nothing_graded":
            return "no case could be graded"
        case "regressions":
            return (
                "1 case breaks reproducibly"
                if int(value) == 1
                else f"{int(value)} cases break reproducibly"
            )
        case "cost_per_pass_rise":
            if reason.detail == "zero_baseline":
                return "cost per passed case rose from zero, exceeding every percentage ceiling"
            return f"cost per passed case rose {value:.0%}"
        case "p95_rise":
            if reason.detail == "zero_baseline":
                return "p95 latency rose from zero, exceeding every percentage ceiling"
            return f"p95 latency rose {value:.0%}"
        case "ungraded":
            return f"{int(value)} case(s) nothing grades"
        case "incomplete":
            return f"{int(value)} case(s) the provider or a scorer failed on"
        case "crashed":
            return f"the agent's run failed on {int(value)} case(s)"
        case _:
            return "the comparison is invalid"


_AT_QUOTE = "quote"
_EVAL_SUMMARY = {
    "completed": "Your test finished.",
    "failed": "Your test could not finish.",
    "cancelled": "Your test was cancelled.",
    "budget_exceeded": "Your test stopped at its budget.",
}
_GENERATION_SUMMARY = {
    "ready": "Your test questions are written and wait for your review.",
    "failed": "Writing your test questions failed.",
}
_STOP_SENTENCE = {
    "no_data": "it needs more test questions or feedback.",
    "no_proposal": "no change fits the current instructions.",
    "budget": "the next step does not fit the spending limit.",
    "inconclusive": "too few answers could be graded reliably.",
    "regression": "the changes broke questions that worked before.",
    "no_change": "no change made a measurable difference.",
    "max_iterations": "it reached its attempt limit.",
    "repeat_candidate": "it proposed changes it had already tested.",
    "permission": "the access it needs is no longer available.",
    "stale": "the agent or its test questions changed.",
    "stalled": "a step stopped making progress.",
    "proposal": "writing the changes failed.",
    "eval": "testing the changes failed.",
    "superseded": "newer suggestions replaced these.",
    "knowledge_only": "topics are missing from the knowledge base - draft the ones you want.",
    "draft": "drafting the knowledge documents failed.",
    "expired": "nobody took the next step for seven days.",
    "criteria_worse": "a criterion the answers are graded on got worse, though no question broke.",
}
# An attempt that did not do better ends where a person decides whether to try again.
_RESULT_REASONS = frozenset({"no_change", "regression", "inconclusive", "criteria_worse"})
_CRITERIA_VERDICTS = frozenset({"criteria_better", "criteria_worse"})
NOTIFIED_CRITERIA = 3
"""Criteria a notification names; the result page shows every one."""


def moved_criteria(
    verdict: str | None, criteria: Sequence[CriterionDetail]
) -> list[MovedCriterion]:
    """The criteria an attempt judged on criteria moved, worse first, with their counts.

    Empty for any other verdict: a question that flipped says more than a criterion.
    """
    if verdict not in _CRITERIA_VERDICTS:
        return []
    moved: list[MovedCriterion] = [
        {
            "scorer": item["scorer"],
            "name": item["name"],
            "graded": item["graded"],
            "before": item["before"],
            "after": item["after"],
            "direction": "worse" if item["broken"] else "better",
        }
        for item in criteria
        if item["broken"] or (item["fixed"] and item["after"] >= item["before"])
    ]
    moved.sort(key=lambda item: item["direction"] != "worse")
    for item in moved:
        if sum(other["name"] == item["name"] for other in criteria) > 1:
            item["display_name"] = f"{item['name']} [{item['scorer']}]"
    return moved[:NOTIFIED_CRITERIA]


def _criteria_sentence(criteria: Sequence[MovedCriterion]) -> str:
    better = [item for item in criteria if item["direction"] == "better"]
    worse = [item for item in criteria if item["direction"] == "worse"]

    def label(item: MovedCriterion) -> str:
        if (display_name := item.get("display_name")) is not None:
            return display_name
        scorer = item.get("scorer")
        duplicate = sum(other["name"] == item["name"] for other in criteria) > 1
        return f"{item['name']} [{scorer}]" if scorer and duplicate else item["name"]

    def listed(items: Sequence[MovedCriterion]) -> str:
        return ", ".join(
            f"{label(item)} {item['before']}/{item['graded']} → {item['after']}/{item['graded']}"
            for item in items
        )

    parts = []
    if better:
        parts.append(f"better on {listed(better)}")
    if worse:
        parts.append(f"worse on {listed(worse)}")
    return f" The selected attempt is {' and '.join(parts)}; no whole question flipped."


_CHECK_SUMMARY = {
    "knowledge_check": "The knowledge document check in your improvement of {agent} finished.",
    "attribution_check": "Testing each change in your improvement of {agent} finished.",
}
_DECIDED_SUMMARY = {
    "accepted": "The changes from your improvement of {agent} were kept as a draft.",
    "published": "The changes from your improvement of {agent} were published.",
    "rejected": "The changes from your improvement of {agent} were discarded.",
    "cancelled": "Your improvement of {agent} was stopped by an administrator.",
}


# Where a session waits, by the step it finished: reading the examples, sorting
# them, or proposing changes for a person to look over.
_WAITING_SUMMARY = {
    "analyzing": "Your improvement of {agent} has read its examples. Look them over, then take the next step.",
    "classifying": "Your improvement of {agent} has sorted its examples. Look them over, then take the next step.",
    "filtering": "Your improvement of {agent} has changes ready. Look them over, then take the next step to check them.",
}


def _improvement_summary(
    agent_name: str,
    status: str,
    reason: str | None,
    *,
    blocked: NextStepBlocked | None = None,
    criteria: Sequence[MovedCriterion] = (),
) -> str:
    """The bell's English line for a finished session; it names no internal status."""
    line = _improvement_line(agent_name, status, reason, blocked=blocked)
    return line + _criteria_sentence(criteria) if criteria else line


def _improvement_line(
    agent_name: str, status: str, reason: str | None, *, blocked: NextStepBlocked | None
) -> str:
    if blocked is not None:
        return (
            f"Your improvement of {agent_name} has changes, but too few test questions are "
            f"left to check them: {blocked.needed} more are needed, and this session's "
            "questions are fixed. End it, add questions and start a new one."
        )
    if reason in _CHECK_SUMMARY:
        return _CHECK_SUMMARY[reason].format(agent=agent_name)
    if status in _DECIDED_SUMMARY:
        return _DECIDED_SUMMARY[status].format(agent=agent_name)
    if status == "waiting":
        return _WAITING_SUMMARY.get(reason or "", _WAITING_SUMMARY["analyzing"]).format(
            agent=agent_name
        )
    if status == "ready":
        return f"Your improvement of {agent_name} is ready to review."
    because = _STOP_SENTENCE.get(reason or "")
    if status == "failed":
        head = f"Your improvement of {agent_name} could not finish"
    elif status == "stopped" and reason in _RESULT_REASONS:
        head = f"Your improvement of {agent_name} finished an attempt"
    else:
        head = f"Your improvement of {agent_name} stopped"
    return f"{head}: {because}" if because else f"{head}."
