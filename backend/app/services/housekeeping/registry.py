"""Every rule the nightly pass evaluates."""

from collections.abc import Sequence

from app.services.housekeeping.access_rules import ApiKeyUnused, SecretUnreferenced
from app.services.housekeeping.agent_rules import AgentArchivedBindings, AgentUnused
from app.services.housekeeping.channel_rules import BotUnused
from app.services.housekeeping.eval_rules import EvalScheduleUnchanged
from app.services.housekeeping.knowledge_rules import (
    KnowledgeNoopSync,
    KnowledgeSyncCadence,
    KnowledgeUnsearched,
)
from app.services.housekeeping.mcp_rules import McpPersonalUnused, McpUnused
from app.services.housekeeping.member_rules import MemberInactive
from app.services.housekeeping.model_rules import AgentExpensiveModel, ModelProfileUnused
from app.services.housekeeping.routine_rules import (
    RoutineCadence,
    RoutinePaused,
    RoutineUnchanged,
    RoutineUnread,
)
from app.services.housekeeping.rules import ArchivedLong, Rule, UnpublishedAgentDraft
from app.services.housekeeping.skill_rules import ForkUnused, SkillUnused
from app.services.housekeeping.workflow_rules import UnpublishedWorkflowDraft, WorkflowUnused

RULES: Sequence[Rule] = (
    ArchivedLong(),
    UnpublishedAgentDraft(),
    AgentUnused(),
    AgentArchivedBindings(),
    AgentExpensiveModel(),
    UnpublishedWorkflowDraft(),
    WorkflowUnused(),
    RoutineUnread(),
    RoutinePaused(),
    RoutineCadence(),
    RoutineUnchanged(),
    KnowledgeUnsearched(),
    KnowledgeSyncCadence(),
    KnowledgeNoopSync(),
    SkillUnused(),
    ForkUnused(),
    McpUnused(),
    McpPersonalUnused(),
    BotUnused(),
    ApiKeyUnused(),
    SecretUnreferenced(),
    EvalScheduleUnchanged(),
    ModelProfileUnused(),
    MemberInactive(),
)
RULES_BY_KEY: dict[str, Rule] = {rule.key: rule for rule in RULES}
