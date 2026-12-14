"""Every row this deployment holds *about one person*, for export and for erasure.

GDPR art. 15 asks what you hold about somebody and art. 17 asks you to remove it,
and both questions are answered from one place on purpose: an inventory that
lists a table for the export and forgets it for the deletion is worse than no
inventory, because it reads as complete (#1421).

What belongs here is the rows whose *subject* is the person. A row they merely
created - an agent, a knowledge base, a secret - belongs to the organization and
is handled by `UserService._release_owned_rows`, which hands it on rather than
removing it: deleting a colleague's account must not delete the agent the team
runs on. `docs/security.md` has the table, with the reason for each.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from itertools import batched
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    Table,
    Text,
    and_,
    cast,
    exists,
    func,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy import case as sa_case
from sqlalchemy import delete as sa_delete
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.memory_keys import person_owner_key
from app.db.locks import LockScope, try_hold_subject
from app.db.models.agent_run import AgentRun, ToolApproval
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.api_key import ApiKey
from app.db.models.authoring import (
    AuthoringRequest,
    BatchStatus,
    SpecProposalBatch,
    SpecProposalHunk,
)
from app.db.models.background_job import BackgroundJob
from app.db.models.browser_sign_in import BrowserSignIn
from app.db.models.case_generation import CaseProposal
from app.db.models.case_key_draft import CaseKeyDraft
from app.db.models.case_score import CaseScore
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.chat_file import ChatFile
from app.db.models.chatgpt_registration import ChatGPTRegistration
from app.db.models.coding_account import CodingAccount
from app.db.models.coding_task_change import CodingTaskChange
from app.db.models.context_proposal import ContextProposal
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.dashboard_layout import DashboardLayout
from app.db.models.dataset import DatasetCase
from app.db.models.eval_run import EvalRun, EvalRunArm, EvalRunCase
from app.db.models.improvement import (
    ImprovementIteration,
    ImprovementRun,
    ImprovementSearchVariant,
    ImprovementStatus,
    StopReason,
)
from app.db.models.intercepted_tool_call import InterceptedToolCall
from app.db.models.knowledge_gap import (
    DraftAuthor,
    GapSignal,
    KnowledgeGapClassification,
    KnowledgeGapEvalClassification,
    KnowledgeGapMember,
    KnowledgeGapTopic,
    KnowledgeSearch,
)
from app.db.models.mcp_connection import McpConnection
from app.db.models.meeting import (
    Meeting,
    MeetingAttachment,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingParticipant,
    MeetingShare,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
)
from app.db.models.memory import AgentMemoryFile
from app.db.models.memory_claim import MemoryClaim
from app.db.models.message_rating import MessageRating
from app.db.models.notification import Notification
from app.db.models.notification_preference import NotificationChannelPreference
from app.db.models.notification_route import NotificationRoute
from app.db.models.oauth import OAuthGrant
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.outcome import Outcome
from app.db.models.personal_context import PersonalContextCache
from app.db.models.personal_model_generation import PersonalModelGeneration
from app.db.models.personal_model_key import PersonalModelKey
from app.db.models.project_tracking import ProjectTracking
from app.db.models.record_comment import RecordComment
from app.db.models.routine_delivery import RoutineDelivery
from app.db.models.routine_device_wait import RoutineDeviceWait
from app.db.models.routine_health import RoutineHealthObservation
from app.db.models.run_manifest import RunManifest
from app.db.models.run_outcome import RunOutcomeReport
from app.db.models.session import Session
from app.db.models.skill_check import SkillCheck
from app.db.models.skill_improvement import SkillImprovementIteration, SkillImprovementRun
from app.db.models.skill_proposal import SkillProposal
from app.db.models.suggestion import Suggestion, SuggestionKind
from app.db.models.system_agent_profile import SYSTEM_ROLES
from app.db.models.task_board import TaskBoard
from app.db.models.telephony import PhoneCall, PhoneContact
from app.db.models.user import User
from app.db.models.user_slash_command import UserSlashCommand
from app.db.models.virtual_table import (
    VirtualTable,
    VirtualTableRecord,
    VirtualTableRecordHistory,
    VirtualTableSchemaVersion,
)
from app.db.models.watch import Watch
from app.repositories import memory_claim as memory_claim_repo
from app.repositories import run_outcome as run_outcome_repo


async def conversations_of(db: AsyncSession, user_id: UUID) -> list[Conversation]:
    """The threads this person started, and the project chats they typed in, newest first.

    A project's chat is several people's, so whoever started it is not the only
    one with turns there: typing in one makes it part of this person's export
    whether or not they began it.
    """
    typed_in = (
        select(Message.id)
        .where(Message.conversation_id == Conversation.id, Message.author_user_id == user_id)
        .correlate(Conversation)
        .exists()
    )
    result = await db.execute(
        select(Conversation)
        .where(
            or_(
                Conversation.user_id == user_id,
                and_(Conversation.project_id.is_not(None), typed_in),
            )
        )
        .order_by(Conversation.created_at.desc())
    )
    return list(result.scalars().all())


async def messages_in(
    db: AsyncSession, conversation_ids: list[UUID], *, user_id: UUID
) -> list[Message]:
    """This person's turns of those threads, in the order they happened.

    Outside a project, every turn: a thread's answers are part of what the
    person is asking to see, and a transcript with every second turn removed
    answers nothing. In a project's chat the other members' turns are theirs,
    not this person's, so it holds what this person typed and the turns that
    answered it - everything after one of their turns up to somebody else's.
    """
    if not conversation_ids:
        return []
    result = await db.execute(
        select(Message, Conversation.project_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.conversation_id.in_(conversation_ids))
        .order_by(Message.conversation_id, Message.ordinal)
    )
    kept: list[Message] = []
    thread: UUID | None = None
    theirs = False
    for message, project_id in result.all():
        if message.conversation_id != thread:
            thread, theirs = message.conversation_id, False
        if project_id is None:
            kept.append(message)
            continue
        if message.role == "user":
            theirs = message.author_user_id == user_id
        if theirs:
            kept.append(message)
    return kept


async def tool_calls_in(db: AsyncSession, message_ids: list[UUID]) -> list[ToolCall]:
    """What the agent did on their behalf, with the arguments and the answer.

    A tool call holds what was sent out to answer them and what came back - an
    address looked up, a document retrieved, a row read - which is theirs as
    much as the turn that caused it. The transcript without it says an agent did
    something and not what.
    """
    if not message_ids:
        return []
    result = await db.execute(
        select(ToolCall)
        .where(ToolCall.message_id.in_(message_ids))
        .order_by(ToolCall.message_id, ToolCall.started_at)
    )
    return list(result.scalars().all())


async def memberships_of(db: AsyncSession, user_id: UUID) -> list[dict[str, Any]]:
    """Which organizations they belong to, and as what.

    A row referencing the person directly, and one they cannot see anywhere else
    in an export: `admin_detail` already shows it to an administrator, so
    leaving it out made "everything about you" untrue in the one place a reader
    could check.
    """
    result = await db.execute(
        select(
            OrganizationMember.id,
            Organization.name,
            OrganizationMember.role,
            OrganizationMember.joined_at,
            OrganizationMember.personal_starters,
            OrganizationMember.personal_starters_at,
        )
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.name)
    )
    # The first messages written for them there (#2301) are part of it: their
    # own requests, read back to them, and kept per organization.
    return [
        {
            "id": str(row_id),
            "organization": name,
            "role": role,
            "joined_at": joined_at,
            "personal_starters": starters,
            "personal_starters_at": starters_at,
        }
        for row_id, name, role, joined_at, starters, starters_at in result.all()
    ]


async def organizations_for_memberships(
    db: AsyncSession, membership_ids: list[UUID]
) -> dict[UUID, UUID]:
    """Provenance of memberships whose selected export rows contain starter text."""
    result: dict[UUID, UUID] = {}
    for batch in batched(membership_ids, 1000, strict=False):
        rows = await db.execute(
            select(OrganizationMember.id, OrganizationMember.organization_id).where(
                OrganizationMember.id.in_(batch)
            )
        )
        for membership_id, organization_id in rows.all():
            result[membership_id] = organization_id
    return result


async def organizations_for_messages(db: AsyncSession, message_ids: list[UUID]) -> dict[UUID, UUID]:
    """Provenance of exactly the messages represented by exported ratings."""
    result: dict[UUID, UUID] = {}
    for batch in batched(message_ids, 1000, strict=False):
        rows = await db.execute(
            select(Message.id, Conversation.organization_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.id.in_(batch))
        )
        for message_id, organization_id in rows.all():
            result[message_id] = organization_id
    return result


async def organizations_for_task_tables(
    db: AsyncSession, table_ids: list[UUID]
) -> dict[UUID, UUID]:
    """Provenance of the exact tables whose schema history is being exported."""
    result: dict[UUID, UUID] = {}
    for batch in batched(table_ids, 1000, strict=False):
        rows = await db.execute(
            select(VirtualTable.id, VirtualTable.organization_id).where(VirtualTable.id.in_(batch))
        )
        for table_id, organization_id in rows.all():
            result[table_id] = organization_id
    return result


async def ratings_of(db: AsyncSession, user_id: UUID) -> list[MessageRating]:
    """What they marked as good or bad, which is an opinion they expressed."""
    result = await db.execute(
        select(MessageRating)
        .where(
            or_(
                MessageRating.user_id == user_id,
                MessageRating.channel_identity_id.in_(
                    select(ChannelIdentity.id).where(ChannelIdentity.user_id == user_id)
                ),
            )
        )
        .order_by(MessageRating.created_at.desc())
    )
    return list(result.scalars().all())


async def verdicts_of(db: AsyncSession, user_id: UUID) -> list[CaseScore]:
    """Eval scores they decided, whose verdict and note are an opinion they expressed."""
    result = await db.execute(
        select(CaseScore)
        .where(CaseScore.reviewed_by_user_id == user_id)
        .order_by(CaseScore.reviewed_at.desc())
    )
    return list(result.scalars().all())


async def scored_answers_of(db: AsyncSession, user_id: UUID) -> list[CaseScore]:
    """Eval scores of runs they started, each holding a copy of the answer it scored."""
    result = await db.execute(
        select(CaseScore)
        .where(CaseScore.answer.is_not(None), CaseScore.run_id.in_(_runs_they_asked(user_id)))
        .order_by(CaseScore.created_at.desc())
    )
    return list(result.scalars().all())


async def sessions_of(db: AsyncSession, user_id: UUID) -> list[Session]:
    """Where and when they signed in. Never the credential - the row holds a hash."""
    result = await db.execute(
        select(Session).where(Session.user_id == user_id).order_by(Session.created_at.desc())
    )
    return list(result.scalars().all())


async def runs_started_by(db: AsyncSession, user_id: UUID) -> list[AgentRun]:
    """Runs they started, for what each cost and which agent answered.

    Not the runs that carry their id only as the publisher standing in for
    somebody else - a widget visitor, an unlinked channel sender: those were
    started by another person, and listing them made the publisher's export
    an account of strangers' activity (#2235). And the runs a chat account of
    theirs started before they linked it: linking is what attributes those
    runs to them, after the fact, whoever they ran as at the time.
    """
    linked = select(ChannelIdentity.id).where(ChannelIdentity.user_id == user_id)
    result = await db.execute(
        select(AgentRun)
        .where(
            or_(
                and_(
                    AgentRun.user_id == user_id,
                    AgentRun.initiated_by_publisher_fallback.is_(False),
                ),
                AgentRun.channel_identity_id.in_(linked),
            )
        )
        .order_by(AgentRun.created_at.desc())
    )
    return list(result.scalars().all())


def _proposals_drafted_from(user_id: UUID) -> ColumnElement[bool]:
    """A proposal drafted from this person: from a question they typed, a thread of
    their own outside any project, or a run they started.

    A project's chat is continued by its members, so its starter does not own the
    turns in it: a proposal drafted from a teammate's question there is the
    teammate's, and reaches the starter's export only through what they typed or
    ran themselves - never after their access to the project is gone.
    """
    return or_(
        CaseProposal.source_message_id.in_(
            select(Message.id).where(Message.author_user_id == user_id)
        ),
        CaseProposal.source_conversation_id.in_(
            select(Conversation.id).where(
                Conversation.user_id == user_id, Conversation.project_id.is_(None)
            )
        ),
        CaseProposal.source_run_id.in_(_runs_they_asked(user_id)),
    )


async def case_proposals_from(db: AsyncSession, user_id: UUID) -> list[CaseProposal]:
    """Drafted dataset cases taken from their questions, conversations or runs, still waiting.

    Unscoped by organization on purpose, like every read of an export: it is
    about one person, in every organization they were in.
    """
    result = await db.execute(
        select(CaseProposal)
        .where(_proposals_drafted_from(user_id))
        .order_by(CaseProposal.created_at.desc(), CaseProposal.id)
    )
    return list(result.scalars().all())


def _their_searches(user_id: UUID) -> ColumnElement[bool]:
    """Searches of runs that answered them, a chat account of theirs included.

    By the run, never the conversation: a project chat is continued by other
    members, whose questions are in it too.
    """
    return KnowledgeSearch.run_id.in_(_runs_they_asked(user_id))


async def knowledge_searches_of(db: AsyncSession, user_id: UUID) -> list[KnowledgeSearch]:
    """What agents searched their knowledge bases for while answering them.

    Unscoped by organization on purpose, like the rest of an export: it answers
    for one person in every organization they were in.
    """
    result = await db.execute(
        select(KnowledgeSearch)
        .where(_their_searches(user_id))
        .order_by(KnowledgeSearch.created_at.desc())
    )
    return list(result.scalars().all())


async def purge_knowledge_searches_of(db: AsyncSession, user_id: UUID) -> int:
    """Remove the searches made while answering this person, in every organization.

    Unscoped by organization on purpose: an erasure is about one person. A
    search goes with its run or its conversation, and neither goes with the
    account: `agent_runs.user_id` is `SET NULL` because the run is the
    organization's record of what it spent, and a project chat is kept for the
    team.

    Returns:
        How many searches were removed.
    """
    result = await db.execute(sa_delete(KnowledgeSearch).where(_their_searches(user_id)))
    await db.flush()
    # `execute` is typed to return `Result`, which has no `rowcount`; a DML
    # statement actually returns a `CursorResult`, which does (see `resource_grant`).
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def clear_gap_reasons_of(db: AsyncSession, user_id: UUID) -> int:
    """Clear the knowledge gap classifier's reasons on the answers given to this person.

    A reason is a model's sentence about somebody's question and the answer it
    got. Unscoped by organization, as an erasure is: the verdict stays, so the
    answer is not paid for twice, and its words about them go. The answer
    itself survives the account in a project chat kept for the team.

    Returns:
        How many reasons were cleared.
    """
    answered = select(Message.id).where(Message.run_id.in_(_runs_they_asked(user_id)))
    result = await db.execute(
        update(KnowledgeGapClassification)
        .where(
            KnowledgeGapClassification.message_id.in_(answered),
            KnowledgeGapClassification.reason.is_not(None),
        )
        .values(reason=None)
    )
    await db.flush()
    # `execute` is typed to return `Result`, which has no `rowcount`; a DML
    # statement actually returns a `CursorResult`, which does (see `resource_grant`).
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def memory_about(db: AsyncSession, owner_key: str) -> list[AgentMemoryFile]:
    """What every agent in every organization has written down about them."""
    result = await db.execute(
        select(AgentMemoryFile)
        .where(AgentMemoryFile.owner_key == owner_key)
        .order_by(AgentMemoryFile.updated_at.desc())
    )
    return list(result.scalars().all())


async def claims_about(db: AsyncSession, owner_key: str) -> list[MemoryClaim]:
    """Every claim recorded about them, in every organization, whatever its status.

    The history is part of what is held about a person: a claim that was corrected still
    says what was once recorded, and it is erased with the rest.
    """
    result = await db.execute(
        select(MemoryClaim)
        .where(MemoryClaim.scope_key == owner_key)
        .order_by(MemoryClaim.observed_at.desc())
    )
    return list(result.scalars().all())


async def identities_of(db: AsyncSession, user_id: UUID) -> list[ChannelIdentity]:
    """Their Slack, Telegram, Mattermost, Teams, Discord and WhatsApp accounts, as this deployment knows them."""
    result = await db.execute(select(ChannelIdentity).where(ChannelIdentity.user_id == user_id))
    return list(result.scalars().all())


async def slash_commands_of(db: AsyncSession, user_id: UUID) -> list[UserSlashCommand]:
    result = await db.execute(select(UserSlashCommand).where(UserSlashCommand.user_id == user_id))
    return list(result.scalars().all())


async def dashboard_layouts_of(db: AsyncSession, user_id: UUID) -> list[DashboardLayout]:
    result = await db.execute(select(DashboardLayout).where(DashboardLayout.user_id == user_id))
    return list(result.scalars().all())


async def browser_sign_ins_of(db: AsyncSession, user_id: UUID) -> list[BrowserSignIn]:
    """The sites they kept a browser sign-in to, in every organization."""
    result = await db.execute(select(BrowserSignIn).where(BrowserSignIn.user_id == user_id))
    return list(result.scalars().all())


async def api_keys_of(db: AsyncSession, user_id: UUID) -> list[ApiKey]:
    """The keys they issued, revoked ones included.

    Not the platform's own short-lived keys for the in-app assistant, nor the
    access tokens an OAuth client was handed: both are credentials minted per
    run or per refresh, and the grant behind the second is exported on its own.
    """
    result = await db.execute(
        select(ApiKey).where(
            ApiKey.user_id == user_id,
            ApiKey.internal.is_(False),
            ApiKey.oauth_grant_id.is_(None),
        )
    )
    return list(result.scalars().all())


async def oauth_grants_of(db: AsyncSession, user_id: UUID) -> list[OAuthGrant]:
    """Every consent they gave a client, revoked ones included."""
    result = await db.execute(select(OAuthGrant).where(OAuthGrant.user_id == user_id))
    return list(result.scalars().all())


async def suggestions_for(db: AsyncSession, user_id: UUID) -> list[Suggestion]:
    """Every proposal the platform made them, dismissed ones included (#2301).

    Drawn from their own requests and kept after a "Not now" so the same one is
    not made twice - held about them either way.
    """
    result = await db.execute(select(Suggestion).where(Suggestion.user_id == user_id))
    return list(result.scalars().all())


async def watches_of(db: AsyncSession, user_id: UUID) -> list[Watch]:
    """What they asked the platform to watch in their connections, in their own words (#2301)."""
    result = await db.execute(select(Watch).where(Watch.user_id == user_id))
    return list(result.scalars().all())


async def notifications_of(db: AsyncSession, user_id: UUID) -> list[Notification]:
    """Every notification addressed to them, whether the inbox still shows it.

    A row hidden by a channel opt-out (`in_app_visible=false`) is still a row
    this deployment holds about them, and an art. 15 answer that returned only
    what the bell happens to render would be a partial answer that does not
    say so.
    """
    result = await db.execute(
        select(Notification)
        .where(Notification.recipient_user_id == user_id)
        .order_by(Notification.created_at.desc())
    )
    return list(result.scalars().all())


async def notification_preferences_of(
    db: AsyncSession, user_id: UUID
) -> list[NotificationChannelPreference]:
    result = await db.execute(
        select(NotificationChannelPreference).where(
            NotificationChannelPreference.user_id == user_id
        )
    )
    return list(result.scalars().all())


async def notification_routes_of(db: AsyncSession, user_id: UUID) -> list[NotificationRoute]:
    result = await db.execute(select(NotificationRoute).where(NotificationRoute.user_id == user_id))
    return list(result.scalars().all())


async def purge_memory_about(db: AsyncSession, owner_key: str) -> int:
    """Delete what every agent remembers about them, in every organization.

    **Not reached by any cascade, and that is the gap this closes.**
    `agent_memory_files.owner_key` is a string - `person:<user_id>` - with no
    foreign key to `users`, so deleting the row the key names left every note
    behind: personal data about somebody who has asked to be forgotten, keyed
    by an id that no longer resolves to anybody.

    Organization-wide rather than per organization, because the account is
    going: `MemoryService.forget_person` is the scoped version, for a person who
    is still a member somewhere else.

    Returns:
        How many notes were removed, for the audit entry.
    """
    result = await db.execute(
        sa_delete(AgentMemoryFile).where(AgentMemoryFile.owner_key == owner_key)
    )
    await db.flush()
    # The ledger is the same personal data in another table, and so are the copies
    # somebody shared out of it (`derived_from`), which do not outlive their source.
    claims = await memory_claim_repo.delete_everywhere_about(db, scope_key=owner_key)
    return (result.rowcount or 0) + claims  # ty: ignore[missing-attribute]


async def purge_identities_of(db: AsyncSession, user_id: UUID) -> int:
    """Delete their platform identities rather than unlinking them.

    The foreign key is `SET NULL`, which leaves the row: a Slack user id, a
    username and a display name, about a person whose account is gone, linked to
    nobody and reachable by nothing. That is personal data retained for no
    purpose, which is the one thing art. 17 is unambiguous about.

    Returns:
        How many identities were removed, for the audit entry.
    """
    # Durable ingress retains the native author, not a publisher fallback user.
    # Clear it while the personal link can still resolve that native identity.
    authored = exists(
        select(ChannelIdentity.id).where(
            ChannelIdentity.user_id == user_id,
            ChannelIdentity.platform == BackgroundJob.payload["platform"].astext,
            ChannelIdentity.platform_user_id == BackgroundJob.payload["platform_user_id"].astext,
            ChannelIdentity.server_url
            == func.coalesce(BackgroundJob.payload["server_url"].astext, ""),
        )
    )
    own_run = BackgroundJob.payload["run_id"].astext.in_(
        select(cast(AgentRun.id, Text)).where(AgentRun.id.in_(_runs_they_asked(user_id)))
    )
    await db.execute(
        sa_delete(BackgroundJob).where(
            or_(
                and_(
                    BackgroundJob.kind.in_(
                        (
                            "process-channel-message",
                            "process-channel-control",
                            "process-channel-press",
                        )
                    ),
                    authored,
                ),
                and_(BackgroundJob.kind == "deliver-channel-reply", own_run),
            )
        )
    )
    result = await db.execute(sa_delete(ChannelIdentity).where(ChannelIdentity.user_id == user_id))
    await db.flush()
    return result.rowcount or 0  # ty: ignore[missing-attribute]


_NO_SOURCE: dict[str, None] = {
    "source_run_id": None,
    "source_conversation_id": None,
    "source_message_id": None,
}


async def unlink_dataset_cases_from_conversation(
    db: AsyncSession, conversation_id: UUID, *, organization_id: UUID
) -> int:
    """Cut every dataset case taken from this conversation loose from it, and drop its drafts.

    A case keeps the question and answer it copied, which is the point of
    taking one, but not where they came from: the run outlives a deleted
    conversation, and a link to it would still lead back to who asked. A
    generated draft nobody has accepted yet is not kept at all - nobody chose
    to keep it, and its source is going. Run *before* the conversation goes,
    while `source_conversation_id` still names it.

    Returns:
        How many case revisions were unlinked.
    """
    await db.execute(
        sa_delete(CaseProposal).where(
            CaseProposal.source_conversation_id == conversation_id,
            CaseProposal.organization_id == organization_id,
        )
    )
    result = await db.execute(
        update(DatasetCase)
        .where(
            DatasetCase.source_conversation_id == conversation_id,
            DatasetCase.organization_id == organization_id,
        )
        .values(**_NO_SOURCE)
    )
    await db.flush()
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def unlink_dataset_cases_of(db: AsyncSession, user_id: UUID) -> int:
    """Cut every dataset case taken from this person's conversations or runs loose.

    Unscoped by organization on purpose: an erasure is about one person, in
    every organization they were in. The case text stays - it was copied to
    outlive the transcript - and whatever personal data somebody typed into it
    stays with it; what goes is every link from the case back to the person.

    Returns:
        How many case revisions were unlinked.
    """
    result = await db.execute(
        update(DatasetCase)
        .where(
            or_(
                DatasetCase.source_conversation_id.in_(
                    select(Conversation.id).where(Conversation.user_id == user_id)
                ),
                DatasetCase.source_run_id.in_(
                    select(AgentRun.id).where(AgentRun.user_id == user_id)
                ),
            )
        )
        .values(**_NO_SOURCE)
    )
    await db.flush()
    return result.rowcount or 0  # ty: ignore[missing-attribute]


FORMER_MEMBER_SOURCE: dict[str, str | bool | None] = {
    "kind": "user",
    "id": None,
    "name": "Former member",
    "slug": None,
    "has_avatar": False,
    "avatar_color": None,
}
"""What a table write or comment of a deleted account says wrote it."""

_NOT_THIS_PERSON = "$[*] ? (@.id != $person)"


async def forget_table_authorship_of(db: AsyncSession, user_id: UUID) -> int:
    """Stop naming this person as who wrote a record, a change or a comment, in every organization.

    Records, their history and comments keep the person's name in the source that
    wrote them, which no foreign key clears. Each becomes a former member's, and a
    comment stops listing them among the people it named. What they wrote stays:
    it is the organization's record of its own work.

    Returns:
        How many rows stopped naming them.
    """
    person = {"kind": "user", "id": str(user_id)}
    forgotten = 0
    for statement in (
        update(VirtualTableRecord)
        .where(VirtualTableRecord.created_source.contains(person))
        .values(created_source=FORMER_MEMBER_SOURCE),
        update(VirtualTableRecord)
        .where(VirtualTableRecord.updated_source.contains(person))
        .values(updated_source=FORMER_MEMBER_SOURCE),
        update(VirtualTableRecordHistory)
        .where(VirtualTableRecordHistory.source.contains(person))
        .values(source=FORMER_MEMBER_SOURCE),
        update(RecordComment)
        .where(RecordComment.source.contains(person))
        .values(source=FORMER_MEMBER_SOURCE),
    ):
        result = await db.execute(statement.execution_options(synchronize_session=False))
        forgotten += result.rowcount or 0  # ty: ignore[missing-attribute]
    named = await db.execute(
        update(RecordComment)
        .where(RecordComment.mentions.contains([{"id": str(user_id)}]))
        .values(
            mentions=func.jsonb_path_query_array(
                RecordComment.mentions,
                cast(_NOT_THIS_PERSON, JSONPATH),
                func.jsonb_build_object("person", str(user_id)),
            )
        )
        .execution_options(synchronize_session=False)
    )
    await db.flush()
    return forgotten + (named.rowcount or 0)  # ty: ignore[missing-attribute]


async def delete_case_proposals_of(db: AsyncSession, user_id: UUID) -> int:
    """Delete every proposed case drafted from this person's questions, conversations or runs.

    Unscoped by organization on purpose, like :func:`unlink_dataset_cases_of`:
    an erasure is about one person, in every organization they were in.

    Returns:
        How many proposals were deleted.
    """
    result = await db.execute(sa_delete(CaseProposal).where(_proposals_drafted_from(user_id)))
    await db.flush()
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def purge_scored_answers_of(db: AsyncSession, user_id: UUID) -> int:
    """Clear the answer copied into every eval score of a run this person started.

    Unscoped by organization, as every erasure is. The score stays - what the
    scorers and a reviewer concluded is the organization's - and its run link
    already goes when the run does; the copy of the answer goes now, with every
    result's reason, quotes and what the judge said, which can repeat it.

    Returns:
        How many scores lost their answer.
    """
    result = await db.execute(
        select(CaseScore).where(
            CaseScore.answer.is_not(None), CaseScore.run_id.in_(_runs_they_asked(user_id))
        )
    )
    scores = list(result.scalars().all())
    for score in scores:
        forget_answer(score)
    await db.flush()
    return len(scores)


def forget_answer(score: CaseScore) -> None:
    """Drop the answer a score copied, and every part of its results that can repeat it."""
    score.answer = None
    score.results = [
        {**result, "reason": "", "unverified_quotes": [], "judge_said": None}
        for result in score.results
    ]


def _their_own_threads(user_id: UUID) -> Select[UUID]:
    """Their console and API conversations outside any project, whose turns are theirs alone.

    Not a channel thread, which belongs to whoever spoke first and holds
    everyone else who spoke in it: a turn there carries the speaker's identity.
    """
    spoken_in_a_channel = (
        select(Message.id)
        .where(Message.conversation_id == Conversation.id, Message.channel_identity_id.is_not(None))
        .exists()
    )
    return select(Conversation.id).where(
        Conversation.user_id == user_id,
        Conversation.project_id.is_(None),
        ~spoken_in_a_channel,
    )


def _runs_they_asked(user_id: UUID) -> Select[UUID]:
    """Runs answering a question of theirs: started by them, or by a chat account of theirs.

    Read before :func:`purge_identities_of` unlinks those accounts, as
    :func:`runs_started_by` reads them for the export.
    """
    linked = select(ChannelIdentity.id).where(ChannelIdentity.user_id == user_id)
    return select(AgentRun.id).where(
        or_(
            and_(
                AgentRun.user_id == user_id,
                AgentRun.initiated_by_publisher_fallback.is_(False),
            ),
            AgentRun.channel_identity_id.in_(linked),
        )
    )


def _their_turns(user_id: UUID) -> ColumnElement[bool]:
    linked = select(ChannelIdentity.id).where(ChannelIdentity.user_id == user_id)
    return or_(Message.author_user_id == user_id, Message.channel_identity_id.in_(linked))


_NOT_KEYS = '$[*] ? (!exists(@.type ? (@ == "keys")))'
"""Every check but a `keys` one, in order; `exists` keeps a check with no type."""


async def anonymise_dataset_cases_of(
    db: AsyncSession, user_id: UUID, *, placeholder: str, at: datetime
) -> list[UUID]:
    """Replace the text of every case revision taken from this person, in every version.

    A case whose question they asked holds it, the turns before it and the
    answer they got, so all of it goes:
    the input becomes `placeholder`, and the history, both answers and the note -
    the comment a down-rating left - are emptied. The case keeps its id, its
    place, its expected tool calls and its checks, which are the curator's,
    except a `keys` check: its values were drawn from the reference answer that
    goes, and so were the keys drafted from it, which go too. It is marked
    anonymised, so its curator can rewrite it or remove it.

    Revisions are immutable everywhere else; an erasure is the exception, and
    reaches the revisions only earlier versions still hold. Unscoped by
    organization, as every erasure is. Found by `asked_by_user_id`, which the
    case keeps after its conversation and run are gone; a case with no asker
    recorded is found by the links :func:`unlink_dataset_cases_of` clears, so
    this runs first. A revision already anonymised is skipped.

    Returns:
        The revisions anonymised, whose copies in eval results go next.
    """
    result = await db.execute(
        update(DatasetCase)
        .where(
            or_(
                DatasetCase.asked_by_user_id == user_id,
                and_(
                    DatasetCase.asked_by_user_id.is_(None),
                    or_(
                        DatasetCase.source_conversation_id.in_(_their_own_threads(user_id)),
                        DatasetCase.source_run_id.in_(_runs_they_asked(user_id)),
                    ),
                ),
            ),
            DatasetCase.anonymised_at.is_(None),
        )
        .values(
            input=placeholder,
            history=[],
            reference_answer=None,
            counter_example=None,
            checks=func.jsonb_path_query_array(DatasetCase.checks, cast(_NOT_KEYS, JSONPATH)),
            note=None,
            history_author_ids=[],
            noted_by_user_id=None,
            anonymised_at=at,
        )
        .returning(DatasetCase.id)
    )
    revisions = list(result.scalars().all())
    if revisions:
        drafts = await db.execute(
            sa_delete(CaseKeyDraft)
            .where(CaseKeyDraft.revision_id.in_(revisions))
            .returning(CaseKeyDraft.run_id)
        )
        await forget_runs(db, [run_id for run_id in drafts.scalars() if run_id is not None])
    await db.flush()
    return revisions


async def purge_case_copies(db: AsyncSession, revision_ids: list[UUID]) -> int:
    """Clear what eval runs recorded while answering these case revisions.

    An agent asked an anonymised question answers about it, and its calls carry
    the question's details as arguments, so the answer and calls of every
    attempt go, and every score's copy of the answer with the parts of its
    results that can repeat it - and, through :func:`forget_runs`, what the
    agent's and the judge's runs kept of the question. A knowledge gap read from
    an answer holds the question, and its verdict a model's words on the answer,
    so both go too. The outcome stays: whether the case passed is the organization's.

    Returns:
        How many attempts and scores were cleared.
    """
    if not revision_ids:
        return 0
    answered = await db.execute(
        select(EvalRunCase.agent_run_id)
        .where(EvalRunCase.case_revision_id.in_(revision_ids))
        .order_by(EvalRunCase.id)
        .with_for_update()
    )
    runs = {run_id for run_id in answered.scalars() if run_id is not None}
    await db.execute(
        sa_delete(KnowledgeSearch).where(
            KnowledgeSearch.run_id.in_(runs),
            KnowledgeSearch.message_id.is_(None),
            KnowledgeSearch.signal != GapSignal.RETRIEVAL.value,
        )
    )
    classifiers = await db.scalars(
        sa_delete(KnowledgeGapEvalClassification)
        .where(KnowledgeGapEvalClassification.run_id.in_(runs))
        .returning(KnowledgeGapEvalClassification.classifier_run_id)
    )
    runs.update(classifier for classifier in classifiers if classifier is not None)
    attempts = await db.execute(
        update(EvalRunCase)
        .where(EvalRunCase.case_revision_id.in_(revision_ids))
        .values(answer=None, calls=[])
    )
    result = await db.execute(select(CaseScore).where(CaseScore.case_revision_id.in_(revision_ids)))
    scores = list(result.scalars().all())
    for score in scores:
        runs |= judge_runs_of(score)
        forget_answer(score)
    await forget_runs(db, runs)
    await db.flush()
    return (attempts.rowcount or 0) + len(scores)  # ty: ignore[missing-attribute]


_LOCK_NOT_AVAILABLE = "55P03"

_SPEC_PARTS = frozenset({"instructions", "system_prompts", "tools", "settings", "requests"})
"""What a manifest keeps after an erasure: what the spec decided and what each request
cost, never the messages, reviews or code that carried what was asked."""


def forgotten_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """What a manifest keeps once the person it was about is erased."""
    return {key: value for key, value in payload.items() if key in _SPEC_PARTS}


def judge_runs_of(score: CaseScore) -> set[UUID]:
    """The runs a judge made to grade one score."""
    return {
        UUID(str(result["judge_run_id"])) for result in score.results if result.get("judge_run_id")
    }


async def forget_runs(db: AsyncSession, run_ids: Iterable[UUID]) -> None:
    """Drop what these runs kept of what they were asked, keeping the runs.

    A run's manifest is the request its model was handed - for an eval attempt,
    the case's question and history; for a judge, the answer too - and the
    calls an isolated run held back, or one that waited for approval, keep their
    arguments. The manifest keeps what the spec decided and what each request
    cost, and is marked trimmed; the messages go. The run row stays: what it
    cost is the organization's record.
    """
    wanted = list(set(run_ids))
    if not wanted:
        return
    manifests = await db.execute(select(RunManifest).where(RunManifest.run_id.in_(wanted)))
    for manifest in manifests.scalars():
        manifest.payload = forgotten_payload(manifest.payload)
        manifest.truncated = True
    await db.execute(
        update(InterceptedToolCall).where(InterceptedToolCall.run_id.in_(wanted)).values(args={})
    )
    await db.execute(
        update(ToolApproval).where(ToolApproval.run_id.in_(wanted)).values(tool_args={})
    )
    await db.flush()


def _system_runs_of(user_id: UUID) -> Select[UUID]:
    return select(AgentRun.id).where(
        AgentRun.user_id == user_id, AgentRun.system_role.in_(SYSTEM_ROLES)
    )


async def forget_system_runs_of(db: AsyncSession, user_id: UUID, *, organization_id: UUID) -> None:
    """Trim the manifests of the system-role runs made for this person in one organization.

    Memory maintenance and the daily briefing are attributed to the person they read
    about: a maintenance manifest keeps the transcript and the facts drawn from it, a
    briefing's the person's notes and requests - the same personal data as the notes
    and claims an erasure deletes.
    """
    await _forget_in_batches(
        db, _system_runs_of(user_id).where(AgentRun.organization_id == organization_id)
    )


BRIEFING_SUGGESTION_KINDS = (
    SuggestionKind.ROUTINE,
    SuggestionKind.AGENT,
    SuggestionKind.PROFILE,
    SuggestionKind.ROLE_PACK,
    SuggestionKind.PERSONAL,
)
"""What a daily briefing proposes, each drawn from the person's requests and notes."""


async def forget_briefings_of(db: AsyncSession, user_id: UUID, *, organization_id: UUID) -> int:
    """Remove what daily briefings kept for this person in one organization.

    The first messages written for them on their membership, and the proposals the
    briefings made, which quote their requests and what was learned about them. A
    watch's findings stay: they come from a connection, not from the person's memory.

    Returns:
        How many proposals were removed.
    """
    await db.execute(
        sql_update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
        )
        .values(personal_starters=None, personal_starters_at=None)
    )
    await db.execute(
        sa_delete(PersonalContextCache).where(
            PersonalContextCache.organization_id == organization_id,
            PersonalContextCache.user_id == user_id,
        )
    )
    removed = await db.execute(
        sa_delete(Suggestion).where(
            Suggestion.organization_id == organization_id,
            Suggestion.user_id == user_id,
            or_(
                Suggestion.kind.in_([kind.value for kind in BRIEFING_SUGGESTION_KINDS]),
                Suggestion.payload["personal_context"].as_boolean().is_(True),
            ),
        )
    )
    await db.flush()
    return int(getattr(removed, "rowcount", 0) or 0)


async def forget_all_system_runs_of(db: AsyncSession, user_id: UUID) -> None:
    """`forget_system_runs_of` in every organization, for a deleted account.

    Unscoped by organization on purpose: the account is going, so nothing it was
    told in any organization may stay in a manifest.
    """
    await _forget_in_batches(db, _system_runs_of(user_id))


_RUN_BATCH = 1000
"""Run ids per `forget_runs` call: one statement binds every id it is handed."""


async def _forget_in_batches(db: AsyncSession, runs: Select[UUID]) -> None:
    for batch in batched(await db.scalars(runs.order_by(AgentRun.id)), _RUN_BATCH, strict=False):
        await forget_runs(db, batch)


async def scrub_history_turns_of(
    db: AsyncSession, user_id: UUID, *, placeholder: str
) -> list[UUID]:
    """Replace their turns in the history of cases asked by somebody else.

    A case taken from a shared thread - a project chat, a channel - keeps the
    turns before its question, whoever wrote them. Their turn goes, and so do
    the agent's turns answering it, up to the next person's: an answer repeats
    what it was asked. Found by the author the case recorded for each turn; a
    turn with none recorded is matched against what they wrote in the thread the
    case came from, as long as that thread is there.

    Returns:
        The revisions that lost a turn, whose copies in eval results go next.
    """
    written = await db.execute(
        select(Message.conversation_id, Message.content).where(
            Message.role == "user", _their_turns(user_id)
        )
    )
    said: defaultdict[UUID, set[str]] = defaultdict(set)
    for conversation_id, content in written.tuples():
        said[conversation_id].add(_normal(content))
    result = await db.execute(
        select(DatasetCase).where(
            DatasetCase.anonymised_at.is_(None),
            or_(
                DatasetCase.history_author_ids.contains([user_id]),
                DatasetCase.source_conversation_id.in_(list(said)),
            ),
        )
    )
    scrubbed: list[UUID] = []
    for case in result.scalars().all():
        theirs = said.get(case.source_conversation_id) if case.source_conversation_id else None
        history: list[dict[str, Any]] = []
        authors: list[UUID | None] = []
        answering = False
        for turn, author in zip(case.history, case.history_author_ids, strict=True):
            if turn.get("role") == "user":
                answering = author == user_id or (
                    author is None
                    and theirs is not None
                    and _normal(str(turn.get("content", ""))) in theirs
                )
            if answering:
                history.append({**turn, "content": placeholder})
                authors.append(None)
            else:
                history.append(turn)
                authors.append(author)
        if history != case.history:
            case.history = history
            case.history_author_ids = authors
            scrubbed.append(case.id)
    await db.flush()
    return scrubbed


async def comments_of(db: AsyncSession, user_id: UUID) -> dict[UUID, list[str]]:
    """What this person wrote when rating answers, by the run that gave the answer.

    Their words reach other people's runs this way: a case keeps a rated-down
    answer's comment as its note, and the authoring assistant quotes the
    comments of the runs it reads as evidence. A `bad` outcome they reported with
    a note travels the same way, in the words those readers quote.
    """
    result = await db.execute(
        select(Message.run_id, MessageRating.comment)
        .join(MessageRating, MessageRating.message_id == Message.id)
        .where(
            MessageRating.user_id == user_id,
            Message.run_id.is_not(None),
            MessageRating.comment.is_not(None),
            MessageRating.comment != "",
        )
    )
    comments: defaultdict[UUID, list[str]] = defaultdict(list)
    for run_id, comment in result.tuples():
        assert run_id is not None and comment is not None
        comments[run_id].append(comment)
    reviewed = await db.execute(
        select(CaseScore.run_id, CaseScore.human_note).where(
            CaseScore.reviewed_by_user_id == user_id,
            CaseScore.run_id.is_not(None),
            CaseScore.human_note.is_not(None),
            CaseScore.human_note != "",
        )
    )
    for run_id, note in reviewed.tuples():
        assert run_id is not None and note is not None
        comments[run_id].append(note)
    outcomes = await db.execute(
        select(RunOutcomeReport.run_id, run_outcome_repo.bad_comment()).where(
            RunOutcomeReport.reported_by_user_id == user_id,
            RunOutcomeReport.verdict == "bad",
            RunOutcomeReport.note.is_not(None),
            RunOutcomeReport.note != "",
        )
    )
    for run_id, comment in outcomes.tuples():
        comments[run_id].append(comment)
    return dict(comments)


async def clear_search_variant_text(db: AsyncSession, revision_ids: list[UUID]) -> int:
    """Clear what Improve searches wrote over the datasets these case revisions are in.

    A search writes each variant's instructions and rationale from its dataset's
    training questions and reference answers, and records no case a variant drew
    on, so every variant of every session on a dataset that held one of these
    revisions loses its text. Its scores and counts stay, and a variant left
    without text is never adopted.

    Returns:
        How many variants were cleared.
    """
    if not revision_ids:
        return 0
    datasets = select(DatasetCase.dataset_id, DatasetCase.organization_id).where(
        DatasetCase.id.in_(revision_ids)
    )
    sessions = select(ImprovementRun.id).where(
        tuple_(ImprovementRun.dataset_id, ImprovementRun.organization_id).in_(datasets)
    )
    attempts = select(ImprovementIteration.id).where(ImprovementIteration.run_id.in_(sessions))
    skill_attempts = _skill_searches_over(revision_ids)
    result = await db.execute(
        sql_update(ImprovementSearchVariant)
        .where(
            or_(
                ImprovementSearchVariant.iteration_id.in_(attempts),
                ImprovementSearchVariant.skill_iteration_id.in_(skill_attempts),
            ),
            or_(
                ImprovementSearchVariant.instructions != "",
                ImprovementSearchVariant.rationale != "",
            ),
        )
        .values(instructions="", rationale="")
        .returning(ImprovementSearchVariant.id)
    )
    cleared = len(result.scalars().all())
    await db.flush()
    return cleared


def _skill_searches_over(revision_ids: list[UUID]) -> Select[UUID]:
    """The skill attempts whose search answered from a dataset holding one of these
    revisions: a skill search pins its dataset in the attempt's progress."""
    datasets = select(cast(DatasetCase.dataset_id, Text), DatasetCase.organization_id).where(
        DatasetCase.id.in_(revision_ids)
    )
    return select(SkillImprovementIteration.id).where(
        tuple_(
            SkillImprovementIteration.search["target"]["dataset_id"].astext,
            SkillImprovementIteration.organization_id,
        ).in_(datasets)
    )


async def clear_skill_search_winners(db: AsyncSession, revision_ids: list[UUID]) -> int:
    """Clear what a skill search adopted from the datasets these case revisions are in.

    The winner of a skill search is copied before anybody decides on it: into the
    edits of every batch the search brought to Changes - one a person replaced with
    another variant included - and into the text its checks measure. All are written
    from the dataset's training questions as the variants were, so all lose their
    text; the edits keep their place in the body and the checks their verdicts. A
    session still open goes stale, since what it would check or apply is gone.

    Returns:
        How many edits and checks were cleared.
    """
    if not revision_ids:
        return 0
    attempts = _skill_searches_over(revision_ids)
    sessions = select(SkillImprovementIteration.run_id).where(
        SkillImprovementIteration.id.in_(attempts)
    )
    # A search session's batches all come from its search: a proposal's carries its request.
    batches = select(SpecProposalBatch.id).where(
        SpecProposalBatch.skill_improvement_run_id.in_(sessions),
        SpecProposalBatch.request_id.is_(None),
    )
    hunks = await db.execute(
        sql_update(SpecProposalHunk)
        .where(
            SpecProposalHunk.batch_id.in_(batches),
            or_(
                SpecProposalHunk.new_text != "",
                SpecProposalHunk.edited_text.is_not(None),
                SpecProposalHunk.rationale != "",
            ),
        )
        .values(new_text="", edited_text=None, rationale="")
        .returning(SpecProposalHunk.id)
    )
    datasets = select(cast(DatasetCase.dataset_id, Text), DatasetCase.organization_id).where(
        DatasetCase.id.in_(revision_ids)
    )
    checks = await db.execute(
        sql_update(SkillCheck)
        .where(
            tuple_(SkillCheck.search_source["dataset_id"].astext, SkillCheck.organization_id).in_(
                datasets
            ),
            SkillCheck.candidate_content != "",
        )
        .values(candidate_content="")
        .returning(SkillCheck.id)
    )
    cleared = len(hunks.scalars().all()) + len(checks.scalars().all())
    await db.execute(
        sql_update(SkillImprovementRun)
        .where(
            SkillImprovementRun.id.in_(sessions),
            SkillImprovementRun.status.in_(_OPEN_SESSION),
        )
        .values(
            status=ImprovementStatus.STALE.value,
            stop_reason=StopReason.STALE.value,
            error=_ERASED_SEARCH,
            finished_at=func.now(),
        )
    )
    await db.flush()
    return cleared


async def clear_agent_search_winners(db: AsyncSession, revision_ids: list[UUID]) -> int:
    """Clear what an agent's Improve search adopted over the datasets these revisions are in.

    The winner of a search is copied twice before anybody decides on it: into the
    edits of every batch the search brought to Changes - one a person replaced with
    another variant included - and into the candidate specs its check ran, the runs
    attributing each edit included. Both are written from the dataset's training
    questions as the variant was, so both lose their text; an edit keeps the passage
    it replaces and its place, and the check its scores and verdict. A session still
    open goes stale, since what it would check or apply is gone. What a person
    already took into the agent's draft or a version is the agent's own and stays.

    Returns:
        How many edits and check arms were cleared.
    """
    if not revision_ids:
        return 0
    datasets = select(DatasetCase.dataset_id, DatasetCase.organization_id).where(
        DatasetCase.id.in_(revision_ids)
    )
    sessions = select(ImprovementRun.id).where(
        tuple_(ImprovementRun.dataset_id, ImprovementRun.organization_id).in_(datasets)
    )
    search_sessions = set(
        (
            await db.execute(
                select(ImprovementIteration.run_id).where(
                    ImprovementIteration.run_id.in_(sessions),
                    ImprovementIteration.search.is_not(None),
                )
            )
        ).scalars()
    )
    if not search_sessions:
        return 0
    # Match the session -> batch -> hunk order used when choosing a variant,
    # and the batch -> hunk order of a person's acceptance or Undo.
    await db.execute(
        select(ImprovementRun.id)
        .where(ImprovementRun.id.in_(search_sessions))
        .order_by(ImprovementRun.id)
        .with_for_update()
    )
    # A worker may have finished another check while the lock was awaited.
    # Read its current and historical references only after that worker commits.
    searched = (
        await db.execute(
            select(
                ImprovementIteration.eval_run_ids,
                ImprovementIteration.previous_eval_run_ids,
                ImprovementIteration.attribution_eval_run_ids,
            ).where(
                ImprovementIteration.run_id.in_(search_sessions),
                ImprovementIteration.search.is_not(None),
            )
        )
    ).all()
    checks = {
        run_id
        for row in searched
        for run_id in (
            *row.eval_run_ids,
            *row.previous_eval_run_ids,
            *(UUID(value) for value in row.attribution_eval_run_ids.values()),
        )
    }
    await db.execute(
        sql_update(ImprovementRun)
        .where(
            ImprovementRun.id.in_(search_sessions),
            ImprovementRun.status.in_(_OPEN_SESSION),
        )
        .values(
            status=ImprovementStatus.STALE.value,
            stop_reason=StopReason.STALE.value,
            error=_ERASED_SEARCH,
            finished_at=func.now(),
        )
    )
    cleared = 0
    # A batch with no request holds the winner: the search's own, or the part of it
    # split off to be checked apart. A proposal's batch carries its request.
    batches = select(SpecProposalBatch.id).where(
        SpecProposalBatch.improvement_run_id.in_(search_sessions),
        SpecProposalBatch.request_id.is_(None),
    )
    await db.execute(
        select(SpecProposalBatch.id)
        .where(SpecProposalBatch.id.in_(batches))
        .order_by(SpecProposalBatch.id)
        .with_for_update()
    )
    # Open batches can still accept or undo individual hunks even after their
    # session ends. Closing them prevents an erased replacement becoming a
    # deletion, or an erased Undo copy being treated as an accepted deletion.
    await db.execute(
        sql_update(SpecProposalBatch)
        .where(
            SpecProposalBatch.id.in_(batches),
            SpecProposalBatch.status == BatchStatus.OPEN.value,
        )
        .values(status=BatchStatus.SUPERSEDED.value)
    )
    hunks = await db.execute(
        sql_update(SpecProposalHunk)
        .where(
            SpecProposalHunk.batch_id.in_(batches),
            or_(
                SpecProposalHunk.new_text != "",
                SpecProposalHunk.edited_text.is_not(None),
                SpecProposalHunk.accepted_text.is_not(None),
                SpecProposalHunk.rationale != "",
            ),
        )
        .values(new_text="", edited_text=None, accepted_text=None, rationale="")
        .returning(SpecProposalHunk.id)
    )
    cleared += len(hunks.scalars().all())
    if checks:
        arms = await db.execute(
            sql_update(EvalRunArm)
            .where(
                EvalRunArm.eval_run_id.in_(checks),
                EvalRunArm.role == "candidate",
                EvalRunArm.spec.is_not(None),
                EvalRunArm.spec["instructions"].astext != "",
            )
            .values(spec=EvalRunArm.spec.op("||")(cast(literal('{"instructions": ""}'), JSONB)))
            .returning(EvalRunArm.id)
        )
        cleared += len(arms.scalars().all())
    await db.flush()
    return cleared


_OPEN_SESSION = tuple(status.value for status in ImprovementStatus if status.open)
_ERASED_SEARCH = (
    "A person whose words are in the dataset its search answered from was erased, so the "
    "text the search wrote is gone"
)


async def clear_attempt_notes_of(db: AsyncSession, user_id: UUID) -> int:
    """Clear the notes on the attempts of Improve sessions this person started or last continued.

    A note is what the person who asked for an attempt told its helper, and it
    records no author, so every note of a session they started or took the
    latest step of goes.

    Returns:
        How many attempts lost their note.
    """
    sessions = select(ImprovementRun.id).where(
        or_(
            ImprovementRun.created_by_user_id == user_id,
            ImprovementRun.actor_user_id == user_id,
        )
    )
    result = await db.execute(
        sql_update(ImprovementIteration)
        .where(
            ImprovementIteration.run_id.in_(sessions),
            ImprovementIteration.note.is_not(None),
        )
        .values(note=None)
        .returning(ImprovementIteration.id)
    )
    cleared = len(result.scalars().all())
    await db.flush()
    return cleared


async def clear_case_notes_of(
    db: AsyncSession, user_id: UUID, *, comments: dict[UUID, list[str]]
) -> int:
    """Clear the note of every case, or drafted case, that holds their comment.

    A case keeps a rated-down answer's comment as its note, and a draft from the
    case generator does too. The note goes whole when it holds the comment's
    words anywhere - a curator may have written around it - and the rest of the case
    stays: a question somebody else asked, and the answer they got, are not the
    commenter's to erase. Found by `noted_by_user_id`, which a case keeps after
    the rating is gone, and otherwise by the comments they still have:
    `comments` carries each as written and as credential redaction stored it.

    Returns:
        How many cases and drafts lost their note.
    """
    noted = await db.execute(
        update(DatasetCase)
        .where(DatasetCase.noted_by_user_id == user_id)
        .values(note=None, noted_by_user_id=None)
    )
    cleared = noted.rowcount or 0  # ty: ignore[missing-attribute]
    if not comments:
        await db.flush()
        return cleared
    for model in (DatasetCase, CaseProposal):
        result = await db.execute(
            select(model).where(model.source_run_id.in_(list(comments)), model.note.is_not(None))
        )
        for row in result.scalars().all():
            assert row.source_run_id is not None and row.note is not None
            note = _words(row.note)
            if any(_within(_words(comment), note) for comment in comments[row.source_run_id]):
                row.note = None
                cleared += 1
    await db.flush()
    return cleared


def _normal(text: str) -> str:
    return " ".join(text.split())


_EDGE_WORDS = 3
"""How many of a comment's words a quote must carry across its edge to repeat it."""


def _words(text: str) -> list[str]:
    """The words of a text, without the punctuation and case a curator may have changed."""
    return re.findall(r"\w+", text.casefold())


def _within(inner: list[str], outer: list[str]) -> bool:
    return bool(inner) and any(
        outer[start : start + len(inner)] == inner for start in range(len(outer))
    )


def _repeats(quote: str, comment: str) -> bool:
    """Whether a quote repeats a comment, in whole words.

    An assistant quote is whitespace-normalized and taken word for word from a
    run's text, in which a comment is followed by the next comment or the
    question, so a quote can sit inside the comment, hold it, or run across its
    edge. Across an edge, a few words shared by chance are not the comment:
    the quote must carry at least `_EDGE_WORDS` of them, or all of a shorter one.
    """
    quoted, said = _normal(quote).split(), _normal(comment).split()
    if not quoted or not said:
        return False
    if _within(quoted, said) or _within(said, quoted):
        return True
    least = min(_EDGE_WORDS, len(said))
    return any(
        quoted[:size] == said[-size:] or quoted[-size:] == said[:size]
        for size in range(least, min(len(quoted), len(said)) + 1)
    )


def _cites(
    document: InstrumentedAttribute[list[dict[str, Any]]]
    | InstrumentedAttribute[dict[str, Any] | None],
    path: str,
    runs: ColumnElement[bool],
) -> ColumnElement[bool]:
    """Whether a JSONB document holds, at `path`, the id of a run matching `runs`."""
    cited = func.jsonb_path_query(document, cast(path, JSONPATH)).column_valued("run_id")
    named = select(func.to_jsonb(cast(AgentRun.id, Text))).where(runs)
    return exists(select(literal(1)).where(cited.in_(named)))


def _without_theirs(
    items: list[dict[str, Any]], theirs: set[str], comments: dict[str, list[str]]
) -> list[dict[str, Any]]:
    return [
        item
        for item in items
        if item.get("run_id") not in theirs
        and not any(
            _repeats(str(item.get("quote") or ""), comment)
            for comment in comments.get(str(item.get("run_id")), [])
        )
    ]


REPORT_EVIDENCE = ("findings", "skill_problems", "problems")
"""The lists in a request's report whose items quote runs under `evidence`."""


async def purge_evidence_of(
    db: AsyncSession, user_id: UUID, *, comments: dict[UUID, list[str]]
) -> int:
    """Remove the authoring assistant's quotes of this person, wherever it kept one.

    An evidence item is `{"run_id", "quote"}`, quoted word for word from a run
    the assistant read: its question, its answer, its calls and the comments of
    its ratings. An item about a run that answered them goes whole, since anything it
    quotes is from their conversation. From a run they only rated, only what
    repeats their comment goes - the rest is somebody else's question.

    Kept on change proposals' hunks, skill and context proposals, and in a
    request's report: a verify's findings, an improve's skill problems and the
    problems a skill session's analysis grouped. A skill session's seed - what an
    agent's Improve handed over - holds quotes without the run each came from,
    so a seed citing a run of theirs loses all its quotes. Unscoped by
    organization, as every erasure is.

    Returns:
        How many quotes were removed.
    """
    reached = or_(AgentRun.id.in_(_runs_they_asked(user_id)), AgentRun.id.in_(list(comments)))
    theirs = {str(run_id) for run_id in (await db.execute(_runs_they_asked(user_id))).scalars()}
    said = {str(run_id): text for run_id, text in comments.items()}
    removed = 0
    for model in (SpecProposalHunk, SkillProposal, ContextProposal):
        rows = await db.execute(select(model).where(_cites(model.evidence, "$[*].run_id", reached)))
        for row in rows.scalars().all():
            kept = _without_theirs(row.evidence, theirs, said)
            removed += len(row.evidence) - len(kept)
            row.evidence = kept
    requests = await db.execute(
        select(AuthoringRequest).where(
            or_(
                *(
                    _cites(AuthoringRequest.report, f"$.{key}[*].evidence[*].run_id", reached)
                    for key in REPORT_EVIDENCE
                )
            )
        )
    )
    for request in requests.scalars().all():
        assert request.report is not None
        report = dict(request.report)
        for key in REPORT_EVIDENCE:
            if key not in report:
                continue
            items = []
            for item in report[key]:
                kept = _without_theirs(item.get("evidence", []), theirs, said)
                removed += len(item.get("evidence", [])) - len(kept)
                items.append({**item, "evidence": kept})
            report[key] = items
        request.report = report
    seeded = await db.execute(
        select(SkillImprovementRun).where(_cites(SkillImprovementRun.seed, "$.run_ids[*]", reached))
    )
    for session in seeded.scalars().all():
        assert session.seed is not None
        removed += len(session.seed.get("quotes", []))
        session.seed = {**session.seed, "quotes": []}
    await db.flush()
    return removed


async def clear_gap_drafts_of(db: AsyncSession, user_id: UUID) -> int:
    """Discard the draft of every knowledge-gap topic that holds one of their searches.

    The drafter reads a topic's newest questions, what each found and the
    answer each got, and cites only some of them, so a draft can repeat their
    question without naming it: every draft of a topic they asked into goes,
    whoever else asked into it too. The topic stays, without a draft, and
    reads as one somebody can draft again. Runs before
    :func:`purge_knowledge_searches_of`, which takes the memberships with the
    searches.

    Returns:
        How many drafts were discarded.
    """
    from app.repositories import eval_run_repo

    topic_ids = list(
        await db.scalars(
            select(KnowledgeGapMember.topic_id)
            .join(KnowledgeSearch, KnowledgeSearch.id == KnowledgeGapMember.search_id)
            .where(_their_searches(user_id))
            .distinct()
        )
    )
    source_run = func.unnest(KnowledgeGapTopic.draft_evidence_run_ids).column_valued(
        "source_run_id"
    )
    tracked_topics = await db.scalars(
        select(KnowledgeGapTopic.id).where(
            exists(select(literal(1)).where(source_run.in_(_runs_they_asked(user_id))))
        )
    )
    topic_ids = list(set(topic_ids) | set(tracked_topics))
    # A conversation may already be deleted, taking topic memberships with it.
    # The check's frozen source run identities still identify derived content.
    cited_topics = await db.scalars(
        select(EvalRun.proposal_check["knowledge"]["topic_id"].astext).where(
            EvalRun.proposal_check["knowledge"]["topic_id"].astext.is_not(None),
            _cites(
                EvalRun.proposal_check,
                "$.evidence_run_ids[*]",
                AgentRun.id.in_(_runs_they_asked(user_id)),
            ),
        )
    )
    topic_ids = list(set(topic_ids) | {UUID(key) for key in cited_topics if key is not None})
    checked = await eval_run_repo.invalidate_knowledge_topics(db, topic_ids)
    if checked:
        attempts = list(
            await db.scalars(select(EvalRunCase).where(EvalRunCase.eval_run_id.in_(checked)))
        )
        runs = {attempt.agent_run_id for attempt in attempts if attempt.agent_run_id is not None}
        for attempt in attempts:
            attempt.answer, attempt.calls, attempt.error = None, [], None
        scores = await db.scalars(select(CaseScore).where(CaseScore.eval_run_id.in_(checked)))
        for score in scores:
            runs |= judge_runs_of(score)
            forget_answer(score)
        await forget_knowledge_runs(db, runs)
    result = await db.execute(
        update(KnowledgeGapTopic)
        .where(
            KnowledgeGapTopic.id.in_(topic_ids),
            KnowledgeGapTopic.draft_author == DraftAuthor.MODEL.value,
            or_(
                KnowledgeGapTopic.draft_content.is_not(None),
                KnowledgeGapTopic.draft_title.is_not(None),
            ),
        )
        .values(
            draft_author=None,
            draft_already_covered=False,
            draft_title=None,
            draft_content=None,
            draft_evidence_run_ids=None,
            draft_evidence_input_hashes=None,
            draft_sources=[],
            draft_unverified=0,
            draft_askers=None,
            draft_run_id=None,
            drafted_by_user_id=None,
            drafted_at=None,
        )
    )
    await db.flush()
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def forget_knowledge_runs(db: AsyncSession, run_ids: Iterable[UUID]) -> None:
    """Injected drafts may occur in system instructions too; retain only the paid run row."""
    wanted = list(set(run_ids))
    await forget_runs(db, wanted)
    await db.execute(
        update(RunManifest).where(RunManifest.run_id.in_(wanted)).values(payload={}, truncated=True)
    )
    await db.flush()


async def attachment_paths_in(db: AsyncSession, conversation_id: UUID) -> list[str]:
    """Where the files attached to one thread's turns are stored.

    Read *before* the conversation goes, because the rows cascade away with it
    and the bytes do not: `chat_files.message_id` is `ON DELETE CASCADE` from
    `messages`, which cascades from `conversations`, so deleting a thread removed
    every row that named a file and left the file itself on disk - personal data
    kept after somebody asked for it to be deleted, and reachable by nothing
    (#1421, FA-015).
    """
    result = await db.execute(
        select(ChatFile.storage_path)
        .join(Message, ChatFile.message_id == Message.id)
        .where(Message.conversation_id == conversation_id, ChatFile.storage_path.is_not(None))
    )
    return [path for path in result.scalars().all() if path]


async def export_size(db: AsyncSession, conversation_ids: list[UUID]) -> int:
    """How many characters of message content one export would carry.

    The export is assembled in memory and serialized in one response, and
    `MessageCreate.content` has no ceiling - so without a preflight the caller
    decides how much memory the worker spends, and five concurrent exports of a
    conversation somebody has been filling take the process with them. Counted
    in the database, where the rows already are.
    """
    if not conversation_ids:
        return 0
    total = await db.scalar(
        select(func.coalesce(func.sum(func.length(Message.content)), 0)).where(
            Message.conversation_id.in_(conversation_ids)
        )
    )
    return int(total or 0)


async def attachment_paths_of(db: AsyncSession, user_id: UUID) -> list[str]:
    """Where every file this person attached to any of their threads is stored.

    The account-deletion counterpart of `attachment_paths_in`. `chat_files`
    cascades from `users`, so the rows go with the account and the bytes stay:
    an erasure that leaves the uploads on disk has not erased them.
    """
    result = await db.execute(
        select(ChatFile.storage_path).where(
            ChatFile.user_id == user_id, ChatFile.storage_path.is_not(None)
        )
    )
    return [path for path in result.scalars().all() if path]


async def workspaces_of(db: AsyncSession, owner_ref: str) -> list[AgentWorkspace]:
    """The workspaces that are this person's own, by the string that names them."""
    result = await db.execute(
        select(AgentWorkspace).where(
            AgentWorkspace.scope == "user", AgentWorkspace.owner_ref == owner_ref
        )
    )
    return list(result.scalars().all())


async def purge_workspaces_of(db: AsyncSession, owner_ref: str) -> int:
    """Delete their user-scoped workspaces, which no cascade reaches.

    `agent_workspaces.owner_ref` is a string, like `agent_memory_files.owner_key`
    and for the same reason - a workspace can belong to a conversation, an agent
    or a person - so there is no foreign key to follow when the person goes. The
    row survives holding a dangling owner reference, and a state-backed
    workspace holds the files themselves (#1421).

    Returns:
        How many workspaces were removed, for the audit entry.
    """
    result = await db.execute(
        sa_delete(AgentWorkspace).where(
            AgentWorkspace.scope == "user", AgentWorkspace.owner_ref == owner_ref
        )
    )
    await db.flush()
    return result.rowcount or 0  # ty: ignore[missing-attribute]


def as_rows(items: list[Any], fields: tuple[str, ...]) -> list[dict[str, Any]]:
    """The named fields of each row, as JSON-ready values.

    Named rather than "everything on the model", because an export is a document
    handed to a person and a model carries columns that are neither theirs nor
    meaningful to them - a hashed credential, an internal flag, a foreign key to
    a row they cannot see. Adding a column to a table must not silently add it to
    what every person can download.

    `getattr` without a default on purpose: a field named here that the model
    does not have is a mistake in this file, and answering it with `null` made
    every exported conversation say `archived: null` and every dashboard layout
    `widgets: null` - a value that reads as "we hold nothing" for data that is
    right there on the row.
    """
    return [{field: getattr(item, field) for field in fields} for item in items]


async def present_among(db: AsyncSession, people: Iterable[UUID]) -> set[UUID]:
    """Which of these people may still be quoted, held against an erasure until this transaction ends.

    For a writer that read somebody's words before a slow step and writes them
    down after it. An erasure takes `PERSONAL_DATA_PER_USER` before it purges,
    so a person whose lock is free here, and whose account is still there, is
    not being erased; held, the lock lasts to this transaction's commit and the
    erasure that follows finds what was written. Taken without waiting, as
    :meth:`AgentRunnerService._may_record_about` does: a writer may hold rows
    the erasure is about to update. The lock is also taken by a note being
    written about the person, so a busy one is checked against the account's
    row, which only a deletion holds.
    """
    present: set[UUID] = set()
    for person in sorted(set(people)):
        held = await try_hold_subject(db, LockScope.PERSONAL_DATA_PER_USER, person)
        if (held or await _not_being_deleted(db, person)) and await db.scalar(
            select(User.id).where(User.id == person)
        ) is not None:
            present.add(person)
    return present


async def _not_being_deleted(db: AsyncSession, person: UUID) -> bool:
    """Whether a busy lock is somebody writing about the person rather than erasing them.

    Deleting an account locks its row before it purges, and a note being
    written about them does not, so a share of the row taken without waiting
    means no deletion is under way - and, held to this transaction's commit,
    makes one that starts later wait for this write and then remove it.
    """
    try:
        async with db.begin_nested():
            await db.execute(
                select(User.id)
                .where(User.id == person)
                .with_for_update(key_share=True, nowait=True)
            )
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != _LOCK_NOT_AVAILABLE:
            raise
        return False
    return True


async def askers_of(db: AsyncSession, run_ids: Iterable[UUID]) -> set[UUID]:
    """Who these runs answered, for :func:`present_among`: the account that started each,
    or the one its chat identity is linked to."""
    result = await db.execute(
        select(
            sa_case(
                (AgentRun.initiated_by_publisher_fallback.is_(False), AgentRun.user_id),
                else_=None,
            ),
            ChannelIdentity.user_id,
        )
        .outerjoin(ChannelIdentity, ChannelIdentity.id == AgentRun.channel_identity_id)
        .where(AgentRun.id.in_(list(run_ids)))
    )
    return {person for row in result.tuples() for person in row if person is not None}


async def linked_people(db: AsyncSession, identity_ids: Iterable[UUID]) -> dict[UUID, UUID]:
    """The account each of these chat identities is linked to, for those that are."""
    wanted = list(set(identity_ids))
    if not wanted:
        return {}
    result = await db.execute(
        select(ChannelIdentity.id, ChannelIdentity.user_id).where(
            ChannelIdentity.id.in_(wanted), ChannelIdentity.user_id.is_not(None)
        )
    )
    return {identity: user for identity, user in result.tuples() if user is not None}


async def asker_of(db: AsyncSession, run_id: UUID, *, organization_id: UUID) -> UUID | None:
    """Who one run answered: the account that started it, else the one its chat identity is linked to."""
    result = await db.execute(
        select(
            sa_case(
                (AgentRun.initiated_by_publisher_fallback.is_(False), AgentRun.user_id),
                else_=None,
            ),
            ChannelIdentity.user_id,
        )
        .outerjoin(ChannelIdentity, ChannelIdentity.id == AgentRun.channel_identity_id)
        .where(AgentRun.id == run_id, AgentRun.organization_id == organization_id)
    )
    row = result.tuples().first()
    return None if row is None else row[0] or row[1]


async def routine_deliveries_of(db: AsyncSession, user_id: UUID) -> list[RoutineDelivery]:
    return list(
        await db.scalars(
            select(RoutineDelivery)
            .where(RoutineDelivery.owner_user_id == user_id)
            .order_by(RoutineDelivery.created_at, RoutineDelivery.run_id)
        )
    )


async def routine_answer_export_size(db: AsyncSession, user_id: UUID) -> int:
    """Content plus a bounded allowance for each receipt's fixed metadata fields."""
    size = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(RoutineDelivery.answer)), 0)
            + func.count(RoutineDelivery.run_id) * 1024
        ).where(RoutineDelivery.owner_user_id == user_id)
    )
    return int(size or 0)


async def routine_device_waits_of(db: AsyncSession, user_id: UUID) -> list[RoutineDeviceWait]:
    return list(
        await db.scalars(
            select(RoutineDeviceWait)
            .where(RoutineDeviceWait.user_id == user_id)
            .order_by(RoutineDeviceWait.created_at, RoutineDeviceWait.id)
        )
    )


async def routine_device_wait_export_size(db: AsyncSession, user_id: UUID) -> int:
    size = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(RoutineDeviceWait.event_context)), 0)
            + func.count(RoutineDeviceWait.id) * 1024
        ).where(RoutineDeviceWait.user_id == user_id)
    )
    return int(size or 0)


async def routine_health_of(db: AsyncSession, user_id: UUID) -> list[RoutineHealthObservation]:
    return list(
        await db.scalars(
            select(RoutineHealthObservation)
            .where(RoutineHealthObservation.user_id == user_id)
            .order_by(RoutineHealthObservation.activation_at, RoutineHealthObservation.id)
        )
    )


async def routine_health_export_size(db: AsyncSession, user_id: UUID) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(RoutineHealthObservation)
        .where(RoutineHealthObservation.user_id == user_id)
    )
    return int(count or 0) * 1024


async def routine_sources_of(db: AsyncSession, user_id: UUID) -> list[AgentTrigger]:
    return list(
        await db.scalars(
            select(AgentTrigger)
            .where(AgentTrigger.created_by_user_id == user_id)
            .order_by(AgentTrigger.id)
        )
    )


async def routine_source_export_size(db: AsyncSession, user_id: UUID) -> int:
    size = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(cast(AgentTrigger.approved_sources, Text))), 0)
            + func.count(AgentTrigger.id) * 1024
        ).where(AgentTrigger.created_by_user_id == user_id)
    )
    return int(size or 0)


async def purge_routine_authority(db: AsyncSession, user_id: UUID) -> None:
    """SET NULL ownership must not leave the erased actor in durable policy JSON."""
    await db.execute(
        sql_update(AgentTrigger)
        .where(AgentTrigger.created_by_user_id == user_id)
        .values(approved_sources=None)
    )
    await db.execute(
        sql_update(AgentRun).where(AgentRun.user_id == user_id).values(routine_policy=None)
    )
    await db.flush()


async def project_trackers_of(db: AsyncSession, user_id: UUID) -> list[ProjectTracking]:
    return list(
        await db.scalars(
            select(ProjectTracking)
            .where(ProjectTracking.user_id == user_id)
            .order_by(ProjectTracking.id)
        )
    )


async def project_tracking_export_size(db: AsyncSession, user_id: UUID) -> int:
    count = await db.scalar(
        select(func.count()).select_from(ProjectTracking).where(ProjectTracking.user_id == user_id)
    )
    return int(count or 0) * 1024


async def decision_episode_export_size(db: AsyncSession, user_id: UUID) -> int:
    table = MemoryClaim.__table__
    if not isinstance(table, Table):
        raise TypeError("Memory claims must map to a concrete exportable table")
    size = await db.scalar(
        select(
            func.coalesce(
                func.sum(func.length(cast(func.to_jsonb(table.table_valued()), Text)) * 2 + 1024),
                0,
            )
        ).where(MemoryClaim.scope_key == person_owner_key(user_id))
    )
    return int(size or 0)


async def phone_contacts_of(db: AsyncSession, user_id: UUID) -> list[PhoneContact]:
    return list(
        await db.scalars(
            select(PhoneContact).where(PhoneContact.user_id == user_id).order_by(PhoneContact.id)
        )
    )


async def phone_calls_of(db: AsyncSession, user_id: UUID) -> list[PhoneCall]:
    return list(
        await db.scalars(
            select(PhoneCall)
            .where(PhoneCall.user_id == user_id)
            .order_by(PhoneCall.created_at, PhoneCall.id)
        )
    )


async def meetings_of(db: AsyncSession, user_id: UUID) -> list[Meeting]:
    return list(
        await db.scalars(
            select(Meeting)
            .where(Meeting.user_id == user_id)
            .order_by(Meeting.created_at, Meeting.id)
        )
    )


def _exported_version() -> ColumnElement[bool]:
    """A line of the version its meeting reads, or of one a kept summary was written from.

    The other passes over a meeting are left out: a summary names the text it was
    written from, and nothing else in the export points at them.
    """
    return or_(
        MeetingTranscriptLine.version == Meeting.current_version,
        exists().where(
            MeetingSummary.meeting_id == MeetingTranscriptLine.meeting_id,
            MeetingSummary.transcript_version == MeetingTranscriptLine.version,
        ),
    )


async def meeting_lines_of(
    db: AsyncSession, meeting_ids: list[UUID]
) -> list[MeetingTranscriptLine]:
    if not meeting_ids:
        return []
    return list(
        await db.scalars(
            select(MeetingTranscriptLine)
            .join(Meeting, Meeting.id == MeetingTranscriptLine.meeting_id)
            .where(MeetingTranscriptLine.meeting_id.in_(meeting_ids), _exported_version())
            .order_by(
                MeetingTranscriptLine.meeting_id,
                MeetingTranscriptLine.version,
                MeetingTranscriptLine.spoken_at,
                MeetingTranscriptLine.seq,
            )
        )
    )


async def meeting_versions_of(
    db: AsyncSession, meeting_ids: list[UUID]
) -> list[MeetingTranscriptVersion]:
    return list(
        await db.scalars(
            select(MeetingTranscriptVersion)
            .where(MeetingTranscriptVersion.meeting_id.in_(meeting_ids))
            .order_by(MeetingTranscriptVersion.meeting_id, MeetingTranscriptVersion.number)
        )
    )


async def meeting_participants_of(
    db: AsyncSession, meeting_ids: list[UUID]
) -> list[MeetingParticipant]:
    return list(
        await db.scalars(
            select(MeetingParticipant)
            .where(MeetingParticipant.meeting_id.in_(meeting_ids))
            .order_by(MeetingParticipant.meeting_id, MeetingParticipant.created_at)
        )
    )


async def meeting_attachments_of(
    db: AsyncSession, meeting_ids: list[UUID]
) -> list[MeetingAttachment]:
    return list(
        await db.scalars(
            select(MeetingAttachment)
            .where(MeetingAttachment.meeting_id.in_(meeting_ids))
            .order_by(MeetingAttachment.meeting_id, MeetingAttachment.created_at)
        )
    )


async def meeting_corrections_of(
    db: AsyncSession, meeting_ids: list[UUID]
) -> list[MeetingCorrection]:
    return list(
        await db.scalars(
            select(MeetingCorrection)
            .where(MeetingCorrection.meeting_id.in_(meeting_ids))
            .order_by(MeetingCorrection.meeting_id, MeetingCorrection.revision)
        )
    )


async def meeting_summaries_of(db: AsyncSession, meeting_ids: list[UUID]) -> list[MeetingSummary]:
    return list(
        await db.scalars(
            select(MeetingSummary)
            .where(MeetingSummary.meeting_id.in_(meeting_ids))
            .order_by(MeetingSummary.meeting_id, MeetingSummary.number)
        )
    )


async def meeting_task_candidates_of(
    db: AsyncSession, meeting_ids: list[UUID]
) -> list[MeetingTaskCandidate]:
    return list(
        await db.scalars(
            select(MeetingTaskCandidate)
            .where(MeetingTaskCandidate.meeting_id.in_(meeting_ids))
            .order_by(MeetingTaskCandidate.meeting_id, MeetingTaskCandidate.created_at)
        )
    )


async def meeting_chat_of(db: AsyncSession, meeting_ids: list[UUID]) -> list[MeetingChatMessage]:
    return list(
        await db.scalars(
            select(MeetingChatMessage)
            .where(MeetingChatMessage.meeting_id.in_(meeting_ids))
            .order_by(MeetingChatMessage.meeting_id, MeetingChatMessage.seq)
        )
    )


async def meeting_shares_of(db: AsyncSession, meeting_ids: list[UUID]) -> list[MeetingShare]:
    return list(
        await db.scalars(
            select(MeetingShare)
            .where(MeetingShare.meeting_id.in_(meeting_ids))
            .order_by(MeetingShare.meeting_id, MeetingShare.created_at, MeetingShare.user_id)
        )
    )


async def meeting_calendar_settings_of(
    db: AsyncSession, user_id: UUID
) -> list[MeetingCalendarSettings]:
    return list(
        await db.scalars(
            select(MeetingCalendarSettings)
            .where(MeetingCalendarSettings.user_id == user_id)
            .order_by(MeetingCalendarSettings.created_at)
        )
    )


async def meeting_calendar_joins_of(db: AsyncSession, user_id: UUID) -> list[MeetingCalendarJoin]:
    return list(
        await db.scalars(
            select(MeetingCalendarJoin)
            .where(MeetingCalendarJoin.user_id == user_id)
            .order_by(MeetingCalendarJoin.starts_at, MeetingCalendarJoin.id)
        )
    )


async def meeting_export_size(db: AsyncSession, user_id: UUID) -> int:
    """Their meetings' and calendar calls' exported text in characters, with an allowance per row.

    The exported transcript versions, summaries, chat, corrections, attachment notes
    and action items are counted as long as they are and shares one by one, since
    none is bounded per meeting; the fixed allowance per meeting covers what is short
    beside them, such as participants and transcript versions. A calendar call and a calendar rule count on their own,
    since neither needs a meeting.
    """
    lines = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.length(MeetingTranscriptLine.speaker)
                    + func.length(MeetingTranscriptLine.text)
                    + 128
                ),
                0,
            )
        )
        .join(Meeting, Meeting.id == MeetingTranscriptLine.meeting_id)
        .where(Meeting.user_id == user_id, _exported_version())
    )
    summaries = await db.scalar(
        select(func.coalesce(func.sum(func.length(MeetingSummary.body) + 1024), 0))
        .join(Meeting, Meeting.id == MeetingSummary.meeting_id)
        .where(Meeting.user_id == user_id)
    )
    chat = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.length(MeetingChatMessage.text)
                    + func.coalesce(func.length(MeetingChatMessage.reply), 0)
                    + 128
                ),
                0,
            )
        )
        .join(Meeting, Meeting.id == MeetingChatMessage.meeting_id)
        .where(Meeting.user_id == user_id)
    )
    # An edit keeps the whole of what it changed, before and after.
    corrections = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(func.length(cast(MeetingCorrection.before, Text)), 0)
                    + func.coalesce(func.length(cast(MeetingCorrection.after, Text)), 0)
                    + 256
                ),
                0,
            )
        )
        .join(Meeting, Meeting.id == MeetingCorrection.meeting_id)
        .where(Meeting.user_id == user_id)
    )
    attachments = await db.scalar(
        select(
            func.coalesce(func.sum(func.coalesce(func.length(MeetingAttachment.note), 0) + 512), 0)
        )
        .join(Meeting, Meeting.id == MeetingAttachment.meeting_id)
        .where(Meeting.user_id == user_id)
    )
    items = await db.scalar(
        select(func.coalesce(func.sum(func.length(MeetingTaskCandidate.details) + 512), 0))
        .join(Meeting, Meeting.id == MeetingTaskCandidate.meeting_id)
        .where(Meeting.user_id == user_id)
    )
    shares = await db.scalar(
        select(func.count() * 128)
        .select_from(MeetingShare)
        .join(Meeting, Meeting.id == MeetingShare.meeting_id)
        .where(Meeting.user_id == user_id)
    )
    meetings = await db.scalar(
        select(func.count(Meeting.id) * 16384).where(Meeting.user_id == user_id)
    )
    # A calendar's calls are exported with or without a meeting - one skipped, declined
    # or cancelled has none - each with its invitees as long as the calendar listed them.
    calls = await db.scalar(
        select(
            func.coalesce(
                func.sum(func.length(cast(MeetingCalendarJoin.attendees, Text)) + 4096), 0
            )
        ).where(MeetingCalendarJoin.user_id == user_id)
    )
    rules = await db.scalar(
        select(
            func.coalesce(
                func.sum(func.length(cast(MeetingCalendarSettings.series_keys, Text)) + 1024), 0
            )
        ).where(MeetingCalendarSettings.user_id == user_id)
    )
    return sum(
        int(part or 0)
        for part in (
            lines,
            summaries,
            chat,
            corrections,
            attachments,
            items,
            shares,
            meetings,
            calls,
            rules,
        )
    )


async def phone_export_size(db: AsyncSession, user_id: UUID) -> int:
    calls = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(func.length(PhoneCall.report), 0)
                    + func.coalesce(func.length(PhoneCall.importance_reason), 0)
                ),
                0,
            )
            + func.count(PhoneCall.id) * 2048
        ).where(PhoneCall.user_id == user_id)
    )
    contacts = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.length(PhoneContact.importance_instructions)
                    + func.length(cast(PhoneContact.agent_ids, Text))
                ),
                0,
            )
            + func.count(PhoneContact.id) * 2048
        ).where(PhoneContact.user_id == user_id)
    )
    attempts = await db.scalar(
        select(func.count())
        .select_from(Outcome)
        .where(Outcome.user_id == user_id, Outcome.phone_attempted_at.is_not(None))
    )
    return int(calls or 0) + int(contacts or 0) + int(attempts or 0) * 256


async def phone_case_attempts_of(db: AsyncSession, user_id: UUID) -> list[Outcome]:
    return list(
        await db.scalars(
            select(Outcome).where(
                Outcome.user_id == user_id, Outcome.phone_attempted_at.is_not(None)
            )
        )
    )


async def outcomes_of(db: AsyncSession, user_id: UUID) -> list[Outcome]:
    return list(
        await db.scalars(
            select(Outcome)
            .where(Outcome.user_id == user_id)
            .order_by(Outcome.created_at, Outcome.id)
        )
    )


async def outcome_export_size(db: AsyncSession, user_id: UUID) -> int:
    table = Outcome.__table__
    if not isinstance(table, Table):
        raise TypeError("Outcomes must map to a concrete exportable table")
    size = await db.scalar(
        select(
            func.coalesce(
                func.sum(func.length(cast(func.to_jsonb(table.table_valued()), Text)) * 2 + 1024),
                0,
            )
        ).where(Outcome.user_id == user_id)
    )
    return int(size or 0)


async def coding_accounts_of(db: AsyncSession, user_id: UUID) -> list[CodingAccount]:
    result = await db.execute(select(CodingAccount).where(CodingAccount.user_id == user_id))
    return list(result.scalars().all())


async def coding_changes_in(
    db: AsyncSession, conversation_ids: list[UUID]
) -> list[CodingTaskChange]:
    if not conversation_ids:
        return []
    return list(
        await db.scalars(
            select(CodingTaskChange)
            .where(CodingTaskChange.conversation_id.in_(conversation_ids))
            .order_by(CodingTaskChange.created_at, CodingTaskChange.id)
        )
    )


async def coding_change_export_size(db: AsyncSession, conversation_ids: list[UUID]) -> int:
    if not conversation_ids:
        return 0
    size = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(cast(CodingTaskChange.files, Text))), 0)
            + func.count(CodingTaskChange.id) * 1024
        ).where(CodingTaskChange.conversation_id.in_(conversation_ids))
    )
    return int(size or 0)


async def connected_accounts_of(db: AsyncSession, user_id: UUID) -> list[McpConnection]:
    return list(
        await db.scalars(
            select(McpConnection).where(
                McpConnection.scope == "user",
                McpConnection.user_id == user_id,
                McpConnection.purpose == "account",
            )
        )
    )


async def private_task_boards_of(db: AsyncSession, user_id: UUID) -> list[TaskBoard]:
    return list(
        await db.scalars(
            select(TaskBoard)
            .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
            .order_by(TaskBoard.id)
        )
    )


async def private_task_records_of(db: AsyncSession, user_id: UUID) -> list[VirtualTableRecord]:
    return list(
        await db.scalars(
            select(VirtualTableRecord)
            .join(TaskBoard, TaskBoard.table_id == VirtualTableRecord.table_id)
            .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
            .order_by(VirtualTableRecord.id)
        )
    )


async def private_task_export_size(db: AsyncSession, user_id: UUID) -> int:
    records = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(cast(VirtualTableRecord.values, Text))), 0)
            + func.count(VirtualTableRecord.id) * 2048
        )
        .join(TaskBoard, TaskBoard.table_id == VirtualTableRecord.table_id)
        .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
    )
    boards = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(cast(TaskBoard.column_ids, Text))), 0)
            + func.coalesce(func.sum(func.length(cast(TaskBoard.status_ids, Text))), 0)
            + func.count(TaskBoard.id) * 1024
        ).where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
    )
    history = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(cast(VirtualTableRecordHistory.before, Text))), 0)
            + func.coalesce(func.sum(func.length(cast(VirtualTableRecordHistory.after, Text))), 0)
            + func.count(VirtualTableRecordHistory.id) * 2048
        )
        .join(TaskBoard, TaskBoard.table_id == VirtualTableRecordHistory.table_id)
        .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
    )
    schemas = await db.scalar(
        select(
            func.coalesce(func.sum(func.length(cast(VirtualTableSchemaVersion.columns, Text))), 0)
            + func.count(VirtualTableSchemaVersion.id) * 1024
        )
        .join(TaskBoard, TaskBoard.table_id == VirtualTableSchemaVersion.table_id)
        .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
    )
    return int(records or 0) + int(boards or 0) + int(history or 0) + int(schemas or 0)


async def private_task_history_of(
    db: AsyncSession, user_id: UUID
) -> list[VirtualTableRecordHistory]:
    return list(
        await db.scalars(
            select(VirtualTableRecordHistory)
            .join(TaskBoard, TaskBoard.table_id == VirtualTableRecordHistory.table_id)
            .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
            .order_by(VirtualTableRecordHistory.id)
        )
    )


async def private_task_schemas_of(
    db: AsyncSession, user_id: UUID
) -> list[VirtualTableSchemaVersion]:
    return list(
        await db.scalars(
            select(VirtualTableSchemaVersion)
            .join(TaskBoard, TaskBoard.table_id == VirtualTableSchemaVersion.table_id)
            .where(TaskBoard.scope_kind == "private", TaskBoard.scope_id == user_id)
            .order_by(VirtualTableSchemaVersion.table_id, VirtualTableSchemaVersion.version)
        )
    )


async def personal_model_keys_of(db: AsyncSession, user_id: UUID) -> list[PersonalModelKey]:
    return list(
        await db.scalars(select(PersonalModelKey).where(PersonalModelKey.user_id == user_id))
    )


async def personal_model_generations_of(
    db: AsyncSession, user_id: UUID
) -> list[PersonalModelGeneration]:
    return list(
        await db.scalars(
            select(PersonalModelGeneration).where(PersonalModelGeneration.user_id == user_id)
        )
    )


async def chatgpt_registrations_of(db: AsyncSession, user_id: UUID) -> list[ChatGPTRegistration]:
    return list(
        await db.scalars(select(ChatGPTRegistration).where(ChatGPTRegistration.user_id == user_id))
    )
