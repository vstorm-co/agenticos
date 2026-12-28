"""Database models."""

# ruff: noqa: I001, RUF022 - Imports structured for Jinja2 template conditionals
from app.db.models.portability_operation import PortabilityOperation
from app.db.models.solution_installation import SolutionInstallation
from app.db.models.task_board import TaskBoard, TaskLink
from app.db.models.project_tracking import ProjectTracking
from app.db.models.routine_delivery import RoutineDelivery
from app.db.models.personal_context import PersonalContextCache
from app.db.models.user import User
from app.db.models.oidc_username import OidcUsername
from app.db.models.session import Session, SessionRefreshHistory
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.conversation_member import ConversationMember
from app.db.models.conversation_task import ConversationTask, ConversationTurnClaim
from app.db.models.coding_task_change import CodingTaskChange
from app.db.models.chat_file import ChatFile
from app.db.models.message_rating import MessageRating
from app.db.models.message_reaction import MessageReaction
from app.db.models.room_activity import (
    RoomCall,
    RoomMark,
    RoomPoll,
    RoomPollVote,
    RoomScheduledPost,
)
from app.db.models.run_outcome import RunOutcomeReport
from app.db.models.rag_document import RAGDocument
from app.db.models.rag_document_claim import RAGDocumentClaim
from app.db.models.rag_document_group import RAGDocumentGroup
from app.db.models.rag_document_picture import RAGDocumentPicture
from app.db.models.rag_image_description import RAGImageDescription
from app.db.models.rag_model_call import RagModelCall
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.conversation_favourite import ConversationFavourite
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.resource_last_use import ResourceLastUse, UsageAggregation
from app.db.models.agent_archive_stop import AgentArchiveStop
from app.db.models.housekeeping import (
    HousekeepingFinding,
    HousekeepingKeep,
    HousekeepingMute,
    HousekeepingPlannedAction,
    HousekeepingReadDay,
    HousekeepingSnooze,
)
from app.db.models.browser_sign_in import BrowserSignIn
from app.db.models.browser_profile import BrowserProfile
from app.db.models.coding_account import CodingAccount
from app.db.models.personal_model_key import PersonalModelKey
from app.db.models.personal_model_generation import PersonalModelGeneration
from app.db.models.conversation_share import ConversationShare
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_link_request import ChannelLinkRequest
from app.db.models.channel_session import ChannelSession
from app.db.models.custom_role import CustomRole
from app.db.models.organization import Invitation, Organization, OrganizationMember
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.audit_checkpoint import AppAdminAuditCheckpoint
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.service_connection import ServiceConnection
from app.db.models.collection_teardown import CollectionTeardown
from app.db.models.user_slash_command import UserSlashCommand
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.diagnostics import DiagnosticsIdentity
from app.db.models.dashboard_layout import DashboardLayout
from app.db.models.dashboard_preset import DashboardPreset
from app.db.models.user_status import UserStatus
from app.db.models.mcp_connection import McpConnection
from app.db.models.mcp_identity_key import McpIdentityKey
from app.db.models.mcp_registry_server import McpRegistryServer
from app.db.models.mcp_server_check import McpServerCheck
from app.db.models.agent_embed import AgentEmbed
from app.db.models.embed_visitor import EmbedVisitor
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_environment import (
    AgentEnvironment,
    AgentEnvironmentConnection,
    ConnectionKind,
)
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.sandbox_operation import SandboxOperation
from app.db.models.agent_exposure import AgentExposure, ExposureSurface
from app.db.models.agent_pin import AgentPin
from app.db.models.channel_observation import ChannelObservation, ChannelObservationReceipt
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus, RunSurface, ToolApproval
from app.db.models.agent_trigger import AgentTrigger, ScheduleKind, TriggerAttempt
from app.db.models.run_manifest import RunManifest
from app.db.models.intercepted_tool_call import (
    InterceptedToolCall,
    InterceptionOutcome,
    InterceptionReason,
)
from app.db.models.authoring import (
    AuthoringKind,
    AuthoringRequest,
    AuthoringStatus,
    AuthoringTarget,
    BatchStatus,
    HunkKind,
    HunkOrigin,
    HunkStatus,
    SpecProposalBatch,
    SpecProposalHunk,
)
from app.db.models.improvement import (
    ImprovementIteration,
    ImprovementMode,
    ImprovementRun,
    ImprovementSearchVariant,
    ImprovementStage,
    ImprovementStatus,
    ImprovementVerdict,
    SearchVariantStatus,
    StopReason,
)
from app.db.models.eval_run import (
    ArmRole,
    ArmSource,
    CaseAttemptStatus,
    EvalRun,
    EvalRunArm,
    EvalRunCase,
    EvalRunPurpose,
    EvalRunStatus,
)
from app.db.models.eval_suite import (
    EvalSuite,
    EvalSuiteResult,
    EvalSuiteResultStatus,
    EvalSuiteTrigger,
)
from app.db.models.ingestion_spend import IngestionSpend
from app.db.models.ml_service_call import MLCallStatus, MLServiceCall
from app.db.models.pending_sandbox_destroy import PendingSandboxDestroy
from app.db.models.promotion_gate import EnvironmentGuard, PromotionOverride
from app.db.models.background_job import BackgroundJob
from app.db.models.background_schedule import BackgroundSchedule
from app.db.models.background_task_kind import BackgroundTaskKind
from app.db.models.background_worker import BackgroundWorker
from app.db.models.purged_run_spend import PurgedRunSpend
from app.db.models.credential import ModelProfile
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.context import ContextFile, ContextMode
from app.db.models.context_proposal import ContextProposal
from app.db.models.memory import AgentMemoryFile, MemoryNoteRevision
from app.db.models.memory_claim import (
    MemoryClaim,
    MemoryClaimEvidence,
    MemoryClaimRevision,
    MemoryInboxDecision,
    MemoryInboxRule,
    MemoryMailEvent,
    MemoryMailSource,
    MemoryObject,
    MemoryObjectBackfill,
    MemoryObjectMerge,
    MemoryScopeState,
    SharedMemoryNote,
)
from app.db.models.primary_conversation import PrimaryConversation
from app.db.models.system_agent_profile import SystemAgentProfile
from app.db.models.virtual_table import (
    VirtualTable,
    VirtualTableCounter,
    VirtualTableMedia,
    VirtualTableOutbox,
    VirtualTableReceipt,
    VirtualTableRecord,
    VirtualTableRecordHistory,
    VirtualTableSchemaVersion,
)
from app.db.models.table_column_fill import TableColumnFill, TableFillAttempt
from app.db.models.table_import import TableImport
from app.db.models.record_comment import RecordComment, RecordCommentAnswer
from app.db.models.table_view import TableView
from app.db.models.skill import Skill, SkillResource
from app.db.models.skill_github import SkillGitHubSource
from app.db.models.skill_usage import RunSkillUse
from app.db.models.skill_improvement import SkillImprovementIteration, SkillImprovementRun
from app.db.models.skill_check import SkillCheck, SkillCheckAgent
from app.db.models.skill_merge import SkillMerge
from app.db.models.skill_proposal import ProposalStatus, SkillProposal
from app.db.models.skill_version import SkillFile, SkillFork, SkillVersion, SkillVersionSource
from app.db.models.resource_grant import GrantLevel, ResourceGrant, Visibility
from app.db.models.group import Group, GroupMember
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.outcome import Outcome, OutcomeStatus

from app.db.models.discord_role_mapping import DiscordRoleMapping
from app.db.models.notification import Notification, NotificationChannel, NotificationEventType
from app.db.models.notification_delivery import DeliveryStatus, NotificationDelivery
from app.db.models.notification_preference import NotificationChannelPreference
from app.db.models.notification_route import NotificationRoute
from app.db.models.routine_device_wait import RoutineDeviceWait
from app.db.models.routine_health import RoutineHealthObservation
from app.db.models.push_subscription import PushSubscription
from app.db.models.apns_device import ApnsDevice
from app.db.models.announcement import Announcement
from app.db.models.api_key import ApiKey
from app.db.models.organization_assistant import OrganizationAssistant
from app.db.models.channel_prompt import ChannelPrompt, FeishuCardEvent, FeishuCardReceipt
from app.db.models.external_agent import ExternalAgent
from app.db.models.project import Project
from app.db.models.project_filesystem import ProjectFilesystemBinding, ProjectFilesystemLease
from app.db.models.suggestion import RoutineFindingRevision, Suggestion
from app.db.models.watch import Watch
from app.db.models.whatsapp_customer import WhatsAppCustomer, WhatsAppHeldRun
from app.db.models.teams_conversation import TeamsConversation
from app.db.models.oauth import (
    OAuthAuthorizationCode,
    OAuthAuthorizationRequest,
    OAuthClient,
    OAuthGrant,
    OAuthRefreshToken,
)
from app.db.models.artifact_workspace import (
    ArtifactComment,
    ArtifactFile,
    ArtifactPresence,
    ArtifactRevision,
)
from app.db.models.artifact import (
    Artifact,
    ArtifactFollower,
    ArtifactMediaType,
    ArtifactVersion,
)
from app.db.models.case_score import CaseScore
from app.db.models.dataset import Dataset, DatasetCase, DatasetVersion
from app.db.models.case_generation import CaseGeneration, CaseProposal
from app.db.models.case_key_draft import CaseKeyDraft
from app.db.models.key_coverage_report import KeyCoverageReport
from app.db.models.knowledge_gap import (
    KnowledgeGapClassification,
    KnowledgeGapEvalClassification,
    KnowledgeGapMember,
    KnowledgeGapTopic,
    KnowledgeSearch,
)
from app.db.models.voice_call import VoiceCall, VoiceEndReason
from app.db.models.generated_media import GeneratedMedia, GeneratedMediaReservation
from app.db.models.visual import Visual
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import (
    DispatchOutbox,
    DispatchOutboxStatus,
    NodeAttempt,
    NodeAttemptStatus,
    NodeRun,
    NodeRunStatus,
    ResourceRef,
    ResourceRefKind,
    RetryGuarantee,
    WaitingReason,
    WorkflowEvent,
    WorkflowRun,
    WorkflowNodeSpend,
    WorkflowRetainedSpend,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.db.models.workflow_exposure import (
    ExposureAdapter,
    ExposureScheduleKind,
    WorkflowExposure,
    WorkflowWebhookDelivery,
)
from app.db.models.workflow_approval import WorkflowApproval, WorkflowApprovalStatus
from app.db.models.workflow_eval import WorkflowEvalRun, WorkflowStepEval
from app.db.models.workflow_file import WorkflowFile
from app.db.models.app_task import AppTask, AppTaskEvent, AppTaskFile
from app.db.models.workflow_log_alert import WorkflowLogAlertFiring, WorkflowLogAlertRule
from app.db.models.workflow_log_entry import WorkflowLogEntry
from app.db.models.virtual_table_trigger import (
    AdmissionReason,
    AdmissionStatus,
    TableTriggerAdmission,
    VirtualTableTrigger,
    VirtualTableTriggerRevision,
)
from app.db.models.artifact_share_request import ArtifactShareRequest
from app.db.models.channel_binding_request import ChannelBindingRequest
from app.db.models.content_report import ContentReport, MemberBlock

__all__ = [
    "ContentReport",
    "MemberBlock",
    "CustomRole",
    "ConversationEnvironment",
    "ConversationEnvironmentDriver",
    "ProjectResource",
    "EventDelivery",
    "EventDispatch",
    "EventSource",
    "EventSourceCredential",
    "EventSubscription",
    "PersonalContextCache",
    "SolutionInstallation",
    "PortabilityOperation",
    "TaskBoard",
    "TaskLink",
    "PhoneCall",
    "PhoneContact",
    "PhoneEndpoint",
    "ProjectTracking",
    "RoutineDelivery",
    "DiagnosticsIdentity",
    "Visual",
    "ApiKey",
    "BrowserSignIn",
    "BrowserProfile",
    "CodingAccount",
    "PersonalModelKey",
    "PersonalModelGeneration",
    "OrganizationAssistant",
    "ChannelPrompt",
    "FeishuCardEvent",
    "FeishuCardReceipt",
    "ExternalAgent",
    "RoutineFindingRevision",
    "Suggestion",
    "Watch",
    "WhatsAppCustomer",
    "WhatsAppHeldRun",
    "TeamsConversation",
    "OAuthAuthorizationCode",
    "OAuthAuthorizationRequest",
    "OAuthClient",
    "OAuthGrant",
    "OAuthRefreshToken",
    "Artifact",
    "ArtifactFollower",
    "ArtifactMediaType",
    "ArtifactShareRequest",
    "ChannelBindingRequest",
    "ArtifactComment",
    "ArtifactPresence",
    "ArtifactFile",
    "ArtifactRevision",
    "ArtifactVersion",
    "CaseGeneration",
    "CaseKeyDraft",
    "KeyCoverageReport",
    "CaseProposal",
    "CaseScore",
    "Dataset",
    "DatasetCase",
    "DatasetVersion",
    "KnowledgeGapClassification",
    "KnowledgeGapEvalClassification",
    "KnowledgeGapMember",
    "KnowledgeGapTopic",
    "KnowledgeSearch",
    "User",
    "Session",
    "SessionRefreshHistory",
    "Conversation",
    "ConversationMember",
    "CodingTaskChange",
    "ConversationTask",
    "ConversationTurnClaim",
    "Message",
    "ToolCall",
    "ChatFile",
    "MessageRating",
    "MessageReaction",
    "RunOutcomeReport",
    "RAGDocument",
    "RAGDocumentClaim",
    "RAGDocumentGroup",
    "RAGDocumentPicture",
    "RAGImageDescription",
    "RagModelCall",
    "SyncLog",
    "SyncSource",
    "AgentPin",
    "ConversationFavourite",
    "ConversationLastRead",
    "ResourceLastUse",
    "AgentArchiveStop",
    "UsageAggregation",
    "HousekeepingFinding",
    "HousekeepingKeep",
    "HousekeepingMute",
    "HousekeepingPlannedAction",
    "HousekeepingReadDay",
    "HousekeepingSnooze",
    "ConversationShare",
    "ChannelBot",
    "ChannelIdentity",
    "ChannelLinkRequest",
    "ChannelSession",
    "OidcUsername",
    "Organization",
    "OrganizationMember",
    "Invitation",
    "AppAdminAuditLog",
    "AppAdminAuditCheckpoint",
    "KnowledgeBase",
    "CollectionTeardown",
    "UserSlashCommand",
    "DeploymentSettings",
    "DirectoryGroupMapping",
    "DiscordRoleMapping",
    "DashboardLayout",
    "DashboardPreset",
    "UserStatus",
    "McpConnection",
    "McpIdentityKey",
    "McpRegistryServer",
    "McpServerCheck",
    "AgentEmbed",
    "EmbedVisitor",
    "Agent",
    "AgentStatus",
    "AgentVersion",
    "AgentEnvironment",
    "AgentEnvironmentConnection",
    "ConnectionKind",
    "AgentWorkspace",
    "ServiceConnection",
    "SandboxConnection",
    "SandboxOperation",
    "AgentExposure",
    "ChannelObservation",
    "ChannelObservationReceipt",
    "ExposureSurface",
    "AgentTrigger",
    "TriggerAttempt",
    "ScheduleKind",
    "AgentRun",
    "RunManifest",
    "InterceptedToolCall",
    "AuthoringKind",
    "AuthoringRequest",
    "AuthoringStatus",
    "AuthoringTarget",
    "BatchStatus",
    "HunkKind",
    "HunkOrigin",
    "HunkStatus",
    "SpecProposalBatch",
    "SpecProposalHunk",
    "ImprovementIteration",
    "ImprovementMode",
    "ImprovementRun",
    "ImprovementSearchVariant",
    "ImprovementStage",
    "ImprovementStatus",
    "ImprovementVerdict",
    "SearchVariantStatus",
    "StopReason",
    "EvalRun",
    "EvalRunArm",
    "EvalRunCase",
    "EvalRunStatus",
    "EvalRunPurpose",
    "EvalSuite",
    "EvalSuiteResult",
    "EvalSuiteResultStatus",
    "EvalSuiteTrigger",
    "EnvironmentGuard",
    "PromotionOverride",
    "ArmRole",
    "ArmSource",
    "CaseAttemptStatus",
    "InterceptionOutcome",
    "InterceptionReason",
    "IngestionSpend",
    "MLServiceCall",
    "MLCallStatus",
    "PurgedRunSpend",
    "ToolApproval",
    "RunStatus",
    "RunSurface",
    "ApprovalStatus",
    "ModelProfile",
    "OrganizationSecret",
    "PendingSandboxDestroy",
    "BackgroundJob",
    "BackgroundSchedule",
    "BackgroundTaskKind",
    "BackgroundWorker",
    "Project",
    "ProjectFilesystemBinding",
    "ProjectFilesystemLease",
    "ContextFile",
    "ContextProposal",
    "ContextMode",
    "AgentMemoryFile",
    "MemoryClaim",
    "MemoryClaimEvidence",
    "MemoryClaimRevision",
    "MemoryInboxDecision",
    "MemoryInboxRule",
    "MemoryMailEvent",
    "MemoryMailSource",
    "MemoryNoteRevision",
    "MemoryObject",
    "MemoryObjectBackfill",
    "MemoryObjectMerge",
    "SharedMemoryNote",
    "MemoryScopeState",
    "PrimaryConversation",
    "SystemAgentProfile",
    "VirtualTable",
    "VirtualTableCounter",
    "VirtualTableMedia",
    "VirtualTableOutbox",
    "VirtualTableReceipt",
    "VirtualTableRecord",
    "VirtualTableRecordHistory",
    "VirtualTableSchemaVersion",
    "TableColumnFill",
    "TableFillAttempt",
    "TableImport",
    "RecordComment",
    "RecordCommentAnswer",
    "TableView",
    "RunSkillUse",
    "Skill",
    "SkillImprovementIteration",
    "SkillImprovementRun",
    "SkillProposal",
    "ProposalStatus",
    "SkillResource",
    "SkillCheck",
    "SkillCheckAgent",
    "SkillMerge",
    "SkillGitHubSource",
    "SkillVersion",
    "SkillVersionSource",
    "SkillFork",
    "SkillFile",
    "ResourceGrant",
    "RoomCall",
    "RoomMark",
    "RoomPoll",
    "RoomPollVote",
    "RoomScheduledPost",
    "GrantLevel",
    "Group",
    "GroupMember",
    "Visibility",
    "Outcome",
    "OutcomeStatus",
    "Notification",
    "NotificationChannel",
    "NotificationEventType",
    "NotificationDelivery",
    "DeliveryStatus",
    "NotificationChannelPreference",
    "NotificationRoute",
    "RoutineDeviceWait",
    "RoutineHealthObservation",
    "PushSubscription",
    "ApnsDevice",
    "Announcement",
    "Workflow",
    "WorkflowStatus",
    "WorkflowVersion",
    "DispatchOutbox",
    "DispatchOutboxStatus",
    "NodeAttempt",
    "NodeAttemptStatus",
    "NodeRun",
    "NodeRunStatus",
    "ResourceRef",
    "ResourceRefKind",
    "RetryGuarantee",
    "WaitingReason",
    "WorkflowEvent",
    "WorkflowRun",
    "WorkflowNodeSpend",
    "WorkflowRetainedSpend",
    "WorkflowRunMode",
    "WorkflowRunStatus",
    "WorkflowRunTrigger",
    "ExposureAdapter",
    "ExposureScheduleKind",
    "WorkflowExposure",
    "WorkflowWebhookDelivery",
    "WorkflowApproval",
    "WorkflowEvalRun",
    "WorkflowStepEval",
    "WorkflowApprovalStatus",
    "WorkflowFile",
    "AppTask",
    "AppTaskEvent",
    "AppTaskFile",
    "WorkflowLogAlertFiring",
    "WorkflowLogAlertRule",
    "WorkflowLogEntry",
    "AdmissionReason",
    "AdmissionStatus",
    "TableTriggerAdmission",
    "VirtualTableTrigger",
    "VirtualTableTriggerRevision",
    "VoiceCall",
    "GeneratedMedia",
    "GeneratedMediaReservation",
    "VoiceEndReason",
]

from app.db.models.telephony import PhoneCall, PhoneContact, PhoneEndpoint

from app.db.models.event_source import (
    EventDelivery,
    EventDispatch,
    EventSource,
    EventSourceCredential,
    EventSubscription,
)
from app.db.models.chatgpt_registration import ChatGPTRegistration as ChatGPTRegistration

from app.db.models.project_resource import ProjectResource

from app.db.models.conversation_environment import (
    ConversationEnvironment,
    ConversationEnvironmentDriver,
)
