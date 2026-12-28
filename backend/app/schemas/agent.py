"""Schemas for the agent registry and the tool catalog."""

import hashlib
import json
import unicodedata
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, computed_field, field_validator

from app.agents.ask_user import QuestionItem
from app.agents.capabilities import CapabilityToolInfo
from app.agents.spec import (
    AgentSpec,
    CapabilityBindingSpec,
    DelegationMode,
    SpecialistSpec,
    StarterIcons,
    StarterTitles,
)
from app.core.secret_kinds import SecretRequirement
from app.db.models.agent import AgentKind
from app.db.models.agent_run import PartialReason, RunStatus
from app.db.models.resource_grant import Visibility
from app.schemas.base import BaseSchema
from app.schemas.conversation import ChatPerson
from app.schemas.mcp_connection import McpPersonalField
from app.schemas.promotion_gate import PromotionOverrideRead
from app.schemas.resource_grant import AudienceChoice

# The longest a single category/tag may be, matching the `String(32)` array
# column that stores it. Measured on the *folded* value, since `casefold()` can
# expand text.
LABEL_MAX_LENGTH = 32
# How many of each facet an agent may carry - a discovery aid, not a taxonomy.
MAX_CATEGORIES = 10
MAX_TAGS = 20


def _fold_labels(values: list[str]) -> list[str]:
    """Canonicalize discovery labels: trim, fold case, drop empties, dedupe.

    The pure value-shaping core both entry points share. In order: collapse
    internal whitespace runs to one space and trim, NFC-normalize, fold case with
    `str.casefold()`, then NFC-normalize *again* so visually identical spellings
    (composed vs. decomposed, the full Unicode case map) become one canonical
    form the plain GIN index can match, drop anything empty after trimming, and
    de-duplicate preserving first-seen order. Idempotent: re-folding a folded
    list changes nothing.

    `casefold()` rather than `lower()` because `lower()` leaves `"ß"`/`"ss"` and
    NFC/NFD variants distinct, splitting one tag into several. The second
    normalization matters because `casefold()` can itself produce a decomposed
    sequence even from NFC input - Greek `"ΐ"` folds to a byte-distinct but
    canonically equivalent spelling depending on which precomposed or combining
    form of the letter it started from - so skipping it leaves two case-fold
    outputs that array-overlap compares as different strings.
    """
    seen: dict[str, None] = {}
    for value in values:
        collapsed = " ".join(value.split())
        if not collapsed:
            continue
        folded = unicodedata.normalize("NFC", unicodedata.normalize("NFC", collapsed).casefold())
        if folded not in seen:
            seen[folded] = None
    return list(seen)


def normalize_labels_strict(values: list[str]) -> list[str]:
    """Fold labels for the write path, raising on an item too long to store.

    Called inside a Pydantic `field_validator`, so a `ValueError` surfaces as a
    clean 422 rather than reaching the `String(32)` column as a database error.
    The length check is on the final folded value that will actually be stored,
    not the trimmed input, because `casefold()` can expand text (`"ß"` -> `"ss"`):
    a 32-char input can fold past the column width.
    """
    folded = _fold_labels(values)
    for label in folded:
        if len(label) > LABEL_MAX_LENGTH:
            raise ValueError(
                f"A category or tag may be at most {LABEL_MAX_LENGTH} characters after "
                f"normalization; {label!r} is {len(label)}."
            )
    return folded


def normalize_labels_query(values: list[str], *, max_items: int) -> list[str] | None:
    """Fold labels for the filter path: tolerant, bounded, never raising.

    A bad or oversized discovery query param should quietly narrow the result on
    that item, not 400 the page. So an over-length item is **dropped** (measured
    on the same folded value the write path checks) rather than raised on, and
    never truncated - truncating could turn an invalid label into a
    valid-but-unintended match. The folded, de-duplicated list is then capped to
    `max_items`, the same bound the write path enforces, so a runaway filter is
    trimmed rather than executed. The cap is a parameter because the one helper
    cannot otherwise know it is folding categories (10) or tags (20).

    Returns `None`, not `[]`, when the caller supplied at least one non-blank
    value and every one of them was dropped for being too long: that facet is
    unsatisfiable (no stored label can be over the column width), which the
    caller must treat as "match nothing" rather than "no predicate" - the two
    read the same as an empty list, but only a blank/absent facet means the
    latter.
    """
    folded = _fold_labels(values)
    kept = [label for label in folded if len(label) <= LABEL_MAX_LENGTH]
    if folded and not kept:
        return None
    return kept[:max_items]


class LocalCodingAgent(BaseSchema):
    """A coding agent an agent's published version runs on the person's computer."""

    harness: Literal["claude_code", "codex"]
    access: Literal["edit", "read_only"]


class PublishedCodingAgent(BaseSchema):
    """A published version's coding agent binding: which harness, where, how far.

    Defaults mirror the capability's own, so a binding that left a field out reads
    as it runs.
    """

    harness: Literal["claude_code", "codex"] = "claude_code"
    runs_on: Literal["sandbox", "personal_sandbox", "this_computer"] = "sandbox"
    access: Literal["edit", "read_only"] = "edit"


class PublishedModel(BaseSchema):
    """The model an agent's published version runs on.

    Enough for the chat's model picker to open showing what the conversation is
    on and to offer a way back to it after an override: the profile's id (what an
    override is set to), its provider, the model id, and the label a person reads.
    """

    profile_id: UUID
    provider: str
    model: str
    label: str


class AgentRead(BaseSchema):
    """An agent as the Builder lists it."""

    id: UUID
    slug: str
    name: str
    is_starter: bool = Field(
        default=False, description="Listing marker for the authentic shipped AgenticOS starter."
    )
    setup_required: bool = Field(
        default=False,
        description=(
            "Listing marker: a chat turn to this agent gets setup guidance rather than a run "
            "until a model is chosen - the never-published starter or enabled Architect, or "
            "the starter published without a model. Not a grant of draft execution."
        ),
    )
    description: str | None = None
    status: str
    visibility: str
    owner_user_id: UUID | None = None
    current_version_id: UUID | None = None
    system_key: str | None = Field(
        default=None,
        description=(
            "Set on an agent the platform seeded and starts itself - `eval_judge` for "
            "the default eval judge. It is edited and shared like any agent."
        ),
    )
    kind: AgentKind = Field(
        default=AgentKind.AGENT,
        description=(
            "`judge` for an agent that grades evals, `drafter` for the one that drafts a "
            "knowledge gap's missing content, `generator` for the one that drafts dataset "
            "cases and `classifier` for the one that reads answers for knowledge gaps: "
            "only the platform runs them, and the console lists them apart, without "
            "chat, channels or delegation."
        ),
    )
    workflow_id: UUID | None = Field(
        default=None,
        description=(
            "The workflow whose step configures this agent, when one does. Such an "
            "agent is changed in that step, never here, and is not in the catalog."
        ),
    )
    a2a_enabled: bool = Field(
        default=False,
        description=(
            "Whether other systems may reach this agent over A2A: its card at "
            "/a2a/{id}/.well-known/agent-card.json, its tasks at /a2a/{id} (#2092)."
        ),
    )
    has_avatar: bool = Field(
        default=False,
        description=(
            "Whether GET /agents/{id}/avatar will answer with an image. The storage path "
            "itself is never sent: it is a server-side location, and a client that had it "
            "would be holding a second, unchecked way to name the file."
        ),
    )
    avatar_color: int | None = Field(
        default=None,
        description=(
            "Chosen default-avatar colour, slot 1-10; null is auto (derived from the id). "
            "Only shown when the agent has no picture. A display choice, not the spec."
        ),
    )
    categories: list[str] = Field(
        description=(
            "Editable, org-local discovery categories, normalized (trimmed, case-folded, "
            "de-duplicated) and stored on the row - not part of the spec, so retagging "
            "needs no publish. Required, not defaulted: both array columns are NOT NULL, "
            "so a missing value means a hand-built path forgot them rather than 'none'."
        ),
    )
    tags: list[str] = Field(
        description=(
            "Editable, org-local discovery tags, normalized the same way as categories. "
            "Required for the same reason - a false empty list would hide a regression."
        ),
    )
    shared_user_count: int = Field(
        default=0,
        description=(
            "How many members hold an explicit grant on this agent. Filled by the "
            "listing, which is the one place a card says 'shared with 3'; write "
            "endpoints answer with the default rather than paying a count nobody reads."
        ),
    )
    my_departments: list[str] = Field(
        default_factory=list,
        description="Departments the current member belongs to that have a grant on this resource.",
    )
    shared_groups: list[str] = Field(
        default_factory=list,
        description=(
            "The groups this agent is shared with, by name - the departments it "
            "belongs to. Filled by the listing, same bargain as shared_user_count."
        ),
    )
    channels: list[str] = Field(
        default_factory=list,
        description=(
            "Surfaces with an active binding - 'slack', 'telegram', 'mattermost', 'teams', 'discord', 'whatsapp'. "
            "Filled by the listing, same bargain as shared_user_count."
        ),
    )
    budget_monthly_usd: float | None = Field(
        default=None,
        description=(
            "The published version's monthly cap - the one the runner actually "
            "enforces, read off the frozen spec rather than the draft, which may "
            "promise a different number than the agent runs under. Null for a "
            "draft agent and for a published one with no cap. Filled by the "
            "listing, same bargain as shared_user_count."
        ),
    )
    context_window_tokens: int | None = Field(
        default=None,
        description=(
            "The published compaction window override or the published model window. What a chat "
            "draws its context gauge against - the share is resolved where the model is "
            "known, because the window belongs to the model answering next and that can "
            "be switched between turns. Read off the profile the frozen spec names, "
            "falling back to the pricing registry; null when neither can say, and a "
            "surface then draws no share rather than one against a guess. Filled by the "
            "listing, same bargain as shared_user_count."
        ),
    )
    compaction_window_override: int | None = Field(
        default=None,
        description=(
            "The explicit context window in tokens, set in the published compaction binding. "
            "Null when the binding leaves the window to the model. Filled by the listing."
        ),
    )
    hides_tool_calls: bool = Field(
        default=False,
        description=(
            "Whether the published version hides some tool calls from the people using it. "
            "Asking about every tool then needs permission to view the configuration."
        ),
    )
    can_view_configuration: bool = False
    can_run: bool = Field(
        default=False,
        description=(
            "Whether THIS caller may run the agent - the floor for creating a trigger, "
            "schedule or event on it. Resolved per caller from their role scope and any "
            "explicit run grant, so a Viewer granted run on one agent reads true here "
            "where the role-level check would say false. Hides create controls; it is "
            "not a security boundary, since every create endpoint re-checks server-side."
        ),
    )
    can_edit: bool = Field(
        default=False,
        description=(
            "Whether THIS caller may edit the agent - change its draft, test it on a "
            "dataset, stop a run of it somebody else started. Resolved per caller like "
            "can_run: an explicit edit grant reads true where the role-level check "
            "would say false, and a role that may edit agents reads false on one it "
            "cannot reach. Hides controls; every edit endpoint re-checks server-side."
        ),
    )
    can_publish: bool = Field(
        default=False,
        description=(
            "Whether THIS caller may publish the agent - a new version, a rollback, "
            "its embeds, exposures and environments. Resolved per caller like "
            "can_edit, and not the same answer: a Member edits the agents they own "
            "but publishes none. Hides controls; every publish endpoint re-checks "
            "server-side."
        ),
    )
    published_capabilities: list[str] | None = Field(
        default=None,
        description="Published interaction features for chat; configuration readers also see other enabled capability ids. Null when unknown.",
    )
    local_coding_agent: LocalCodingAgent | None = Field(
        default=None,
        description=(
            "The coding agent this agent's published version runs on the person's own "
            "computer, or null when it runs none there. Read off the frozen spec, filled by "
            "the listing, so the chat's composer can say which agent will work in which "
            "folder before the person sends."
        ),
    )
    personal_coding_harness: Literal["claude_code", "codex"] | None = Field(
        default=None,
        description=(
            "The default coding harness for this agent's personal cloud tasks, or null "
            "when it does not use personal cloud coding. Each task may choose Claude Code "
            "or Codex with the initiating person's own enabled account. Filled by the "
            "listing so the chat can offer both personal connection doors."
        ),
    )
    local_workspace: bool = Field(
        default=False,
        description=(
            "Whether the published version's workspace is the person's own computer "
            "(a sandbox binding on the local backend). Such an agent has no cloud "
            "workspace, so the desktop chat asks for a folder or the whole computer "
            "before its first run. Filled by the listing."
        ),
    )
    personal_model_key: bool = False
    published_model: PublishedModel | None = Field(
        default=None,
        description=(
            "The model the published version runs on, so the chat's model picker can "
            "open showing what the conversation is on and offer a way back to it after "
            "an override. Read off the frozen spec's profile, not the draft's, which may "
            "name a different model than the agent runs; null for a draft agent and when "
            "that profile has been deleted. Filled by the listing, same bargain as "
            "shared_user_count."
        ),
    )
    starters: list[str] = Field(
        default_factory=list,
        description=(
            "The published version's first messages, which an empty chat offers - read "
            "off the frozen spec, not the draft. Empty for a draft agent and for one "
            "with none. Filled by the listing, same bargain as shared_user_count."
        ),
    )
    show_starters: bool = Field(
        default=True, description="Whether the published agent offers chat openers."
    )
    starter_titles: StarterTitles = Field(
        default_factory=dict,
        description="Published opener card titles keyed by starter text; the message is their description.",
    )
    starter_icons: StarterIcons = Field(
        default_factory=dict,
        description="Published chat opener icons keyed by starter text; never taken from the draft.",
    )
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AgentCard(BaseSchema):
    """Discovery and chat metadata, without the agent's stored configuration."""

    id: UUID
    slug: str
    name: str
    description: str | None = None
    status: str
    kind: AgentKind = AgentKind.AGENT
    current_version_id: UUID | None = None
    current_version: int | None = None
    has_avatar: bool = False
    avatar_color: int | None = None
    categories: list[str]
    tags: list[str]
    can_run: bool
    can_edit: bool = False
    can_publish: bool = False
    can_view_configuration: bool
    hides_tool_calls: bool = Field(
        default=False,
        description=(
            "Whether the published version hides some tool calls from the people using it. "
            "Asking about every tool then needs permission to view the configuration."
        ),
    )
    starters: list[str] = Field(default_factory=list)


def agent_draft_revision(spec: AgentSpec) -> str:
    """An opaque content revision, including changes made outside the Builder.

    Normalize stored specs through AgentSpec before hashing, so omitted defaults
    and JSON object ordering do not create conflicts on an unchanged draft.
    """
    content = json.dumps(spec.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


class AgentDetail(AgentRead):
    """An agent plus the spec currently being edited."""

    draft_spec: AgentSpec
    can_review_shipped_update: bool = False

    @computed_field
    @property
    def draft_revision(self) -> str:
        """Opaque revision to send as expected_revision when saving this draft."""
        return agent_draft_revision(self.draft_spec)


class ShippedAgentChange(BaseSchema):
    """One field replaced in the saved draft or the version serving live traffic."""

    version: Literal["draft", "published"]
    field: str
    before: str
    after: str


class ShippedAgentUpdate(BaseSchema):
    revision: str
    changes: list[ShippedAgentChange]


class ApplyShippedAgentUpdate(BaseSchema):
    expected_revision: str = Field(min_length=64, max_length=64)


class AgentCeiling(BaseSchema):
    """The deployment's agent limit for this organization, and whether it is reached.

    Read by a console to say a create would be refused before it is attempted.
    The count is every agent in the organization that is not archived - the
    same count a create is refused on - so it includes agents the caller may
    not see. It is therefore given only to a caller whose `agents:view` reaches
    every agent in the organization; anyone else gets `at_limit` alone, which
    is no more than a refused create would tell them.
    """

    limit: int | None = Field(
        description="Agents the deployment allows per organization. Null is no limit"
    )
    held: int | None = Field(
        description=(
            "Agents this organization holds, archived ones excluded. Null when there "
            "is no limit, or the caller cannot see every agent in the organization"
        )
    )
    at_limit: bool = Field(description="Whether a new agent would be refused for the limit")


class AgentList(BaseSchema):
    items: list[AgentRead]
    total: int
    categories: list[str] = Field(
        default_factory=list,
        description=(
            "Every distinct category on the agents the caller may list - the "
            "filter's choices, unaffected by the filter and paging that shaped `items`"
        ),
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Every distinct tag on the agents the caller may list, the same way",
    )


SystemAgentKindLiteral = Literal[
    "judge", "drafter", "generator", "classifier", "improver", "extractor", "coverage"
]


class SystemAgentCreate(BaseSchema):
    """A system agent of the organization's own, made from its kind's definition."""

    kind: SystemAgentKindLiteral = Field(
        description="Which kind of system agent to create and pick where it runs"
    )
    name: str = Field(min_length=1, max_length=128)
    model_profile_id: UUID | None = Field(
        default=None, description="The model it runs on; the organization's oldest if omitted"
    )
    visibility: Visibility = Field(default=Visibility.ORG)


class AgentCreate(AudienceChoice):
    """Create an agent from a spec. The handle is derived from the name."""

    spec: AgentSpec
    from_starter: bool = Field(
        default=False,
        description=(
            "Start as the AgenticOS agent does: whatever of its instructions, "
            "common capabilities, skills, platform tools, first messages and budget the spec "
            "leaves empty is filled from it - what the console's New agent sends. "
            "Computer use, browser and coding tools remain specific to the shipped AgenticOS "
            "unless explicitly selected. "
            "Without it, a spec with no instructions gets only the starter's instructions"
        ),
    )
    # Discovery labels, folded the same way `AgentMetadataRequest` folds them.
    # They are not spec, and they are offered here because the catalog a new
    # agent joins is the moment somebody knows what to call it - the detail page
    # can still change them afterwards without a publish.
    categories: list[str] = Field(default_factory=list, max_length=MAX_CATEGORIES)
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)

    @field_validator("categories", "tags", mode="after")
    @classmethod
    def _normalize(cls, v: list[str]) -> list[str]:
        return normalize_labels_strict(v)


class ArchivedConnectionRef(BaseSchema):
    """An archived organization MCP connection an agent's draft still binds."""

    id: UUID
    name: str
    archived_at: datetime


class AgentDraftRevision(BaseSchema):
    """The current draft token, available to callers authorized to edit it."""

    draft_revision: str


class AgentDraftUpdate(BaseSchema):
    spec: AgentSpec
    expected_revision: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="draft_revision from the draft this edit is based on; stale edits return 409",
    )


class AgentDraftDiscard(BaseSchema):
    """Discard against both the draft and publication the editor confirmed."""

    expected_revision: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="Revision of the draft being discarded; a stale revision returns 409.",
    )
    expected_version_id: UUID = Field(
        description="Latest published version shown at confirmation; a newer publication returns 409."
    )


class AgentAvatarColorRequest(BaseSchema):
    """The chosen default-avatar colour for an agent, or null to reset to auto.

    A command body, not a partial `*Update`: its one field is always meant, and
    a null is the reset rather than "unspecified".
    """

    color: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description="Default-avatar colour, slot 1-10; null resets to auto.",
    )


class AgentMetadataRequest(BaseSchema):
    """Editable discovery metadata for an agent - its categories and tags.

    A command body, not a partial `*Update`: both fields are always meant, and an
    empty list clears that facet. The validator folds each list (trim, case-fold,
    drop empties, dedupe) and raises on an item longer than the stored width,
    which surfaces as a 422; `max_length` caps how many of each facet may be sent.
    """

    categories: list[str] = Field(default_factory=list, max_length=MAX_CATEGORIES)
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)

    @field_validator("categories", "tags", mode="after")
    @classmethod
    def _normalize(cls, v: list[str]) -> list[str]:
        return normalize_labels_strict(v)


class CapabilityEnabled(BaseSchema):
    """What switching a capability on from an agent's card did (#2301)."""

    published: bool = Field(
        description=(
            "Whether the agent answers with it now. False when the draft held other "
            "unpublished changes, or the caller may edit but not publish: the "
            "capability is in the draft, for the Builder's Publish"
        )
    )


class CapabilityRequest(BaseSchema):
    """Asking an agent's owner to switch a capability on (#2301)."""

    reason: str = Field(min_length=1, max_length=300, description="What it was needed for")


MAX_UPDATE_CALLERS = 50
"""How many callers one publish may move. The publish dialog ticks at most this many."""


class AgentPublish(BaseSchema):
    note: str | None = Field(
        default=None,
        max_length=500,
        description="Why this version exists - a commit message for agents",
    )
    update_callers: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_UPDATE_CALLERS,
        description=(
            "Agents that delegate to this one to move onto the new version in the "
            "same publish: each is republished with its pin moved, and its draft "
            "takes the same change. Every id must be a caller listed by "
            "`GET /agents/{agent_id}/callers` that you may publish; otherwise "
            "nothing is published."
        ),
    )


class AgentRollback(BaseSchema):
    version_id: UUID


class AgentClone(BaseSchema):
    """Copy an agent's draft into a new one.

    The name is optional because the useful default - "<name> (copy)" - is the
    one nobody wants to type, and the handle is derived from whatever name wins.
    """

    name: str | None = Field(default=None, min_length=1, max_length=128)


class SpecialistPromote(BaseSchema):
    """Turn a specialist into a draft agent the caller owns.

    The specialist is sent whole rather than referenced, because the two surfaces
    that promote one hold it whole and neither can be looked up server-side: the
    Builder holds an inline specialist's `SpecialistSpec` in the draft being edited,
    possibly unsaved, and chat holds a dynamic one only in the delegation frame that
    announced it - nothing persists a specialist a model invented. So the conversion
    (`SpecialistSpec.to_agent_spec`) runs on what the client sends, which is exactly
    the same trust boundary `import` already crosses: a draft is not validated, and
    publish checks the promoter's own access to everything it names.
    """

    specialist: SpecialistSpec
    fallback_model_profile_id: UUID | None = Field(
        default=None,
        description=(
            "The parent agent's model profile, used when an inline specialist runs on "
            "'the same model as its parent' (a null `model_profile_id`): a standalone "
            "agent has no parent to fall back to, so the parent's is resolved now. A "
            "dynamic specialist always names its own model, so this is null for one."
        ),
    )


class AgentVersionRead(BaseSchema):
    id: UUID
    version: int
    note: str | None = None
    published_by_user_id: UUID | None = None
    published_by_email: str | None = Field(
        default=None,
        description="Publisher email, or null without members:view or a current membership.",
    )
    created_at: datetime | None = None
    overrides: list[PromotionOverrideRead] = Field(
        default_factory=list,
        description=(
            "Each time this version was promoted onto an environment past eval suites "
            "that had not passed on it - who, why, and each suite's state then"
        ),
    )


class CallerUpdated(BaseSchema):
    """A caller republished because the delegate it pins was published."""

    agent_id: UUID
    name: str
    version: int = Field(description="The caller's new version number.")


class AgentPublished(AgentVersionRead):
    """The version just published, and the callers moved onto it."""

    callers_updated: list[CallerUpdated] = Field(default_factory=list)


class AgentCaller(BaseSchema):
    """An agent whose published version pins this one as a delegate."""

    agent_id: UUID
    name: str
    pinned_version: int | None = Field(
        default=None, description="The pinned version's number, when it still exists."
    )
    stale: bool = Field(description="The pin is behind this agent's current version.")
    can_publish: bool = Field(description="Whether you may republish the caller.")


class AgentCallerList(BaseSchema):
    """The callers a publish can move along with it."""

    items: list[AgentCaller]
    hidden: int = Field(
        default=0,
        description="Callers you may not see; a publish never moves them.",
    )


class AgentVersionDetail(AgentVersionRead):
    """One published version, with the spec it froze.

    Separate from the list entry because the list is a timeline - fifty rows of
    it - and a spec is the whole configuration of an agent. Sending every spec
    to render a row of dates would be a page-load per publish anybody ever made.
    """

    spec: AgentSpec


class DelegationTreeNode(BaseSchema):
    """One hop of the delegation tree, as the agent map draws it.

    A node is what the walk could honestly say about a pin, and the `status`
    says how far it got. `ok` resolved: the caller may see the delegate and the
    pinned version exists, so `children` holds what *it* delegates to - to the
    depth the policy lets a run actually reach. `restricted` is a delegate the
    caller may not see: deliberately indistinguishable from one that does not
    exist, carrying no name and no children, so a parent's map cannot be used to
    probe the organization's private agents one pin at a time. `unpinned` is a
    pin whose version is gone - the delegate is named, because the caller can
    see the row, but there is no frozen spec left to walk. `cycle` is a pin that
    returns to an agent already on this branch; it is named and never expanded,
    which is what keeps an already-stored loop from hanging the walk. `archived`
    is a delegate somebody has since retired: the pin was valid when it was
    published, the row and the frozen spec are both still there, and every run
    that reaches this hop is refused - so it is named and not expanded, the same
    lifecycle check `_resolve_pins` makes at publish and `_resolve_delegate`
    makes at run time.

    `truncated` marks a delegate that has a roster of its own which no run
    starting here would ever reach - the depth budget ran out, or its own
    delegation binding is switched off - so the map can say "more below" without
    pretending the levels beyond the cap would run.
    """

    key: str = Field(description="Stable within one response - what the map focuses by.")
    kind: Literal["delegate", "specialist"]
    status: Literal["ok", "restricted", "unpinned", "cycle", "archived"]
    agent_id: UUID | None = Field(
        default=None,
        description=(
            "The delegate's agent row - present on every delegate, including a "
            "restricted one, because the id already sits in a spec the caller "
            "may read. A specialist has no row and no id."
        ),
    )
    name: str | None = Field(
        default=None,
        description="Absent exactly when the caller may not see the delegate.",
    )
    mode: DelegationMode | None = None
    pinned_version: int | None = Field(
        default=None,
        description="The version number the pin froze, when it still exists.",
    )
    stale: bool = Field(
        default=False,
        description="The delegate has published past the pinned version.",
    )
    truncated: bool = Field(
        default=False,
        description="Has delegates of its own that a run from this root cannot reach.",
    )
    children: list[DelegationTreeNode] = Field(default_factory=list)


class DelegationTree(BaseSchema):
    """The whole delegation tree under one agent's draft, in one response.

    The map used to walk this a page at a time - one hop per click-through -
    which is also N+1 requests if a client scripts it. One response, bounded the
    same way publish's cycle walk is, replaces that (#276).

    The root's own `max_depth` and `max_fanout` are deliberately absent. They
    are on the draft the caller is editing, so the Builder already has them and
    already renders them beside the hub; answering with a second copy read out
    of the *stored* draft is two numbers for one setting, and the one that
    disagrees is the one nobody is looking at.
    """

    truncated: bool = Field(
        default=False,
        description="The walk stopped at its node bound rather than at the bottom.",
    )
    nodes: list[DelegationTreeNode]


class AgentVersionList(BaseSchema):
    items: list[AgentVersionRead]
    total: int


class AgentSpecImport(BaseSchema):
    """Import a spec written by hand or exported from another deployment."""

    yaml: str = Field(min_length=1)
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")


class CapabilityToolContract(BaseSchema):
    """One tool as the *model* meets it, rather than as the catalog names it.

    `CapabilityToolInfo` carries the summary line, which is what a list needs.
    This is the rest: the whole docstring the model reads before deciding to
    call, and the schema of the arguments it has to fill in. An author rewording
    a tool for their agent is rewriting against this text, and reading only its
    first sentence is how a reword loses the half that mattered.

    Read off the built toolset, never restated - see
    :mod:`app.services.capability_contracts`.
    """

    tool_id: str
    description: str = Field(description="The whole docstring, as handed to the model")
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="JSON Schema of the arguments the model fills in"
    )


class CapabilityCatalogEntry(BaseSchema):
    """One registered capability as the Builder's picker shows it."""

    id: str
    name: str
    category: str
    description: str
    side_effecting: bool = Field(
        description="The default answer for every tool below: gate it unless waived"
    )
    read_only: bool = Field(
        default=False,
        description=(
            "The default answer for every tool below in an eval: run it on the normal "
            "connections. False means it writes, and an eval blocks it unless the "
            "environment gives it a test connection"
        ),
    )
    tools: list[CapabilityToolInfo] = Field(
        description=(
            "The tools this capability contributes, with the name and description code "
            "declares for each. Deployment-wide, so no agent's overrides are applied: a "
            "binding decides approval per tool id via tool_approval, and reworks the name "
            "and description the model sees via tool_overrides, both keyed by the id here."
        )
    )
    tool_settings: bool = Field(
        default=True,
        description=(
            "Whether the Builder offers per-tool approval and tool text for this "
            "capability. False where its one tool is the capability itself, so its "
            "approval is the capability's own."
        ),
    )
    scopes: list[str]
    voice: Literal["live", "hand_off", "never"] = Field(
        description=(
            "How this capability takes part in a voice call: `live` on the call's own model, "
            "`hand_off` in the agent's text model the call hands a task to, `never` not at all"
        )
    )
    contracts: list[CapabilityToolContract] = Field(
        default_factory=list,
        description=(
            "What each tool above tells the model, in full. Empty for a capability "
            "that contributes no tools."
        ),
    )
    config_schema: dict[str, Any] | None = Field(
        default=None, description="JSON Schema the configuration form is generated from"
    )
    requires_secret: SecretRequirement | None = Field(
        default=None,
        description=(
            "The credential this capability cannot work without, declared as a kind. "
            "A binding picks which of the organization's secrets of that kind to use "
            "and stores its id in secret_id; the value itself never reaches the spec, "
            "the API or the model."
        ),
    )
    recommended: CapabilityBindingSpec | None = Field(
        default=None,
        description=(
            "How the starter agent (the AgenticOS template) binds this "
            "capability, or null where it does not. The console marks these "
            "Recommended and switches them on for a new agent."
        ),
    )


class McpCatalogCheck(BaseSchema):
    """What `agenticos cmd mcp-catalog-check` found when it last called a listing."""

    outcome: Literal[
        "open", "sign_in", "token", "unreachable", "broken", "refused", "duplicate", "self_hosted"
    ] = Field(
        description=(
            "open: answered and listed its tools with no credential; sign_in: asks for "
            "OAuth; token: asks for a key or token; unreachable, broken, refused: did not "
            "answer as an MCP server; duplicate: another listing is the same server; "
            "self_hosted: no address to call until somebody connects one"
        )
    )
    checked_at: datetime
    tools: int | None = Field(
        default=None, description="Tools it listed without a credential, where it did"
    )
    read_only_tools: int | None = Field(
        default=None, description="How many of those it marks read-only"
    )


class McpCatalogEntry(BaseSchema):
    """One connectable MCP server, curated, mirrored or custom."""

    personal_fields: tuple[McpPersonalField, ...] = ()
    field_revision: str | None = None

    key: str
    name: str
    description: str
    category: str
    auth: str = Field(description="none, token or oauth - the only thing that really varies")
    url: str | None = Field(
        default=None, description="Null when the client self-hosts and supplies the URL"
    )
    docs_url: str | None = None
    token_hint: str | None = Field(
        default=None, description="What to tell the person pasting a credential"
    )
    icon: str | None = Field(
        default=None,
        description="Brand mark to draw, by name. Null falls back to a monogram in the client.",
    )
    reviewed: bool = Field(
        default=True,
        description=(
            "Whether somebody here checked this entry - that the auth flow works and "
            "the description is honest. False for a server mirrored from the public "
            "registry, where the description is the publisher's and there is no token "
            "hint because the registry has no such field."
        ),
    )
    verified: bool = Field(
        default=False,
        description=(
            "Whether the last catalog check found it answering the way this entry says "
            "it does - reachable, speaking MCP, and asking for the sign-in it promises"
        ),
    )
    check: McpCatalogCheck | None = Field(
        default=None, description="What the last catalog check found; null if never checked"
    )
    gallery_visible: bool = Field(
        default=True,
        description="False for metadata retained only to resolve an existing accessible account",
    )
    custom: bool = Field(
        default=False, description="A saved server with no catalog or registry entry"
    )
    connection_ids: list[UUID] | None = Field(
        default=None,
        description=(
            "Accessible saved accounts grouped on this server in a paged listing. "
            "Null on catalog metadata; an empty list means no accessible account."
        ),
    )


class McpCatalog(BaseSchema):
    items: list[McpCatalogEntry]
    total: int
    registry_total: int = Field(
        default=0,
        description=(
            "How many servers the mirrored public registry holds, for a console that "
            "has to say what searching reaches. Zero on the registry's own responses - "
            "there `total` is the result count and this would be the same number twice."
        ),
    )


class PlatformToolGroup(StrEnum):
    """What a platform tool works on, as the Builder groups the tools.

    Declared order is the order the Builder shows the groups in.
    """

    TABLES = "tables"
    TASKS = "tasks"
    WORKFLOWS = "workflows"
    AGENTS = "agents"
    KNOWLEDGE = "knowledge"
    SKILLS = "skills"
    PROJECTS = "projects"
    AUTOMATIONS = "automations"
    APPS = "apps"
    RUNS = "runs"
    CONNECTIONS = "connections"
    ACCOUNT = "account"
    ADMINISTRATION = "administration"


class PlatformMcpTool(BaseSchema):
    name: str = Field(description="The tool's name on the platform's MCP server")
    description: str = Field(description="The first line of what the model reads")
    group: PlatformToolGroup = Field(description="What the tool works on")
    writes: bool = Field(
        description="Whether it changes persisted state; approval defaults are declared separately"
    )
    ungated: bool = Field(
        default=False,
        description=(
            "Whether it runs without approval under every policy - a write that changes "
            "only the caller's own preference, such as the console's language"
        ),
    )
    default_approval_free: bool = Field(
        default=False,
        description=(
            "Whether an authorized write runs under the default writes policy without confirmation; "
            "an explicit per-tool required or binding all policy still asks"
        ),
    )
    conditional_approval: bool = Field(
        default=False,
        description="Whether a task write still asks when it may start or reschedule agent work",
    )
    always_asks: bool = Field(
        default=False,
        description=(
            "Whether every binding asks before it, whatever the binding or the tool's own "
            "approval says; every call requires a fresh human confirmation"
        ),
    )
    waivable: bool = Field(
        default=False,
        description=(
            "Whether a tool that always asks may be set to `never`, which releases it only in "
            "a conversation with the person the agent runs for; routines, triggers, workflows, "
            "group chats and delegates still ask"
        ),
    )
    held: bool = Field(
        default=False,
        description=(
            "Legacy read-approval exception flag; always false. Read-only platform tools "
            "run automatically under `writes` and require approval under `all`."
        ),
    )


class PlatformMcpToolList(BaseSchema):
    items: list[PlatformMcpTool]
    total: int


class CapabilityCatalog(BaseSchema):
    items: list[CapabilityCatalogEntry]
    total: int


MAX_RUN_PROMPT_CHARS = 500_000
"""The longest prompt one run takes: the per-turn text budget a chat turn has
(`CHAT_TURN_TEXT_MAX_CHARS`). Unbounded, an asynchronous run put whatever the
proxy let through - tens of megabytes - into a queued job's JSONB."""

MAX_RUN_FILES = 20
"""Uploads one run may attach."""


class AgentRunRequest(BaseSchema):
    """Ask a published agent a question."""

    project_execution_target: Literal["agent", "project"] | None = Field(
        default=None,
        exclude_if=lambda target: target is None,
        description="Shell executor only: agent keeps its configured toolchain, project uses the conversation project runtime; file context stays separate",
    )
    prompt: str = Field(min_length=1, max_length=MAX_RUN_PROMPT_CHARS)
    conversation_id: UUID | None = Field(
        default=None,
        description=(
            "One of the caller's own conversations to continue: the model reads "
            "what was said in it before, the turn is recorded there, and a "
            "conversation-scoped workspace is that conversation's. Left out, the run "
            "opens a new conversation and returns its id. Unknown, or somebody "
            "else's, answers 404"
        ),
    )
    steer: bool = Field(
        default=False,
        description=(
            "With Prefer: respond-async and an existing conversation_id, offer this text "
            "to the matching active asynchronous run at its next model request. If not "
            "consumed, it runs as a separate turn. Not supported with files or a draft."
        ),
    )
    environment_id: UUID | None = Field(
        default=None,
        description=(
            "Run the version this named environment pins instead of the "
            "default - how a dev environment is exercised before promotion"
        ),
    )
    file_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_RUN_FILES,
        description=(
            "Files already uploaded through `POST /files/upload`, to attach to this "
            "turn. Where each one goes is the agent's to decide - written into its "
            "workspace when it has one, read into the prompt when it does not - which "
            "is the same routing the chat and the widget get. They must be the "
            "caller's own uploads"
        ),
    )
    draft: bool = Field(
        default=False,
        description=(
            "Run the unpublished draft instead of a version, as the Builder's test "
            "panel does: a test run, budgeted and recorded. Needs `agents:edit` on the "
            "agent, and the draft must pass the checks a publish makes. Not with "
            "`environment_id`, nor with `Prefer: respond-async`"
        ),
    )


class ParkedCall(BaseSchema):
    can_remember: bool = False
    subagent_name: str | None = None
    subagent_agent_id: UUID | None = Field(
        default=None,
        description=(
            "That delegate's own agent, for a link to it. Null for an inline "
            "specialist, which is defined inside its parent's spec and has no agent "
            "of its own"
        ),
    )
    """A tool call a run is waiting on a decision for."""

    id: UUID = Field(description="The approval to decide, which is what a client posts to.")
    tool_call_id: str | None = Field(
        default=None,
        description=(
            "The step in the transcript this parked, so a surface can mark it. Null "
            "for a run parked before the mapping was stored on the row."
        ),
    )
    tool_name: str
    tool_args: dict[str, Any] = Field(default_factory=dict)
    capability_tool_id: str | None = Field(
        default=None,
        description="The tool's stable id, as `ApprovalRead.capability_tool_id` carries it.",
    )
    context: dict[str, str] | None = Field(
        default=None,
        description="The arguments' ids as names, as `ApprovalRead.context` carries them.",
    )
    account: str | None = Field(
        default=None,
        description="Which account of an MCP service the call acts as, where that is a question.",
    )
    content_hidden: bool = Field(
        default=False,
        description="As `ApprovalRead.content_hidden`: what the call quotes was left out for this caller.",
    )
    always_asks: bool = Field(
        default=False,
        description=(
            "As `ApprovalRead.always_asks`. With `content_hidden`, the caller may reject the "
            "call but not approve it"
        ),
    )
    platform_call: bool = Field(default=False, description="As `ApprovalRead.platform_call`.")
    may_decide: bool = Field(
        default=False,
        description=(
            "Whether the caller may answer this call at all: `approvals:decide`, or being "
            "the run's own person answering their own platform call that always asks"
        ),
    )
    may_approve: bool = Field(
        default=False,
        description="As `ApprovalRead.may_approve`: whether an approval from the caller is accepted",
    )
    waits_for: ChatPerson | None = Field(
        default=None,
        description=(
            "The one person whose answer this call waits for: the run's own person, for a "
            "platform call that always asks. Null when anybody holding `approvals:decide` "
            "may answer it"
        ),
    )


class ParkedQuestion(BaseSchema):
    """An `ask_user_question` call a run is waiting on its person to answer (#2064)."""

    tool_call_id: str = Field(description="The call to answer, which is what a client posts.")
    questions: list[QuestionItem] = Field(
        description="The questions, as the console's question card draws them."
    )


class QuestionAnswers(BaseSchema):
    """The person's answers to the questions a run parked on."""

    responses: dict[str, list[dict[str, Any]]] = Field(
        min_length=1,
        description=(
            "Per parked call, the answers the question card sends: a list parallel "
            "to its questions, each `{selected, answer, skipped}`. A call left out is "
            "answered as declined."
        ),
    )


class RunStep(BaseSchema):
    """One tool call an execution of a run made, and what came back from it."""

    tool_call_id: str = Field(
        description="The provider's id for the call, so a surface can match it to a step it drew."
    )
    tool_name: str
    tool_id: str | None = None
    presentation_kind: Literal["draft", "generic", "platform"] | None = None
    ui_visibility: Literal["redacted", "private"] | None = Field(
        default=None,
        description="How the agent's author hid this call; null for a public call.",
    )
    args: dict[str, Any] = Field(default_factory=dict)
    result: str | None = Field(
        default=None,
        description=(
            "What the tool returned, or the retry message when it failed. Null on the "
            "call the run is parked on - it has not run yet, and it is the one being "
            "decided."
        ),
    )


class SettledCall(BaseSchema):
    """What a call the run had already made finally returned."""

    tool_call_id: str = Field(
        description="The step a surface already drew, which is the one to update rather than add."
    )
    result: str
    ui_visibility: Literal["redacted", "private"] | None = Field(
        default=None,
        description="How the agent's author hid this call; null for a public call.",
    )


class SettledDelegation(BaseSchema):
    """A published delegate that reached its own outcome in this execution."""

    task_id: str = Field(description="Stable delegation task ID, shared with subagent frames")
    status: RunStatus = Field(
        description="The delegate's outcome, independent of the parent run status"
    )


class AgentRunResult(BaseSchema):
    """What the agent answered, and what the run cost."""

    run_id: UUID
    conversation_id: UUID | None = Field(
        default=None,
        description=(
            "The conversation the turn was filed under. A run that named none opened "
            "it; send it as `conversation_id` to continue, and the agent reads what "
            "was said before"
        ),
    )
    output: str
    structured: dict[str, Any] | None = Field(
        default=None,
        description=(
            "The answer as an object, for an agent with an `output_schema`: it fits "
            "that schema, and `output` shows the same object as a JSON block. Null "
            "for a free-text answer, and for a run that parked or stopped"
        ),
    )
    status: str
    cost_usd: Decimal | None = Field(default=None, exclude_if=lambda value: value is None)
    cost_is_partial: bool | None = Field(
        default=False,
        exclude_if=lambda value: value is None,
        description=(
            "Whether `cost_usd` is a floor - true when the run reached a model with no "
            "price entry, whose request the ledger books at zero. The chat draws the "
            "resumed turn's cost from here, so without it a continuation reports a "
            "figure that lies where the parked half did not."
        ),
    )
    partial_reason: PartialReason | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Set when the run completed but its answer is only part of what was asked: "
            "`request_limit` or `tool_calls_limit` when it wrapped up at a limit, "
            "`goal_unmet` when its goal was not reached, `unverified` when a required "
            "check did not run. Absent when the answer is whole"
        ),
    )
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = Field(
        default=0, description="Of `input_tokens`, those read from the provider's cache"
    )
    cache_write_tokens: int = Field(
        default=0, description="Of `input_tokens`, those written to the provider's cache"
    )
    steps: list[RunStep] = Field(
        default_factory=list,
        description=(
            "What *this* execution called, in order. A resumed run streams nothing - the "
            "continuation runs over HTTP - so without this a surface could show the answer "
            "and none of the work behind it: approving a call appeared to do nothing, and "
            "a second approval request arrived for a step that had never been drawn. Empty "
            "on a run that called nothing."
        ),
    )
    settled: list[SettledCall] = Field(
        default_factory=list,
        description=(
            "What the calls this execution *inherited* returned - on a resume, the very "
            "call somebody approved. It was made by the previous execution, so it is not "
            "in `steps`; it belongs to a step the caller already drew. Empty on a run "
            "that inherited nothing."
        ),
    )
    delegations: list[SettledDelegation] = Field(
        default_factory=list,
        description=(
            "Published delegates settled by this execution. A delegate may finish while "
            "the parent parks on a new approval; HTTP continuations carry no socket "
            "completion frames, so clients reconcile each task by its own outcome."
        ),
    )
    parked: list[ParkedCall] = Field(
        default_factory=list,
        description=(
            "What the run is *now* waiting on, which is empty unless it stopped again. "
            "A resume runs the agent, and the agent can reach a second gated call - so "
            "a client that only read `status` was told 'still awaiting approval' and "
            "handed nothing to approve, leaving the run unfinishable from the surface "
            "that started it. The continuation runs over HTTP rather than the socket a "
            "conversation streams, so this response is the only place the new calls can "
            "arrive."
        ),
    )
    questions: list[ParkedQuestion] = Field(
        default_factory=list,
        description=(
            "The questions the run is now waiting on its person to answer, which is "
            "empty unless it stopped on one again - the same reason `parked` exists."
        ),
    )
    continues_in_chat: bool = Field(
        default=False,
        description=(
            "Only a continuation of a parked chat run sets it: its answer is also "
            "posted to that chat. Always false for a run started here"
        ),
    )


RunRequestStatus = Literal["queued", "running", "completed", "failed", "cancelled", "steered"]


class RunRequestRead(BaseSchema):
    """An asynchronous run: where it is, and once it has finished, what it answered."""

    id: UUID = Field(description="The request to poll: `GET /api/v1/run-requests/{id}`.")
    status: RunRequestStatus
    steered_into_run_id: UUID | None = Field(
        default=None,
        description=(
            "For a steered request, the active run that took the correction. This "
            "request has no separate result; the original request owns the answer."
        ),
    )
    conversation_id: UUID = Field(
        description="The conversation the run files under, known from the moment it is queued."
    )
    created_at: datetime
    finished_at: datetime | None = None
    error: str | None = Field(
        default=None, description="Why a failed request failed, in the platform's words."
    )
    result: AgentRunResult | None = Field(
        default=None,
        description="What the synchronous call would have answered, once the run has completed.",
    )


class AgentTemplateRead(BaseSchema):
    """One shipped template as the picker shows it - never the instructions."""

    key: str = Field(description="`<industry>/<folder>`, how an install request names it")
    name: str
    slug: str
    avatar_url: str | None = Field(
        default=None, description="Bundled PNG as a data URL, if present"
    )
    description: str
    capabilities: list[str] = Field(description="Capability ids it switches on")
    skills: list[str] = Field(description="Gallery keys installed with it, if missing")
    mcp: list[str] = Field(description="Catalog keys worth connecting - suggestions, not bindings")
    attach: list[str] = Field(
        description="What a person still has to provide before publishing: collection, context"
    )
    budget_usd: float | None = None
    installed: bool = Field(
        description="Whether this organization already has an agent by that name"
    )


class TemplateIndustryRead(BaseSchema):
    id: str
    templates: list[AgentTemplateRead]


class AgentTemplateCatalog(BaseSchema):
    industries: list[TemplateIndustryRead]


class TemplateInstallRequest(BaseSchema):
    key: str = Field(min_length=1, max_length=128)


class TemplateInstallResult(BaseSchema):
    """What was created, and what the person still has to do.

    An installed template is a **draft**. It names no model, because this
    platform has no organization-wide default on purpose, unless the
    organization has exactly one model an agent can run on and the draft starts
    on that (#2483). It may name no collection, which is never chosen for
    anybody. So the result carries back what is still to attach rather than
    publishing something that would answer its first question from nowhere.
    """

    agent_id: UUID
    slug: str
    name: str
    skills_installed: list[str] = Field(description="Gallery skills copied in for this agent")
    attach: list[str] = Field(description="What to attach before publishing")
    suggested_mcp: list[str] = Field(description="Catalog keys worth connecting")


class PromptVariableRead(BaseSchema):
    """A system variable an agent's instructions may write as `{{name}}` (#2065)."""

    name: str
    description: str
    example: str


class PromptVariableCatalog(BaseSchema):
    items: list[PromptVariableRead]


KnowledgeSourceKind = Literal["collection", "skill", "context", "mcp"]


class KnowledgeSource(BaseSchema):
    """One knowledge source an agent binds, and who it is shared with (#2072).

    An organization MCP server counts: its tools read a department's systems as
    surely as a knowledge base reads its documents.
    """

    kind: KnowledgeSourceKind
    id: UUID
    name: str
    whole_organization: bool
    groups: list[str] = Field(
        default_factory=list, description="The groups it is shared with, by name"
    )
    reaches_fewer_than_agent: bool = Field(
        description=(
            "Whether the agent reaches people this source is not shared with - who "
            "then get answers drawn from it all the same"
        )
    )


class AgentKnowledgeReach(BaseSchema):
    """Who an agent reaches, and where each of its knowledge sources comes from."""

    whole_organization: bool
    groups: list[str] = Field(default_factory=list)
    sources: list[KnowledgeSource] = Field(default_factory=list)


class AgentA2ARequest(BaseSchema):
    """Serve this agent over A2A, or stop (#2092)."""

    enabled: bool
