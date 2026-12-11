"""Inputs and outcomes of authorization policies owned by the engine."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from app.core.permissions import Perm
from app.db.models.knowledge_base import KnowledgeBase


class Execution(StrEnum):
    REQUEST = "request"
    JOB = "job"


class Credential(StrEnum):
    SESSION = "session"
    API_KEY = "api_key"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Principal:
    """Facts about a named subject at this check, not their effective permissions."""

    subject_id: UUID
    organization_id: UUID
    active_member_role: str | None
    account_is_app_admin: bool
    execution: Execution
    credential: Credential
    impersonator_id: UUID | None
    key_scopes: frozenset[Perm] | None
    deployment_admin_granted: bool


class Action(StrEnum):
    REQUEST_GAP_CLASSIFICATION = "knowledge_gaps:request_classification"
    CLASSIFY_GAPS = "knowledge_gaps:classify"
    COLLECTIONS_VIEW = "collections:view"
    COLLECTIONS_EDIT = "collections:edit"


@dataclass(frozen=True, slots=True)
class KnowledgeBaseTarget:
    knowledge_base_id: UUID
    row: KnowledgeBase | None


class Reason(StrEnum):
    ALLOWED = "allowed"
    NO_ACTIVE_MEMBER = "no_active_member"
    RUNS_VIEW = "runs_view"
    SESSION_REQUIRED = "session_required"
    KB_NOT_FOUND = "kb_not_found"


@dataclass(frozen=True, slots=True)
class Decision:
    reason: Reason

    @property
    def allowed(self) -> bool:
        return self.reason is Reason.ALLOWED
