"""An explicit `null` on an update must never reach a `NOT NULL` column.

`model_dump(exclude_unset=True)` keeps a field that was **explicitly set to
`None`**. On an `*Update` schema every field is `X | None` because `None` means
"not provided" - so a client sending `{"name": null}` has provided one, the `None`
survives the dump, reaches `setattr` and hits the column. The API's own types say
the request is legal and the answer is a 500 naming a database constraint (#637).

Twenty-four such pairs existed across eleven schemas. They were not twenty-four
bugs: they were one missing function, `db.updates.writable`, because the
alternative is a hand-kept list of field names per service - `agent_embed.py` had
exactly that, five names long - and a new optional field is then a new crash
nobody notices for months.

So this file is a gate rather than a report. What it holds shut is the *next*
optional field, added by somebody who never read the issue:

1. every `*Update` schema is declared here against the row it writes, so a new one
   cannot arrive unnoticed;
2. for every declared pair, `writable` drops each null a column refuses and keeps
   each null a column allows - asserted over the real schemas, not an example;
3. no service dumps an update schema itself, which is the only way to get back to
   the shape this replaced.
"""

import importlib
import pkgutil
import re
import types
from pathlib import Path
from typing import Any, Union, get_args, get_origin

import pytest
from pydantic import BaseModel
from sqlalchemy.orm import DeclarativeBase

import app.schemas as schemas_package
from app.db.models.agent_embed import AgentEmbed
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.artifact import Artifact
from app.db.models.channel_bot import ChannelBot
from app.db.models.context import ContextFile
from app.db.models.conversation import Conversation
from app.db.models.conversation_share import ConversationShare
from app.db.models.credential import ModelProfile
from app.db.models.custom_role import CustomRole
from app.db.models.dashboard_layout import DashboardLayout
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.eval_suite import EvalSuite
from app.db.models.event_source import EventSource
from app.db.models.group import Group, GroupMember
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.memory import AgentMemoryFile
from app.db.models.memory_claim import MemoryInboxRule, MemorySourceAuthority
from app.db.models.notification_route import NotificationRoute
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_assistant import OrganizationAssistant
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.project import Project
from app.db.models.record_comment import RecordComment
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.service_connection import ServiceConnection
from app.db.models.session import Session
from app.db.models.skill import Skill, SkillResource
from app.db.models.skill_version import SkillFork
from app.db.models.sync_source import SyncSource
from app.db.models.system_agent_profile import SystemAgentProfile
from app.db.models.table_view import TableView
from app.db.models.user import User
from app.db.models.user_slash_command import UserSlashCommand
from app.db.models.user_status import UserStatus
from app.db.models.virtual_table import VirtualTable
from app.db.models.virtual_table_trigger import VirtualTableTrigger
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow
from app.db.models.workflow_exposure import WorkflowExposure
from app.db.models.workflow_log_alert import WorkflowLogAlertRule
from app.db.updates import cleared, writable
from app.schemas.agent import AgentDraftUpdate, ApplyShippedAgentUpdate, ShippedAgentUpdate
from app.schemas.agent_embed import EmbedUpdate
from app.schemas.agent_environment import EnvironmentUpdate
from app.schemas.agent_exposure import ExposureUpdate
from app.schemas.agent_presence import AgentPinUpdate
from app.schemas.agent_trigger import TriggerUpdate
from app.schemas.app_task import ProjectFilingUpdate
from app.schemas.artifact import (
    ArtifactAutoConsentUpdate,
    ArtifactOwnerUpdate,
    ArtifactPublicLinkUpdate,
    ArtifactUpdate,
)
from app.schemas.assistant import AssistantUpdate
from app.schemas.channel_bot import ChannelBotUpdate
from app.schemas.coding_account import CodingAccountUpdate
from app.schemas.console_dashboard import OrganizationDashboardUpdate
from app.schemas.console_experience import ConsoleExperienceUpdate
from app.schemas.console_presentation import RoleConsoleUpdate
from app.schemas.context import ContextFileUpdate
from app.schemas.conversation import ConversationUpdate
from app.schemas.conversation_share import ConversationShareUpdate
from app.schemas.custom_role import CustomRoleUpdate
from app.schemas.dashboard_layout import DashboardLayoutUpdate
from app.schemas.dataset import DatasetCaseUpdate, DatasetUpdate
from app.schemas.deployment_settings import DeploymentSettingsUpdate
from app.schemas.eval_suite import EvalSuiteUpdate
from app.schemas.event_source import EventSourceUpdate
from app.schemas.group import GroupLeadUpdate, GroupUpdate
from app.schemas.housekeeping import (
    HousekeepingSettingsUpdate,
    _AutoRevokeUpdate,
    _DeleteAfterUpdate,
    _MemberInactiveUpdate,
    _MemberRemovalUpdate,
    _RuleUpdate,
    _SwitchUpdate,
)
from app.schemas.knowledge_base import KnowledgeBaseUpdate
from app.schemas.mcp_connection import (
    McpConnectionUpdate,
    OrgMcpConnectionUpdate,
    PortalPollIntervalUpdate,
)
from app.schemas.memory import (
    MemoryInboxRuleUpdate,
    MemoryNoteAutoUpdate,
    MemoryNoteUpdate,
    MemorySourceAuthorityUpdate,
)
from app.schemas.model_profile import ModelProfileUpdate
from app.schemas.notification import (
    NotificationPreferenceBatchUpdate,
    NotificationPreferenceUpdate,
)
from app.schemas.notification_route import NotificationRouteUpdate
from app.schemas.onboarding import OnboardingScopeUpdate, OnboardingUpdate
from app.schemas.organization import OrganizationMemberUpdate, OrganizationUpdate
from app.schemas.presence import StatusUpdate
from app.schemas.project import ProjectUpdate
from app.schemas.project_resource import ProjectEntrypointUpdate
from app.schemas.push import ApnsKeyUpdate, PushFocusUpdate, PushPreferencesUpdate
from app.schemas.resource_grant import VisibilityUpdate
from app.schemas.retention import RetentionUpdate
from app.schemas.room import RoomUpdate
from app.schemas.routine_access import RoutineAccessUpdate
from app.schemas.sandbox_connection import SandboxConnectionUpdate
from app.schemas.scoring import DatasetScoringUpdate, JudgeScorerUpdate
from app.schemas.secret import SecretUpdate
from app.schemas.service_connection import ServiceConnectionUpdate
from app.schemas.session import SessionAppUpdate
from app.schemas.skill import SkillResourceUpdate, SkillUpdate
from app.schemas.skill_github import GitHubUpdate
from app.schemas.skill_version import SkillForkUpdate
from app.schemas.sync_source import SyncSourceUpdate
from app.schemas.system_agent import SystemAgentUpdate
from app.schemas.table_view import TableViewUpdate
from app.schemas.task import TaskUpdate
from app.schemas.user import AdminAddressConfirmationUpdate, CurrentUserUpdate, UserUpdate
from app.schemas.user_slash_command import UserSlashCommandUpdate
from app.schemas.virtual_table import (
    RecordCommentUpdate,
    RecordUpdate,
    SchemaUpdate,
    TableUpdate,
)
from app.schemas.virtual_table_trigger import TableTriggerUpdate
from app.schemas.watch import WatchUpdate
from app.schemas.workflow import WorkflowActiveUpdate, WorkflowDraftUpdate, WorkflowUpdate
from app.schemas.workflow_exposure import WorkflowExposureUpdate
from app.schemas.workflow_log_alert import WorkflowLogAlertUpdate

# Which row each `*Update` schema writes, and `None` where it writes no single
# one. Declared by hand because nothing in the code says it: the pairing lives in
# a service, three call frames from either end. `None` is a claim as much as a
# model is - `AgentDraftUpdate` and `WorkflowDraftUpdate` write a JSONB spec or
# graph directly (their service builds `update_data` itself; neither ever dumps
# the schema), `VisibilityUpdate` writes
# a column plus grant rows, and `NotificationPreferenceUpdate` writes one exact
# `(user_id, event_type, channel)` upsert whose three fields are all required
# (#1598, Decision 4) rather than an optional-field partial patch through
# `writable` - so a schema whose fields *are* columns must not be parked there
# to silence the gate. `RecordUpdate` writes cells of one JSONB document, merged
# and validated per column type by the table service, and `SchemaUpdate` appends
# a schema-version row from a full column list rather than patching one.
UPDATE_TARGETS: dict[type[BaseModel], type[DeclarativeBase] | None] = {
    AgentDraftUpdate: None,
    # A required flag inserts or deletes a pin row rather than patching columns.
    AgentPinUpdate: None,
    # A diff response and a revision precondition, not partial row updates.
    ShippedAgentUpdate: None,
    ApplyShippedAgentUpdate: None,
    # Coding account and task updates merge credential/config or typed record cells, not row columns.
    CodingAccountUpdate: None,
    # `preferences` and `reminders` merge/clear the member's nullable JSONB overrides.
    ConsoleExperienceUpdate: OrganizationMember,
    # Nested role policies replace or clear typed JSONB values, not individual row columns.
    OrganizationDashboardUpdate: None,
    RoleConsoleUpdate: None,
    TaskUpdate: None,
    # `name` is written to the room's `title`; a null for any field is refused by name.
    RoomUpdate: Conversation,
    NotificationRouteUpdate: NotificationRoute,
    # Sets `auto_consent` from `enabled`; `confirmed` is checked and audited, never stored.
    ArtifactAutoConsentUpdate: Artifact,
    # Sets `owner_user_id` from `user_id` (`artifact_ownership.change_owner`).
    ArtifactOwnerUpdate: Artifact,
    ApnsKeyUpdate: DeploymentSettings,
    ArtifactPublicLinkUpdate: Artifact,
    # The organization's assistant row; the agent itself is edited in the Builder.
    AssistantUpdate: OrganizationAssistant,
    ArtifactUpdate: Artifact,
    # Sets or removes a workflow key inside Artifact.task_destinations JSONB.
    ProjectFilingUpdate: None,
    ChannelBotUpdate: ChannelBot,
    ContextFileUpdate: ContextFile,
    DatasetCaseUpdate: DatasetCase,
    # Merged into the stored scoring, a JSONB document, and validated whole there.
    DatasetScoringUpdate: None,
    DatasetUpdate: Dataset,
    EvalSuiteUpdate: EvalSuite,
    EventSourceUpdate: EventSource,
    JudgeScorerUpdate: None,
    # Merged per rule type into the organization's `housekeeping_settings` JSONB.
    HousekeepingSettingsUpdate: None,
    _RuleUpdate: None,
    _DeleteAfterUpdate: None,
    _AutoRevokeUpdate: None,
    _MemberInactiveUpdate: None,
    _MemberRemovalUpdate: None,
    _SwitchUpdate: None,
    ConversationUpdate: Conversation,
    # Sets `permission` on one share (`conversation_share.change_permission`).
    ConversationShareUpdate: ConversationShare,
    DashboardLayoutUpdate: DashboardLayout,
    DeploymentSettingsUpdate: DeploymentSettings,
    EmbedUpdate: AgentEmbed,
    EnvironmentUpdate: AgentEnvironment,
    ExposureUpdate: AgentExposure,
    GroupUpdate: Group,
    GroupLeadUpdate: GroupMember,
    KnowledgeBaseUpdate: KnowledgeBase,
    ServiceConnectionUpdate: ServiceConnection,
    SystemAgentUpdate: SystemAgentProfile,
    McpConnectionUpdate: McpConnection,
    MemoryNoteUpdate: AgentMemoryFile,
    MemoryNoteAutoUpdate: AgentMemoryFile,
    MemoryInboxRuleUpdate: MemoryInboxRule,
    # A null workflow ID deletes the authority row rather than patching its foreign key.
    MemorySourceAuthorityUpdate: MemorySourceAuthority,
    ModelProfileUpdate: ModelProfile,
    NotificationPreferenceUpdate: None,
    # Several of those pairs at once, each written as the single update does.
    NotificationPreferenceBatchUpdate: None,
    OrgMcpConnectionUpdate: McpConnection,
    OrganizationMemberUpdate: OrganizationMember,
    # Renames goal and maps dismissed to a timestamp; repository tests pin explicit-null behaviour.
    OnboardingUpdate: OrganizationMember,
    # A scoped command maps completion to timestamps on deployment, organization,
    # or member rows; it has no single column-patch target.
    OnboardingScopeUpdate: None,
    CustomRoleUpdate: CustomRole,
    OrganizationUpdate: Organization,
    PortalPollIntervalUpdate: McpConnection,
    ProjectUpdate: Project,
    # Selects or clears a flag across the project's workflow membership rows.
    ProjectEntrypointUpdate: None,
    # Both fields are required: an edit replaces the body and resolves the mentions.
    RecordCommentUpdate: RecordComment,
    RecordUpdate: None,
    # Both patch keys within Session.push_preferences JSONB, not columns by name.
    PushFocusUpdate: None,
    PushPreferencesUpdate: None,
    RetentionUpdate: Organization,
    # Replaces a routine's whole access review, one JSONB document in
    # AgentTrigger.approved_sources validated by the access service, not columns.
    RoutineAccessUpdate: None,
    SandboxConnectionUpdate: SandboxConnection,
    SchemaUpdate: None,
    SecretUpdate: OrganizationSecret,
    # The caller's own session row, labelled with the app it runs in (#2305).
    SessionAppUpdate: Session,
    # GitHubUpdate describes a pending diff in the read response and writes no row.
    GitHubUpdate: None,
    SkillForkUpdate: SkillFork,
    SkillResourceUpdate: SkillResource,
    SkillUpdate: Skill,
    # Replaces the caller's whole Focus or Away row in the active organization (#3902).
    StatusUpdate: UserStatus,
    SyncSourceUpdate: SyncSource,
    TableUpdate: VirtualTable,
    TableTriggerUpdate: VirtualTableTrigger,
    TableViewUpdate: TableView,
    TriggerUpdate: AgentTrigger,
    UserSlashCommandUpdate: UserSlashCommand,
    UserUpdate: User,
    CurrentUserUpdate: User,
    # Sets or clears `email_verified_at` from `confirmed`.
    AdminAddressConfirmationUpdate: User,
    VisibilityUpdate: None,
    WorkflowDraftUpdate: None,
    # Switches whichever trigger row the workflow has: an exposure or a table trigger.
    WorkflowActiveUpdate: None,
    WorkflowUpdate: Workflow,
    WorkflowExposureUpdate: WorkflowExposure,
    WorkflowLogAlertUpdate: WorkflowLogAlertRule,
    WatchUpdate: Watch,
}

# What is left, and none of it writes a row. `ingestion_config` merges two Pydantic
# models - `exclude_unset` doing exactly what it is for - as `scoring` merges a
# grading change into the stored scoring before validating it whole; `rag_document` puts an
# override into a JSONB payload, where a null is a value the column can hold.
# `voice/transport` serializes a call's server frame for the socket, so a field the
# frame was not built with stays off the wire; there is no row and no `over`.
_DUMP_EXEMPT = {
    # MCP merges capability bindings inside a JSONB spec, not nullable row
    # columns. Explicit null clears a secret reference; omitted fields must
    # preserve it. The draft API owns validation and persistence of the spec.
    "app/services/platform_mcp/_tools.py",
    # HTTP transport must preserve omitted versus explicit null fields. The
    # target API services apply writable before changing database columns.
    "app/services/platform_mcp/_lifecycle.py",
    "app/services/platform_mcp/_administration.py",
    # This route projects the narrow preferences DTO into UserUpdate, preserving
    # omitted fields. UserService.update applies writable before persistence.
    "app/api/routes/v1/users.py",
    "app/services/ingestion_config.py",
    "app/services/scoring.py",
    # Dataset helper patches merge a nested JSON document after writable filters
    # row columns. Explicit null resets its model/instructions; omission keeps it.
    "app/services/dataset.py",
    "app/services/rag_document.py",
    "app/services/voice/transport.py",
}

# `exclude_unset=True` anywhere in the call, not `model_dump(exclude_unset=True)`
# literally. The narrow pattern was the first version and it had a hole exactly the
# size of one keyword argument: `model_dump(exclude_unset=True,
# exclude={"clear_allowed_tools"})` in `mcp_connection.py` matched nothing, so two
# services went on writing nulls to `NOT NULL` columns behind a green gate.
_DUMP = re.compile(r"exclude_unset=True")


def _optional(annotation: Any) -> bool:
    return get_origin(annotation) in (Union, types.UnionType) and type(None) in get_args(annotation)


def _import_all(package: types.ModuleType) -> None:
    for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        importlib.import_module(module.name)


def _every_update_schema() -> set[type[BaseModel]]:
    _import_all(schemas_package)
    found: set[type[BaseModel]] = set()
    for module in pkgutil.walk_packages(schemas_package.__path__, schemas_package.__name__ + "."):
        for name, obj in vars(importlib.import_module(module.name)).items():
            if isinstance(obj, type) and issubclass(obj, BaseModel) and name.endswith("Update"):
                found.add(obj)
    return found


def _pairs() -> list[tuple[type[BaseModel], type[DeclarativeBase]]]:
    return [(schema, model) for schema, model in UPDATE_TARGETS.items() if model is not None]


class TestEveryUpdateSchemaIsAccountedFor:
    def test_nothing_new_arrives_unnoticed(self) -> None:
        """A schema absent from the map is a write nobody has checked."""
        undeclared = sorted(
            schema.__name__ for schema in _every_update_schema() - set(UPDATE_TARGETS)
        )

        assert not undeclared, (
            f"`*Update` schemas nothing declares a target for: {undeclared} - add the "
            "model whose row they write, or `None` with the reason they write no "
            "single one"
        )

    def test_nothing_stale_is_left_behind(self) -> None:
        """A schema that was deleted must lose its entry, or the map reads as a
        promise about something that no longer exists."""
        stale = sorted(schema.__name__ for schema in set(UPDATE_TARGETS) - _every_update_schema())

        assert not stale, f"the map names schemas that no longer exist: {stale}"

    def test_the_sweep_can_find_a_schema_at_all(self) -> None:
        """Without this the two tests above pass by discovering nothing."""
        assert EmbedUpdate in _every_update_schema()

    def test_a_target_that_is_none_is_a_claim_and_not_a_parking_space(self) -> None:
        """The one hole the map has, named rather than left implicit: a `None` entry
        says "this writes no single row", and nothing here can prove it. What can be
        checked is the weaker thing - that such a schema has no field which is a
        column on a model of the same-ish name - and it is not worth the guesswork.
        So this test only pins the ones that exist today, so a next one has to
        be argued for in a diff rather than added quietly.
        """
        assert {schema.__name__ for schema, model in UPDATE_TARGETS.items() if model is None} == {
            "AgentDraftUpdate",
            "AgentPinUpdate",
            "ShippedAgentUpdate",
            "GitHubUpdate",
            "ApplyShippedAgentUpdate",
            "DatasetScoringUpdate",
            "JudgeScorerUpdate",
            "CodingAccountUpdate",
            "TaskUpdate",
            "NotificationPreferenceUpdate",
            "NotificationPreferenceBatchUpdate",
            "OnboardingScopeUpdate",
            "RecordUpdate",
            "SchemaUpdate",
            "PushFocusUpdate",
            "PushPreferencesUpdate",
            "VisibilityUpdate",
            "WorkflowDraftUpdate",
            "WorkflowActiveUpdate",
            "ProjectEntrypointUpdate",
            "ProjectFilingUpdate",
            "OrganizationDashboardUpdate",
            "RoleConsoleUpdate",
            "HousekeepingSettingsUpdate",
            "_RuleUpdate",
            "_DeleteAfterUpdate",
            "_AutoRevokeUpdate",
            "_MemberInactiveUpdate",
            "_MemberRemovalUpdate",
            "_SwitchUpdate",
            "RoutineAccessUpdate",
        }


class TestANullIsDroppedWhereTheColumnRefusesIt:
    @pytest.mark.parametrize(("schema", "model"), _pairs(), ids=lambda arg: arg.__name__)
    def test_no_optional_field_can_write_null_to_a_not_null_column(
        self, schema: type[BaseModel], model: type[DeclarativeBase]
    ) -> None:
        """The gate, over the real schemas rather than an example of one.

        Every optional field is set to `null` at once - which is the request a
        client makes one field at a time - and what comes back must name no column
        that would refuse it.
        """
        optional = [
            field for field, info in schema.model_fields.items() if _optional(info.annotation)
        ]
        if not optional:
            pytest.skip("no optional field, so no null to send")
        columns = model.__table__.columns

        # `model_construct`, not `model_validate`: the payload is every optional
        # field at once, and some schemas have a *required* field beside them
        # (`OrganizationMemberUpdate.role`) that this request would not carry. What
        # is under test is the dropping, and `_fields_set` is what `exclude_unset`
        # reads - so this is the shape of the request without inventing the rest of
        # one.
        sent = schema.model_construct(_fields_set=set(optional), **dict.fromkeys(optional))

        written = writable(sent, over=model)

        refused = sorted(
            field
            for field, value in written.items()
            if value is None and (column := columns.get(field)) is not None and not column.nullable
        )
        assert not refused, (
            f"{schema.__name__} would write null to NOT NULL columns on {model.__name__}: {refused}"
        )

    def test_a_null_a_column_allows_is_kept(self) -> None:
        """The other half, and the reason this is not `exclude_none`: clearing a
        nullable column is a legitimate request, and dropping every null would make
        "remove the description" silently do nothing."""
        written = writable(
            SecretUpdate.model_validate({"description": None}), over=OrganizationSecret
        )

        assert written == {"description": None}

    def test_a_field_that_is_not_a_column_is_passed_through(self) -> None:
        """A service renaming one on the way to the row - `password` becoming
        `hashed_password` - does that after this, so dropping what it does not
        recognise would take the value away before the service ever saw it."""
        written = writable(UserUpdate.model_validate({"password": "hunter22"}), over=User)

        assert written == {"password": "hunter22"}

    def test_a_field_nobody_set_is_absent_either_way(self) -> None:
        assert writable(ConversationUpdate.model_validate({}), over=Conversation) == {}


class TestNothingDumpsAnUpdateItself:
    @pytest.mark.parametrize("package", ["services", "api"])
    def test_the_shape_this_replaced_is_gone(self, package: str) -> None:
        """The only way back to the crash is to write the dump by hand again.

        A grep rather than a type: `exclude_unset` is correct in general and wrong
        only when its result is written to a row, and nothing in the types can tell
        those apart. What the guard can say is that every caller goes through
        `writable`, which reads the column.

        `api` as well as `services`, because the first version of this read services
        alone and `skills.py` dumped in the **route** - so `PATCH /skills/{id}` with
        `{"description": null}` still reached a `NOT NULL` column, which is the whole
        of #637 in the one layer the guard was not looking at.
        """
        root = Path(__file__).resolve().parent.parent
        searched = root / "app" / package
        offenders = sorted(
            str(path.relative_to(root))
            for path in searched.rglob("*.py")
            if str(path.relative_to(root)) not in _DUMP_EXEMPT
            and _DUMP.search(path.read_text(encoding="utf-8"))
        )

        assert not offenders, (
            f"dumping an update schema by hand: {offenders} - use "
            "`app.db.updates.writable`, which drops the nulls the columns refuse"
        )

    def test_the_exemption_still_names_something_real(self) -> None:
        """A stale exemption is a hole with a comment over it."""
        root = Path(__file__).resolve().parent.parent
        for exempt in _DUMP_EXEMPT:
            assert _DUMP.search((root / exempt).read_text(encoding="utf-8")), (
                f"{exempt} no longer dumps anything - drop it from the exemptions"
            )


class TestWhereANullMeansSomethingOtherThanNothing:
    """Two fields where dropping the null is the wrong answer, and one shape for both.

    `writable` drops it, which is right for a column that cannot hold one - the row
    keeps what it had. But "the row keeps what it had" is not always what the caller
    asked for, and the two exceptions are worth naming because both were *found* by
    this conversion breaking them rather than by reading:

    *Reset.* `EmbedUpdate.config` has defaults worth returning to, so dropping the
    key answered "put the look back" by doing nothing at all.

    *Refuse.* An environment is always pinned, so `version_id: null` is a request
    with no valid meaning - and dropping it turned the sentence saying so into
    "Nothing to change", which is true of the row and useless to whoever asked.

    Which of the three a field wants is a judgement `writable` cannot make. What it
    can do is make the judgement visible: a service that needs one calls `cleared`,
    and a reader sees the exception beside the rule.
    """

    def test_a_field_somebody_set_to_null_reads_as_cleared(self) -> None:
        assert cleared(EmbedUpdate.model_validate({"config": None}), "config") is True

    def test_a_field_nobody_mentioned_does_not(self) -> None:
        """The distinction `exclude_unset` is built on, asked directly: absent and
        explicitly null are different requests."""
        assert cleared(EmbedUpdate.model_validate({}), "config") is False

    def test_a_field_set_to_a_value_does_not_either(self) -> None:
        assert cleared(ConversationUpdate.model_validate({"title": "Q3"}), "title") is False
