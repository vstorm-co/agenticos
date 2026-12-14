"""What this deployment holds about one person: handing it over, and removing it.

GDPR art. 15 (access) and art. 17 (erasure) are the two requests a client's data
protection officer forwards on day one of any deployment with EU staff or
customers, and both are answered from one inventory (#1421). The inventory itself
is prose, in `docs/security.md`: every table with a reference to a person, and
whether it cascades, is anonymised, or is retained with the reason.

**The line this service draws.** What is *about* a person goes: their threads,
their ratings, their sessions, what agents wrote down about them, the platform
accounts they linked. What they merely *created* belongs to the organization -
an agent the team runs on, a knowledge base, a stored credential - and is handed
on rather than removed, which `UserService._release_owned_rows` has done since
#9. Deleting a colleague's account must not delete the agent the team depends on.

**What an export is not.** It is a document a person reads, not a dump of every
column a row happens to carry. Each table names its fields, so adding a column
never silently adds it to what everybody can download - and the audit trail is
deliberately absent: an entry naming a deleted actor is worse than one naming
nobody, so those are retained rather than exported or removed.
"""

import logging
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.memory_keys import person_owner_key
from app.db.locks import LockScope, hold_subject
from app.db.models.notification import Notification
from app.db.models.virtual_table import VirtualTableSchemaVersion
from app.repositories import (
    message_reaction_repo,
    oidc_username_repo,
    personal_data_repo,
    run_outcome_repo,
    user_repo,
)
from app.repositories import personal_context as context_repo
from app.schemas.personal_data import (
    ChatGPTRegistrationRead,
    CodingTaskChangeExport,
    ConnectedAccountExport,
    MeetingAttachmentExport,
    MeetingCalendarJoinExport,
    MeetingCalendarSettingsExport,
    MeetingChatMessageExport,
    MeetingCorrectionExport,
    MeetingExport,
    MeetingParticipantExport,
    MeetingShareExport,
    MeetingSummaryExport,
    MeetingTaskCandidateExport,
    MeetingTranscriptLineExport,
    MeetingTranscriptVersionExport,
    OutcomeExport,
    PersonalDataExport,
    PersonalDataPurge,
    PhoneCallExport,
    PhoneCaseAttemptExport,
    PhoneContactExport,
    PrivateTaskBoardExport,
    PrivateTaskHistoryExport,
    PrivateTaskRecordExport,
    PrivateTaskSchemaExport,
    ProjectTrackingExport,
    RoutineAnswerExport,
    RoutineDeviceWaitExport,
    RoutineHealthExport,
    RoutineSourceExport,
)
from app.schemas.personal_model_key import PersonalModelGenerationRead, PersonalModelKeyRead
from app.services.dataset import redact_credentials
from app.services.mfa import require_organization_session

logger = logging.getLogger(__name__)

_CONVERSATION_FIELDS = ("id", "title", "created_at", "updated_at", "is_archived")
_MESSAGE_FIELDS = ("id", "conversation_id", "role", "content", "ordinal", "created_at")
_TOOL_CALL_FIELDS = (
    "id",
    "message_id",
    "tool_name",
    "args",
    "result",
    "script_calls",
    "status",
    "started_at",
)
_RATING_FIELDS = ("id", "message_id", "rating", "comment", "created_at")
_REACTION_FIELDS = ("id", "message_id", "emoji", "created_at")
_OUTCOME_FIELDS = ("id", "run_id", "label", "verdict", "value", "note", "observed_at", "created_at")
_VERDICT_FIELDS = ("id", "dataset_id", "case_id", "human_passed", "human_note", "reviewed_at")
_SCORED_ANSWER_FIELDS = ("id", "dataset_id", "case_id", "run_id", "answer", "created_at")
_SESSION_FIELDS = ("id", "device_name", "device_type", "ip_address", "created_at", "last_used_at")
_RUN_FIELDS = ("id", "agent_id", "status", "surface", "cost_usd", "created_at")
_KNOWLEDGE_SEARCH_FIELDS = ("id", "run_id", "agent_id", "query", "result_count", "created_at")
_MEMORY_FIELDS = ("id", "agent_id", "name", "content", "updated_at")
_CLAIM_FIELDS = (
    "id",
    "organization_id",
    "agent_id",
    "subject",
    "statement",
    "kind",
    "origin",
    "status",
    "source_conversation_id",
    "source_run_id",
    "observed_at",
    "effective_from",
    "effective_to",
    "supersedes_id",
    "derived_from",
    "episode",
)
_IDENTITY_FIELDS = ("id", "platform", "platform_user_id", "platform_username", "server_url")
_COMMAND_FIELDS = ("id", "name", "prompt", "created_at")
_LAYOUT_FIELDS = ("id", "organization_id", "entries", "updated_at")
# Which site, where and when - never `sealed_state`, which is their live session
# on that site and would make the export a key to it.
_SIGN_IN_FIELDS = ("id", "organization_id", "site", "created_at", "last_used_at")
# Which key, what it may do and when - never `key_hash`, and the prefix only,
# which the console already shows and which cannot be presented on its own.
_API_KEY_FIELDS = (
    "id",
    "organization_id",
    "name",
    "prefix",
    "scopes",
    "created_at",
    "expires_at",
    "last_used_at",
    "revoked_at",
)
# The consent, not what it was exchanged for: codes and refresh tokens are hashes
# of live credentials and stay out.
_OAUTH_GRANT_FIELDS = ("id", "client_id", "organization_id", "scopes", "created_at", "revoked_at")
_NOTIFICATION_FIELDS = (
    "id",
    "event_type",
    "summary",
    "context_url",
    "organization_id",
    "in_app_visible",
    "read_at",
    "created_at",
)
ANONYMISED_CASE_INPUT = "[Removed: the person this case was taken from was erased]"
_NOTIFICATION_PREFERENCE_FIELDS = ("event_type", "channel", "enabled", "updated_at")
# Every field a draft can carry a person's words in, and every link back to them.
_CASE_PROPOSAL_FIELDS = (
    "id",
    "dataset_id",
    "origin",
    "input",
    "history",
    "reference_answer",
    "counter_example",
    "note",
    "tags",
    "source_run_id",
    "source_conversation_id",
    "source_message_id",
    "created_at",
)
_SUGGESTION_FIELDS = (
    "id",
    "organization_id",
    "kind",
    "title",
    "detail",
    "payload",
    "status",
    "watch_id",
    "urgent",
    "created_at",
    "decided_at",
)

_WATCH_FIELDS = (
    "id",
    "organization_id",
    "connection_id",
    "preset_key",
    "title",
    "instructions",
    "exclusions",
    "urgent",
    "interval_minutes",
    "is_active",
    "last_run_at",
    "created_at",
)

#: The account's own values, as an export hands them over.
#:
#: Named here for the same reason every other list is: a column added to `users`
#: must not arrive in everybody's download by itself. What is absent is absent on
#: purpose - the password hash, the credential version, the app-admin flag and
#: every internal id, none of which is the person's data to take away.
_PROFILE_FIELDS = (
    "id",
    "email",
    # An address this deployment currently holds about the person, even though
    # nothing is sent to it yet: a staged change is theirs to take away and to
    # see that we have (#1772).
    "pending_email",
    "full_name",
    "is_active",
    "created_at",
    "avatar_url",
    "avatar_color",
    "onboarding_completed_at",
    "oauth_provider",
    "notify_budget_alerts",
    "notify_approval_requests",
    "notify_usage_reports",
    # What every agent is told about them, and how the console speaks to them
    # (#2301): their own words and choices, so theirs to take away.
    "locale",
    "time_zone",
    "job_title",
    "about",
    "working_hours",
    "proactive_opt_out",
)


class _OrganizationContent(Protocol):
    @property
    def organization_id(self) -> UUID: ...


class _MembershipContent(BaseModel):
    id: UUID
    personal_starters: list[str] | None


class _ExportContentMfa:
    """Check selected content before projection loses organization provenance.

    Account metadata and bare memberships do not require organization access.
    App-admin exports of another account retain their deployment-authority path.
    """

    def __init__(self, db: AsyncSession, *, required: bool) -> None:
        self.db = db
        self.required = required
        self.checked: set[UUID] = set()

    async def organization(self, organization_id: UUID) -> None:
        if self.required and organization_id not in self.checked:
            await require_organization_session(self.db, organization_id, verified=False)
            self.checked.add(organization_id)

    async def rows[T: _OrganizationContent](self, rows: list[T]) -> list[T]:
        if self.required:
            for row in rows:
                await self.organization(row.organization_id)
        return rows

    async def task_schemas(
        self, rows: list[VirtualTableSchemaVersion]
    ) -> list[VirtualTableSchemaVersion]:
        if self.required:
            provenance = await personal_data_repo.organizations_for_task_tables(
                self.db, [row.table_id for row in rows]
            )
            for row in rows:
                await self.organization(provenance[row.table_id])
        return rows

    async def notifications(self, rows: list[Notification]) -> list[Notification]:
        if self.required:
            for row in rows:
                # Deployment-wide account notices have no organization.
                if row.organization_id is not None:
                    await self.organization(row.organization_id)
        return rows

    async def memberships[T: Mapping[str, object]](self, rows: list[T]) -> list[T]:
        if self.required:
            selected = [_MembershipContent.model_validate(row) for row in rows]
            content_ids = [row.id for row in selected if row.personal_starters]
            provenance = await personal_data_repo.organizations_for_memberships(
                self.db, content_ids
            )
            for membership_id in content_ids:
                # Query only provenance, never re-read starters: a concurrent
                # clear cannot unprotect words already selected for this export.
                await self.organization(provenance[membership_id])
        return rows

    async def work_context(self, rows: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
        if self.required:
            for row in rows:
                # This service constructs the outer dictionary; payload fields
                # supplied by a user never determine its organization.
                value = row["organization_id"]
                if not isinstance(value, str):
                    raise TypeError("Export work context requires organization provenance")
                await self.organization(UUID(value))
        return rows


class PersonalDataService:
    """One person's data, read out or removed."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _work_context(self, user_id: UUID) -> list[dict[str, JsonValue]]:
        from pydantic import TypeAdapter

        from app.services.access import member_context
        from app.services.conversation import ConversationService

        result: list[dict[str, JsonValue]] = []
        for row in await context_repo.for_user(self.db, user_id=user_id):
            ctx = await member_context(
                self.db, organization_id=row.organization_id, user_id=user_id
            )
            if ctx is None:
                continue
            if row.source_key.startswith(("conversation:", "part:")):
                conversation_id = UUID(row.source_key.split(":")[1])
                if conversation_id not in await ConversationService(
                    self.db
                ).visible_conversation_ids(ctx, {conversation_id}):
                    continue
            result.append(
                TypeAdapter(dict[str, JsonValue]).validate_python(
                    {
                        "organization_id": str(row.organization_id),
                        "source_key": row.source_key,
                        "payload": row.payload,
                    }
                )
            )
        return result

    async def export(
        self,
        user_id: UUID,
        *,
        actor_user_id: UUID,
        reason: str | None = None,
        mfa_verified: bool = False,
    ) -> PersonalDataExport:
        """Everything this deployment holds about `user_id`, as one document.

        **Audited, including a person exporting themselves.** An export is a copy
        of everything about somebody leaving the deployment in one file, which is
        exactly the shape of a data breach when the person asking is not who they
        claim to be. The entry records who asked, about whom, and - for an
        administrator - why.

        Args:
            user_id: Whose data.
            actor_user_id: Who is asking. The same person, or an app admin.
            reason: Why, recorded when an administrator exports somebody else's.
            mfa_verified: Trusted current-session proof for a self-export. Protected
                organization content refuses the entire export without it.
        """
        user = await user_repo.get_by_id(self.db, user_id)
        if user is None:
            from app.core.exceptions import NotFoundError

            raise NotFoundError(message="User not found", details={"user_id": user_id})

        content_mfa = _ExportContentMfa(
            self.db, required=actor_user_id == user_id and not mfa_verified
        )
        conversations = await content_mfa.rows(
            await personal_data_repo.conversations_of(self.db, user_id)
        )
        conversation_ids = [conversation.id for conversation in conversations]
        await self._refuse_if_too_large(conversation_ids, user_id=user_id)
        messages = await personal_data_repo.messages_in(self.db, conversation_ids, user_id=user_id)
        profile = personal_data_repo.as_rows([user], _PROFILE_FIELDS)[0]
        profile["id"] = str(user.id)
        # The identity provider's username, which links their Matrix account
        # (#3736): held about them, so theirs to see.
        profile["oidc_username"] = await oidc_username_repo.current_of(self.db, user_id=user_id)
        ratings = await personal_data_repo.ratings_of(self.db, user_id)
        if content_mfa.required:
            provenance = await personal_data_repo.organizations_for_messages(
                self.db, [rating.message_id for rating in ratings]
            )
            for rating in ratings:
                await content_mfa.organization(provenance[rating.message_id])
        export = PersonalDataExport(
            private_task_history=[
                PrivateTaskHistoryExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.private_task_history_of(self.db, user_id)
                )
            ],
            private_task_schemas=[
                PrivateTaskSchemaExport.model_validate(row)
                for row in await content_mfa.task_schemas(
                    await personal_data_repo.private_task_schemas_of(self.db, user_id)
                )
            ],
            private_task_boards=[
                PrivateTaskBoardExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.private_task_boards_of(self.db, user_id)
                )
            ],
            private_task_records=[
                PrivateTaskRecordExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.private_task_records_of(self.db, user_id)
                )
            ],
            connected_accounts=[
                ConnectedAccountExport.model_validate(row)
                for row in await personal_data_repo.connected_accounts_of(self.db, user_id)
            ],
            coding_task_changes=[
                CodingTaskChangeExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.coding_changes_in(self.db, conversation_ids)
                )
            ],
            outcomes=[
                OutcomeExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.outcomes_of(self.db, user_id)
                )
            ],
            phone_case_attempts=[
                PhoneCaseAttemptExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.phone_case_attempts_of(self.db, user_id)
                )
            ],
            phone_contacts=[
                PhoneContactExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.phone_contacts_of(self.db, user_id)
                )
            ],
            phone_calls=[
                PhoneCallExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.phone_calls_of(self.db, user_id)
                )
            ],
            meetings=await self._meetings(content_mfa, user_id),
            meeting_calendar_settings=[
                MeetingCalendarSettingsExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.meeting_calendar_settings_of(self.db, user_id)
                )
            ],
            meeting_calendar_joins=[
                MeetingCalendarJoinExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.meeting_calendar_joins_of(self.db, user_id)
                )
            ],
            project_trackers=[
                ProjectTrackingExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.project_trackers_of(self.db, user_id)
                )
            ],
            routine_sources=[
                RoutineSourceExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.routine_sources_of(self.db, user_id)
                )
            ],
            routine_health=[
                RoutineHealthExport.model_validate(row)
                for row in await content_mfa.rows(
                    await personal_data_repo.routine_health_of(self.db, user_id)
                )
            ],
            routine_device_waits=[
                RoutineDeviceWaitExport.model_validate(wait)
                for wait in await content_mfa.rows(
                    await personal_data_repo.routine_device_waits_of(self.db, user_id)
                )
            ],
            routine_deliveries=[
                RoutineAnswerExport.model_validate(receipt)
                for receipt in await content_mfa.rows(
                    await personal_data_repo.routine_deliveries_of(self.db, user_id)
                )
            ],
            exported_at=datetime.now(UTC),
            profile=profile,
            conversations=personal_data_repo.as_rows(conversations, _CONVERSATION_FIELDS),
            messages=personal_data_repo.as_rows(messages, _MESSAGE_FIELDS),
            tool_calls=personal_data_repo.as_rows(
                await personal_data_repo.tool_calls_in(
                    self.db, [message.id for message in messages]
                ),
                _TOOL_CALL_FIELDS,
            ),
            memberships=await content_mfa.memberships(
                await personal_data_repo.memberships_of(self.db, user_id)
            ),
            personal_work_context=await content_mfa.work_context(await self._work_context(user_id)),
            ratings=personal_data_repo.as_rows(ratings, _RATING_FIELDS),
            reactions=personal_data_repo.as_rows(
                await message_reaction_repo.of_user(self.db, user_id), _REACTION_FIELDS
            ),
            run_outcomes=personal_data_repo.as_rows(
                await content_mfa.rows(await run_outcome_repo.reported_by(self.db, user_id)),
                _OUTCOME_FIELDS,
            ),
            case_verdicts=personal_data_repo.as_rows(
                await content_mfa.rows(await personal_data_repo.verdicts_of(self.db, user_id)),
                _VERDICT_FIELDS,
            ),
            scored_answers=personal_data_repo.as_rows(
                await content_mfa.rows(
                    await personal_data_repo.scored_answers_of(self.db, user_id)
                ),
                _SCORED_ANSWER_FIELDS,
            ),
            sessions=personal_data_repo.as_rows(
                await personal_data_repo.sessions_of(self.db, user_id), _SESSION_FIELDS
            ),
            runs=personal_data_repo.as_rows(
                await content_mfa.rows(await personal_data_repo.runs_started_by(self.db, user_id)),
                _RUN_FIELDS,
            ),
            knowledge_searches=personal_data_repo.as_rows(
                await content_mfa.rows(
                    await personal_data_repo.knowledge_searches_of(self.db, user_id)
                ),
                _KNOWLEDGE_SEARCH_FIELDS,
            ),
            memory=personal_data_repo.as_rows(
                await content_mfa.rows(
                    await personal_data_repo.memory_about(self.db, person_owner_key(user_id))
                ),
                _MEMORY_FIELDS,
            ),
            memory_claims=personal_data_repo.as_rows(
                await content_mfa.rows(
                    await personal_data_repo.claims_about(self.db, person_owner_key(user_id))
                ),
                _CLAIM_FIELDS,
            ),
            channel_identities=personal_data_repo.as_rows(
                await personal_data_repo.identities_of(self.db, user_id), _IDENTITY_FIELDS
            ),
            slash_commands=personal_data_repo.as_rows(
                await personal_data_repo.slash_commands_of(self.db, user_id), _COMMAND_FIELDS
            ),
            dashboard_layouts=personal_data_repo.as_rows(
                await personal_data_repo.dashboard_layouts_of(self.db, user_id), _LAYOUT_FIELDS
            ),
            notifications=personal_data_repo.as_rows(
                await content_mfa.notifications(
                    await personal_data_repo.notifications_of(self.db, user_id)
                ),
                _NOTIFICATION_FIELDS,
            ),
            notification_preferences=personal_data_repo.as_rows(
                await personal_data_repo.notification_preferences_of(self.db, user_id),
                _NOTIFICATION_PREFERENCE_FIELDS,
            ),
            notification_routes=personal_data_repo.as_rows(
                await personal_data_repo.notification_routes_of(self.db, user_id),
                ("id", "organization_id", "channel", "session_id", "created_at"),
            ),
            chatgpt_registrations=[
                ChatGPTRegistrationRead.model_validate(row)
                for row in await personal_data_repo.chatgpt_registrations_of(self.db, user_id)
            ],
            personal_model_keys=[
                PersonalModelKeyRead.model_validate(row)
                for row in await personal_data_repo.personal_model_keys_of(self.db, user_id)
            ],
            personal_model_generations=[
                PersonalModelGenerationRead.model_validate(row)
                for row in await personal_data_repo.personal_model_generations_of(self.db, user_id)
            ],
            coding_accounts=personal_data_repo.as_rows(
                await personal_data_repo.coding_accounts_of(self.db, user_id),
                (
                    "id",
                    "organization_id",
                    "harness",
                    "label",
                    "secret_kind",
                    "enabled",
                    "created_at",
                ),
            ),
            browser_sign_ins=personal_data_repo.as_rows(
                await personal_data_repo.browser_sign_ins_of(self.db, user_id), _SIGN_IN_FIELDS
            ),
            api_keys=personal_data_repo.as_rows(
                await personal_data_repo.api_keys_of(self.db, user_id), _API_KEY_FIELDS
            ),
            oauth_grants=personal_data_repo.as_rows(
                await personal_data_repo.oauth_grants_of(self.db, user_id), _OAUTH_GRANT_FIELDS
            ),
            case_proposals=personal_data_repo.as_rows(
                await content_mfa.rows(
                    await personal_data_repo.case_proposals_from(self.db, user_id)
                ),
                _CASE_PROPOSAL_FIELDS,
            ),
            suggestions=personal_data_repo.as_rows(
                await content_mfa.rows(await personal_data_repo.suggestions_for(self.db, user_id)),
                _SUGGESTION_FIELDS,
            ),
            watches=personal_data_repo.as_rows(
                await content_mfa.rows(await personal_data_repo.watches_of(self.db, user_id)),
                _WATCH_FIELDS,
            ),
        )

        details: dict[str, Any] = {
            "conversations": len(export.conversations),
            "messages": len(export.messages),
            "own_request": actor_user_id == user_id,
        }
        if reason is not None:
            details["reason"] = reason
        await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            action="personal_data.exported",
            target_type="user",
            target_id=str(user_id),
            details=details,
        )
        return export

    async def _meetings(self, content_mfa: _ExportContentMfa, user_id: UUID) -> list[MeetingExport]:
        """The meetings they sent a bot to, each with everything kept about it, in order.

        The transcript holds the version the meeting reads and each version a summary
        was written from, so every summary can be read beside its source; the history
        of every edit, with both sides, is in `corrections`. An edited summary carries
        the action items of the summary it copies, as the meeting page shows them.
        """
        meetings = await content_mfa.rows(await personal_data_repo.meetings_of(self.db, user_id))
        ids = [meeting.id for meeting in meetings]
        versions: defaultdict[UUID, list[MeetingTranscriptVersionExport]] = defaultdict(list)
        for version in await personal_data_repo.meeting_versions_of(self.db, ids):
            versions[version.meeting_id].append(
                MeetingTranscriptVersionExport.model_validate(version)
            )
        lines: defaultdict[UUID, list[MeetingTranscriptLineExport]] = defaultdict(list)
        for line in await personal_data_repo.meeting_lines_of(self.db, ids):
            lines[line.meeting_id].append(MeetingTranscriptLineExport.model_validate(line))
        participants: defaultdict[UUID, list[MeetingParticipantExport]] = defaultdict(list)
        for person in await personal_data_repo.meeting_participants_of(self.db, ids):
            participants[person.meeting_id].append(MeetingParticipantExport.model_validate(person))
        attachments: defaultdict[UUID, list[MeetingAttachmentExport]] = defaultdict(list)
        for attachment in await personal_data_repo.meeting_attachments_of(self.db, ids):
            attachments[attachment.meeting_id].append(
                MeetingAttachmentExport.model_validate(attachment)
            )
        corrections: defaultdict[UUID, list[MeetingCorrectionExport]] = defaultdict(list)
        for correction in await personal_data_repo.meeting_corrections_of(self.db, ids):
            corrections[correction.meeting_id].append(
                MeetingCorrectionExport.model_validate(correction)
            )
        tasks: defaultdict[tuple[UUID, int], list[MeetingTaskCandidateExport]] = defaultdict(list)
        # In the order they were heard: the first item naming a task is the one that added it.
        added_by: dict[tuple[UUID, UUID], int] = {}
        for task in await personal_data_repo.meeting_task_candidates_of(self.db, ids):
            first = (
                None
                if task.task_id is None
                else added_by.setdefault((task.meeting_id, task.task_id), task.summary_number)
            )
            tasks[(task.meeting_id, task.summary_number)].append(
                MeetingTaskCandidateExport.model_validate(task).model_copy(
                    update={"kept_from_summary": None if first == task.summary_number else first}
                )
            )
        summaries: defaultdict[UUID, list[MeetingSummaryExport]] = defaultdict(list)
        for summary in await personal_data_repo.meeting_summaries_of(self.db, ids):
            summaries[summary.meeting_id].append(
                MeetingSummaryExport.model_validate(summary).model_copy(
                    update={
                        "tasks": tasks[(summary.meeting_id, summary.based_on or summary.number)]
                    }
                )
            )
        chat: defaultdict[UUID, list[MeetingChatMessageExport]] = defaultdict(list)
        for message in await personal_data_repo.meeting_chat_of(self.db, ids):
            chat[message.meeting_id].append(MeetingChatMessageExport.model_validate(message))
        shares: defaultdict[UUID, list[MeetingShareExport]] = defaultdict(list)
        for share in await personal_data_repo.meeting_shares_of(self.db, ids):
            shares[share.meeting_id].append(MeetingShareExport.model_validate(share))
        return [
            MeetingExport.model_validate(meeting).model_copy(
                update={
                    "transcript_versions": versions[meeting.id],
                    "transcript": lines[meeting.id],
                    "participants": participants[meeting.id],
                    "attachments": attachments[meeting.id],
                    "corrections": corrections[meeting.id],
                    "summaries": summaries[meeting.id],
                    "chat": chat[meeting.id],
                    "shares": shares[meeting.id],
                }
            )
            for meeting in meetings
        ]

    async def _refuse_if_too_large(self, conversation_ids: list[UUID], *, user_id: UUID) -> None:
        """Refuse an export this process would have to hold in memory whole.

        The document is assembled and serialized in one response and
        `MessageCreate.content` has no ceiling, so without this the caller
        decides how much memory a worker spends: a member can append to their
        own thread until an export of it exhausts the container, and the hourly
        limit bounds how often that happens rather than how large one is.

        A refusal rather than a truncation, because a partial answer to an
        art. 15 request that does not say it is partial is worse than no answer,
        and `agenticos cmd data-protection-report` plus a direct query is the
        operator's path for the rare person this catches. `docs/security.md`
        says so beside the inventory.

        Raises:
            BadRequestError: The person's messages are larger than
                `PERSONAL_DATA_EXPORT_MAX_CHARS`, naming both numbers so an
                operator can act on it.
        """
        size = await personal_data_repo.export_size(self.db, conversation_ids)
        size += await personal_data_repo.coding_change_export_size(self.db, conversation_ids)
        size += await personal_data_repo.routine_answer_export_size(self.db, user_id)
        size += await personal_data_repo.routine_device_wait_export_size(self.db, user_id)
        size += await personal_data_repo.routine_health_export_size(self.db, user_id)
        size += await personal_data_repo.routine_source_export_size(self.db, user_id)
        size += await personal_data_repo.project_tracking_export_size(self.db, user_id)
        size += await personal_data_repo.decision_episode_export_size(self.db, user_id)
        size += await personal_data_repo.phone_export_size(self.db, user_id)
        size += await personal_data_repo.meeting_export_size(self.db, user_id)
        size += await personal_data_repo.outcome_export_size(self.db, user_id)
        size += await personal_data_repo.private_task_export_size(self.db, user_id)
        ceiling = settings.PERSONAL_DATA_EXPORT_MAX_CHARS
        if size > ceiling:
            raise BadRequestError(
                message=(
                    "This account holds more conversation text than one export can carry. "
                    "An administrator can produce it from the database instead."
                ),
                details={"characters": size, "limit": ceiling},
            )

    async def purge(self, user_id: UUID) -> PersonalDataPurge:
        """Remove what no cascade reaches, before the user row goes.

        These resources hold data *about* a person without a user foreign key
        that would remove their contents:

        - private task boards, keyed by a scope UUID; their managed tables and
          queued lifecycle work are removed before deleting the account;
        - `agent_memory_files`, keyed by the string `person:<user_id>` - notes
          every agent wrote about them, in every organization, which a deleted
          account left behind entirely;
        - `channel_identities`, whose key is `SET NULL` - so the row survives
          holding a Slack user id, a username and a display name about somebody
          whose account is gone, linked to nobody;
        - `agent_workspaces` with `scope='user'`, whose `owner_ref` is a string
          for the same reason `owner_key` is - a workspace can belong to a
          conversation, an agent or a person - so no cascade follows it, and a
          state-backed one holds the person's files themselves.
        - `knowledge_searches` of the runs they started, whose
          `agent_runs.user_id` is `SET NULL` and whose project chat outlives
          them, so the query an agent phrased from their question would too.
        - text copied out of their conversations: dataset cases taken from
          them, in every revision, are anonymised, and what eval runs recorded
          while answering those cases goes; a case that kept their comment on
          somebody else's answer loses only the comment. The authoring
          assistant's quotes of them go from its proposals and reports, and a
          knowledge-gap topic holding one of their searches loses its draft.
          Draft overlays an eval arm will keep once knowledge drafts can be
          tested (#2391) belong to this list too.

        Called from `UserService.delete`, inside the same transaction, so a
        deletion that fails afterwards takes this with it.

        **Serialized against a concurrent memory write.** `owner_key` is a
        string with no foreign key, so nothing in the database stops a run
        writing a note about this person while the purge is reading the table -
        and a write that commits afterwards recreates exactly what was removed.
        Both sides take `PERSONAL_DATA_PER_USER`, so they queue, and the write
        that gets the lock second finds no account to write about.
        """
        # Held before the reads below, and released by this transaction's own
        # commit. A memory write for the same person takes it too, so the two
        # cannot interleave into a note that survives the account it is about.
        await hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, user_id)
        comments = _as_stored(await personal_data_repo.comments_of(self.db, user_id))
        # Before the unlink below, which clears the links these are found by.
        anonymised = await personal_data_repo.anonymise_dataset_cases_of(
            self.db, user_id, placeholder=ANONYMISED_CASE_INPUT, at=datetime.now(UTC)
        )
        scrubbed = await personal_data_repo.scrub_history_turns_of(
            self.db, user_id, placeholder=ANONYMISED_CASE_INPUT
        )
        case_copies = await personal_data_repo.purge_case_copies(self.db, [*anonymised, *scrubbed])
        search_winners = await personal_data_repo.clear_agent_search_winners(
            self.db, [*anonymised, *scrubbed]
        )
        search_variants = await personal_data_repo.clear_search_variant_text(
            self.db, [*anonymised, *scrubbed]
        )
        search_winners += await personal_data_repo.clear_skill_search_winners(
            self.db, [*anonymised, *scrubbed]
        )
        attempt_notes = await personal_data_repo.clear_attempt_notes_of(self.db, user_id)
        case_notes = await personal_data_repo.clear_case_notes_of(
            self.db, user_id, comments=comments
        )
        dataset_cases = await personal_data_repo.unlink_dataset_cases_of(self.db, user_id)
        evidence_quotes = await personal_data_repo.purge_evidence_of(
            self.db, user_id, comments=comments
        )
        # Before the searches go, since a topic is found through its members.
        gap_drafts = await personal_data_repo.clear_gap_drafts_of(self.db, user_id)
        from app.services.tasks import TaskService

        await TaskService(self.db).purge_scope("private", user_id)
        await personal_data_repo.purge_routine_authority(self.db, user_id)
        notes = await personal_data_repo.purge_memory_about(self.db, person_owner_key(user_id))
        await personal_data_repo.forget_all_system_runs_of(self.db, user_id)
        from app.services.sandbox_workspace import SandboxWorkspaceService

        await SandboxWorkspaceService(self.db).purge_personal_coding(user_id=user_id)
        workspaces = await personal_data_repo.purge_workspaces_of(
            self.db, person_owner_key(user_id)
        )
        searches = await personal_data_repo.purge_knowledge_searches_of(self.db, user_id)
        gap_reasons = await personal_data_repo.clear_gap_reasons_of(self.db, user_id)
        scored_answers = await personal_data_repo.purge_scored_answers_of(self.db, user_id)
        case_proposals = await personal_data_repo.delete_case_proposals_of(self.db, user_id)
        table_authorship = await personal_data_repo.forget_table_authorship_of(self.db, user_id)
        # Last: which runs answered them through a chat account is read through the link.
        identities = await personal_data_repo.purge_identities_of(self.db, user_id)
        purged = PersonalDataPurge(
            memory_notes=notes,
            channel_identities=identities,
            workspaces=workspaces,
            dataset_cases=dataset_cases,
            anonymised_cases=len(anonymised),
            case_copies=case_copies,
            search_variants=search_variants,
            search_winners=search_winners,
            attempt_notes=attempt_notes,
            history_turns=len(scrubbed),
            case_notes=case_notes,
            evidence_quotes=evidence_quotes,
            gap_drafts=gap_drafts,
            knowledge_searches=searches,
            knowledge_gap_reasons=gap_reasons,
            scored_answers=scored_answers,
            case_proposals=case_proposals,
            table_authorship=table_authorship,
        )
        if any(purged.model_dump().values()):
            logger.info(
                "personal_data_purged", extra={"user_id": str(user_id), **purged.model_dump()}
            )
        return purged


def _as_stored(comments: dict[UUID, list[str]]) -> dict[UUID, list[str]]:
    """Each comment as written and as a case stored it, credentials redacted."""
    return {
        run_id: [*said, *(redact_credentials(comment)[0] or comment for comment in said)]
        for run_id, said in comments.items()
    }
