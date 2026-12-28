"""Permission catalog - the single source of truth for what a member may do.

The rule the rest of the codebase follows: **permissions are defined in code,
roles are composed from them.** Call sites check permissions, never role names,
so adding or re-shaping a role never means editing an endpoint.

Two kinds of permission, and they behave differently:

*Global* permissions are binary and org-wide - you may manage members, or you
may not. *Resource* permissions carry a :class:`Scope` answering the second
question a role cannot: not "may this role touch agents?" but "*which* agents?"
A Member creates their own agents and sees only those plus what was shared with
them; a Builder sees every agent in the org but may only edit the shared ones.

Effective access to one resource is `max(role scope, grant on that resource)`
- see :func:`app.services.access.resolve_access`. A grant can widen what a role
allows for a single row; it never narrows it.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from uuid import UUID

from app.core.exceptions import AuthorizationError

DEPLOYMENT_ADMIN_SCOPE = "deployment:admin"
"""Explicit OAuth/run authority, never an organization permission or preset."""


class Perm(StrEnum):
    """Everything a member can be allowed to do.

    Clients cannot invent permissions - a custom role may only recombine the
    values listed here, and never the ones in :data:`NOT_IN_CUSTOM_ROLES`.
    """

    # Every resource type has its own `CREATE`, global rather than a resource
    # permission because there is no row yet for a scope to apply to. Creating
    # is separate from editing because a role may reasonably work in something
    # shared with it without adding to the organization's set of them, and
    # because a grant (which widens `EDIT` on one row) must never imply the
    # authority to make new ones. Every built-in role holds `CREATE` exactly
    # where it holds `EDIT` at some scope.
    AGENTS_VIEW = "agents:view"
    AGENTS_CONFIGURATION = "agents:configuration"
    AGENTS_EDIT = "agents:edit"
    AGENTS_CREATE = "agents:create"
    AGENTS_PUBLISH = "agents:publish"
    AGENTS_RUN = "agents:run"
    COLLECTIONS_VIEW = "collections:view"
    COLLECTIONS_EDIT = "collections:edit"
    COLLECTIONS_CREATE = "collections:create"
    SKILLS_VIEW = "skills:view"
    SKILLS_EDIT = "skills:edit"
    SKILLS_CREATE = "skills:create"
    # Context files are a shared resource shaped exactly like skills: an owner, a
    # visibility, grants. Their own permission rather than reusing `skills:*`
    # because a role may reasonably reach one and not the other.
    CONTEXT_VIEW = "context:view"
    CONTEXT_EDIT = "context:edit"
    CONTEXT_CREATE = "context:create"
    # Virtual tables are a shared resource shaped like context files: an owner, a
    # visibility, grants. Creating one is its own permission because a role may
    # reasonably be allowed to work in a table somebody shared and not to add to
    # the organization's set of them.
    TABLES_VIEW = "tables:view"
    TABLES_EDIT = "tables:edit"
    TABLES_CREATE = "tables:create"
    # A workflow is a shared resource shaped like a table: an owner, a
    # visibility, grants, and its own `CREATE` because a role may reasonably be
    # allowed to work in a workflow somebody shared without adding to the
    # organization's set of them. `WORKFLOWS_RUN` is separate from `EDIT`
    # because "may change this workflow's graph" and "may cause a published
    # version of it to execute" are genuinely different authorities - a
    # trigger or an exposure invokes through it, checked at admission and
    # again at resume, while the editor and publish routes stay on `EDIT`.
    WORKFLOWS_VIEW = "workflows:view"
    WORKFLOWS_EDIT = "workflows:edit"
    WORKFLOWS_CREATE = "workflows:create"
    WORKFLOWS_RUN = "workflows:run"
    # A stored key is a shared resource like any other: it has an owner, a
    # visibility and grants. `connections:manage` used to gate the whole vault,
    # which made "can see every key in the organization" and "can add a bot"
    # the same answer - and left a member no way to keep a key of their own.
    SECRETS_VIEW = "secrets:view"
    SECRETS_EDIT = "secrets:edit"
    SECRETS_CREATE = "secrets:create"
    # A page an agent published. A resource like the rest - an owner, a
    # visibility, grants - and its own pair because opening a report is
    # something a role gets without also being able to build the agent that
    # wrote it. `edit` covers managing it: sharing, the public link, deletion.
    ARTIFACTS_VIEW = "artifacts:view"
    ARTIFACTS_EDIT = "artifacts:edit"
    ARTIFACTS_CREATE = "artifacts:create"
    # Cases are often copied from real conversations, so reading them, changing them
    # and spending model budget running evals over them are three separate answers.
    DATASETS_VIEW = "datasets:view"
    DATASETS_EDIT = "datasets:edit"
    DATASETS_CREATE = "datasets:create"
    DATASETS_RUN = "datasets:run"
    # Live ingress and captured events need their own sharing boundary. A source
    # holds a vault credential and stores the full body of every delivery it
    # accepts, and `USE` listens to raw payloads before any subscriber filter
    # applies - so it is scoped like a stored key rather than like an agent: a
    # Builder reaches only the sources that are theirs or were shared with them.
    EVENT_SOURCES_VIEW = "event_sources:view"
    EVENT_SOURCES_USE = "event_sources:use"
    EVENT_SOURCES_EDIT = "event_sources:edit"
    EVENT_SOURCES_CREATE = "event_sources:create"

    # A project: shared files in one container, standing instructions, and the
    # chats people have in it. Three levels because they are three acts - seeing
    # a project and reading its files, working in it (chatting, adding files), and
    # managing it (its settings, sharing, deletion).
    PROJECTS_VIEW = "projects:view"
    PROJECTS_USE = "projects:use"
    PROJECTS_EDIT = "projects:edit"
    PROJECTS_CREATE = "projects:create"

    # A room is a conversation people open among themselves (#3902). Creating one
    # is global, like `tables:create`, because there is no row yet to scope; who
    # reads and writes a room that exists is its membership, not a role.
    ROOMS_CREATE = "rooms:create"

    APPROVALS_DECIDE = "approvals:decide"
    # Promoting past an environment's eval suites, with a reason the audit log keeps.
    # Apart from `agents:publish`, so whoever promotes is not who waves the evals aside.
    PROMOTIONS_OVERRIDE = "promotions:override"
    # Watching a host and managing one are separate authorities. Reading a
    # connection's session list, its activity log and the ceilings its service
    # enforces answers "why did that agent get a 429", which is the question an
    # operator is paged about; pointing a connection at an address and attaching
    # a vault secret to it decides which host an agent's shell runs on. One
    # permission for both meant the second had to be granted to permit the first.
    CONNECTIONS_VIEW = "connections:view"
    CONNECTIONS_MANAGE = "connections:manage"
    # Model profiles: which provider, endpoint and key every agent on a profile
    # sends its conversations to. Apart from `connections:manage` because an edit
    # moves every agent on the profile - agents the editor may not edit - and a
    # keyless endpoint can point them at any host.
    MODELS_MANAGE = "models:manage"
    MCP_MANAGE = "mcp:manage"
    CHANNELS_MANAGE = "channels:manage"
    # Who is in the organization: names, emails, roles. Every role holds it - any
    # member may see who they work with - and it exists so an API key reads the
    # member list only when it was issued for that, not as a side effect of any
    # other scope.
    MEMBERS_VIEW = "members:view"
    MEMBERS_MANAGE = "members:manage"
    ROLES_MANAGE = "roles:manage"
    ORG_SETTINGS = "org:settings"
    ORG_DELETE = "org:delete"
    BUDGETS_MANAGE = "budgets:manage"
    RUNS_VIEW = "runs:view"
    AUDIT_READ = "audit:read"
    # Calling the standalone ML services - parsing a document, recognising a
    # scan, transcribing a recording, scanning text for personal data - without
    # starting an agent run. Its own permission because the caller is usually
    # not a person: it is another Urban Stack component holding a key, and
    # widening `agents:run` to cover it would have handed every such integration
    # the ability to spend the organization's model budget as well.
    ML_INVOKE = "ml:invoke"
    # Organization API keys (#1794). Creating one for yourself is everyday work -
    # a script that uploads into your own knowledge base - and the key can never
    # reach further than its issuer does. Your own keys are always yours to see
    # and revoke. Seeing everybody's and revoking everybody's are the
    # administration of that, and two authorities rather than one: an auditor
    # reviews every key without being able to cut off somebody's integration.
    API_KEYS_CREATE = "api_keys:create"
    API_KEYS_VIEW = "api_keys:view"
    API_KEYS_REVOKE = "api_keys:revoke"
    PERSONAL_CONSENT = "personal:consent"
    """Let an explicitly authorized key or client consent to the issuer's personal sources."""
    MCP_PERSONAL_USE = "mcp:personal:use"
    """Delegate the issuer's own MCP connections to external agent runs."""


RESOURCE_PERMS: frozenset[Perm] = frozenset(
    {
        Perm.AGENTS_VIEW,
        Perm.AGENTS_CONFIGURATION,
        Perm.AGENTS_EDIT,
        Perm.AGENTS_PUBLISH,
        Perm.AGENTS_RUN,
        Perm.COLLECTIONS_VIEW,
        Perm.COLLECTIONS_EDIT,
        Perm.SKILLS_VIEW,
        Perm.SKILLS_EDIT,
        Perm.CONTEXT_VIEW,
        Perm.CONTEXT_EDIT,
        Perm.TABLES_VIEW,
        Perm.TABLES_EDIT,
        Perm.WORKFLOWS_VIEW,
        Perm.WORKFLOWS_EDIT,
        Perm.WORKFLOWS_RUN,
        Perm.SECRETS_VIEW,
        Perm.SECRETS_EDIT,
        Perm.ARTIFACTS_VIEW,
        Perm.ARTIFACTS_EDIT,
        Perm.DATASETS_VIEW,
        Perm.DATASETS_EDIT,
        Perm.DATASETS_RUN,
        Perm.EVENT_SOURCES_VIEW,
        Perm.EVENT_SOURCES_USE,
        Perm.EVENT_SOURCES_EDIT,
        Perm.PROJECTS_VIEW,
        Perm.PROJECTS_USE,
        Perm.PROJECTS_EDIT,
        # Per connection since an organization's MCP server can be narrowed to the
        # groups that use it (#2072): Finance's ledger server is Finance's.
        Perm.MCP_MANAGE,
    }
)


class Scope(StrEnum):
    """How much of a resource type a permission reaches.

    Ordered: `NONE < OWN < SHARED < TEAM < ALL`. Comparison is what makes
    "effective access = max(role, grant)" expressible, so use the operators
    rather than comparing the string values.
    """

    NONE = "none"
    OWN = "own"
    SHARED = "shared"
    TEAM = "team"
    ALL = "all"

    @property
    def rank(self) -> int:
        return _SCOPE_ORDER[self]

    @staticmethod
    def _other_rank(other: object) -> int:
        """Rank of the operand, refusing anything that is not a Scope.

        Returning `NotImplemented` would be the usual convention, but `Scope`
        subclasses `str`: Python would fall back to string comparison, which
        orders the values alphabetically (`all < none < own`) - the opposite of
        what they mean. A silent wrong answer in an authorization check is worse
        than a loud one, so mixed comparisons raise.
        """
        if not isinstance(other, Scope):
            raise TypeError(f"Scope can only be compared to Scope, not {type(other).__name__}")
        return other.rank

    def __lt__(self, other: object) -> bool:
        return self.rank < self._other_rank(other)

    def __le__(self, other: object) -> bool:
        return self.rank <= self._other_rank(other)

    def __gt__(self, other: object) -> bool:
        return self.rank > self._other_rank(other)

    def __ge__(self, other: object) -> bool:
        return self.rank >= self._other_rank(other)


_SCOPE_ORDER: dict[Scope, int] = {
    Scope.NONE: 0,
    Scope.OWN: 1,
    Scope.SHARED: 2,
    Scope.TEAM: 3,
    Scope.ALL: 4,
}


class OrgRoleName(StrEnum):
    """The role names a membership row may hold.

    Nothing seeds these and there is no roles table: a role is a string on
    `organization_members`, and what it *means* is `ROLE_PERMS` below. Adding a
    role is an edit here, not a migration - which is the point of composing
    roles from permissions rather than storing them.

    The column carries no CHECK constraint, unlike `resource_grants.level`.
    What keeps an invented role out is a `field_validator` on the member and
    invitation schemas; if one ever got through, `ROLE_PERMS.get` would answer
    with no permissions rather than with somebody else's.

    These six are not user-editable. An organization adds its own as custom
    roles (`custom_roles`): a membership holding one carries the role string
    :data:`CUSTOM_ROLE` and the custom role's id, and what it means is that
    row's permissions rather than an entry here.
    """

    OWNER = "owner"
    ADMIN = "admin"
    BUILDER = "builder"
    OPERATOR = "operator"
    MEMBER = "member"
    VIEWER = "viewer"


_ALL_GLOBAL: dict[Perm, Scope] = {perm: Scope.ALL for perm in Perm if perm not in RESOURCE_PERMS}

ROLE_PERMS: dict[str, dict[Perm, Scope]] = {
    OrgRoleName.OWNER: {
        **_ALL_GLOBAL,
        Perm.SECRETS_VIEW: Scope.ALL,
        Perm.SECRETS_EDIT: Scope.ALL,
        Perm.AGENTS_VIEW: Scope.ALL,
        Perm.AGENTS_CONFIGURATION: Scope.ALL,
        Perm.AGENTS_EDIT: Scope.ALL,
        Perm.AGENTS_PUBLISH: Scope.ALL,
        Perm.AGENTS_RUN: Scope.ALL,
        Perm.COLLECTIONS_VIEW: Scope.ALL,
        Perm.COLLECTIONS_EDIT: Scope.ALL,
        Perm.SKILLS_VIEW: Scope.ALL,
        Perm.SKILLS_EDIT: Scope.ALL,
        Perm.CONTEXT_VIEW: Scope.ALL,
        Perm.CONTEXT_EDIT: Scope.ALL,
        Perm.TABLES_VIEW: Scope.ALL,
        Perm.TABLES_EDIT: Scope.ALL,
        Perm.WORKFLOWS_VIEW: Scope.ALL,
        Perm.WORKFLOWS_EDIT: Scope.ALL,
        Perm.WORKFLOWS_RUN: Scope.ALL,
        Perm.ARTIFACTS_VIEW: Scope.ALL,
        Perm.ARTIFACTS_EDIT: Scope.ALL,
        Perm.DATASETS_VIEW: Scope.ALL,
        Perm.DATASETS_EDIT: Scope.ALL,
        Perm.DATASETS_RUN: Scope.ALL,
        Perm.PROJECTS_VIEW: Scope.ALL,
        Perm.PROJECTS_USE: Scope.ALL,
        Perm.PROJECTS_EDIT: Scope.ALL,
        Perm.MCP_MANAGE: Scope.ALL,
        Perm.EVENT_SOURCES_VIEW: Scope.ALL,
        Perm.EVENT_SOURCES_USE: Scope.ALL,
        Perm.EVENT_SOURCES_EDIT: Scope.ALL,
    },
    # Admin runs the org day to day but cannot delete it.
    OrgRoleName.ADMIN: {
        **{perm: Scope.ALL for perm in _ALL_GLOBAL if perm is not Perm.ORG_DELETE},
        Perm.SECRETS_VIEW: Scope.ALL,
        Perm.SECRETS_EDIT: Scope.ALL,
        Perm.AGENTS_VIEW: Scope.ALL,
        Perm.AGENTS_CONFIGURATION: Scope.ALL,
        Perm.AGENTS_EDIT: Scope.ALL,
        Perm.AGENTS_PUBLISH: Scope.ALL,
        Perm.AGENTS_RUN: Scope.ALL,
        Perm.COLLECTIONS_VIEW: Scope.ALL,
        Perm.COLLECTIONS_EDIT: Scope.ALL,
        Perm.SKILLS_VIEW: Scope.ALL,
        Perm.SKILLS_EDIT: Scope.ALL,
        Perm.CONTEXT_VIEW: Scope.ALL,
        Perm.CONTEXT_EDIT: Scope.ALL,
        Perm.TABLES_VIEW: Scope.ALL,
        Perm.TABLES_EDIT: Scope.ALL,
        Perm.WORKFLOWS_VIEW: Scope.ALL,
        Perm.WORKFLOWS_EDIT: Scope.ALL,
        Perm.WORKFLOWS_RUN: Scope.ALL,
        Perm.ARTIFACTS_VIEW: Scope.ALL,
        Perm.ARTIFACTS_EDIT: Scope.ALL,
        Perm.DATASETS_VIEW: Scope.ALL,
        Perm.DATASETS_EDIT: Scope.ALL,
        Perm.DATASETS_RUN: Scope.ALL,
        Perm.PROJECTS_VIEW: Scope.ALL,
        Perm.PROJECTS_USE: Scope.ALL,
        Perm.PROJECTS_EDIT: Scope.ALL,
        Perm.MCP_MANAGE: Scope.ALL,
        Perm.EVENT_SOURCES_VIEW: Scope.ALL,
        Perm.EVENT_SOURCES_USE: Scope.ALL,
        Perm.EVENT_SOURCES_EDIT: Scope.ALL,
    },
    # Builder sees the whole org to learn from it, but edits only what is theirs
    # or was shared with them - so one builder cannot rewrite another's agent.
    OrgRoleName.BUILDER: {
        Perm.AGENTS_VIEW: Scope.ALL,
        Perm.AGENTS_CONFIGURATION: Scope.ALL,
        Perm.AGENTS_EDIT: Scope.SHARED,
        Perm.AGENTS_PUBLISH: Scope.SHARED,
        Perm.AGENTS_RUN: Scope.ALL,
        Perm.COLLECTIONS_VIEW: Scope.ALL,
        Perm.COLLECTIONS_EDIT: Scope.SHARED,
        Perm.SKILLS_VIEW: Scope.ALL,
        Perm.SKILLS_EDIT: Scope.SHARED,
        Perm.CONTEXT_VIEW: Scope.ALL,
        Perm.CONTEXT_EDIT: Scope.SHARED,
        Perm.TABLES_VIEW: Scope.ALL,
        Perm.TABLES_EDIT: Scope.SHARED,
        Perm.TABLES_CREATE: Scope.ALL,
        Perm.WORKFLOWS_VIEW: Scope.ALL,
        Perm.WORKFLOWS_EDIT: Scope.SHARED,
        Perm.WORKFLOWS_CREATE: Scope.ALL,
        Perm.WORKFLOWS_RUN: Scope.ALL,
        Perm.ARTIFACTS_VIEW: Scope.ALL,
        Perm.ARTIFACTS_EDIT: Scope.SHARED,
        Perm.DATASETS_VIEW: Scope.ALL,
        Perm.DATASETS_EDIT: Scope.SHARED,
        Perm.DATASETS_RUN: Scope.ALL,
        # A project holds people's own files, so unlike agents a builder does not
        # see every one of them - only what is theirs or shared with them.
        Perm.PROJECTS_VIEW: Scope.SHARED,
        Perm.PROJECTS_USE: Scope.SHARED,
        Perm.PROJECTS_EDIT: Scope.SHARED,
        Perm.SECRETS_VIEW: Scope.SHARED,
        Perm.SECRETS_EDIT: Scope.OWN,
        # The organization's servers, its own, and those shared with its groups -
        # not a department's server narrowed to somebody else's group.
        Perm.MCP_MANAGE: Scope.SHARED,
        # Both halves, spelled out. Nothing in this catalog models one permission
        # implying another - `agents:edit` does not carry `agents:view` either -
        # so a role that manages connections is given the read as well, or it
        # loses the listing it used to have.
        Perm.CONNECTIONS_VIEW: Scope.ALL,
        Perm.CONNECTIONS_MANAGE: Scope.ALL,
        Perm.MODELS_MANAGE: Scope.ALL,
        Perm.RUNS_VIEW: Scope.ALL,
        Perm.ML_INVOKE: Scope.ALL,
        Perm.API_KEYS_CREATE: Scope.ALL,
        Perm.ROOMS_CREATE: Scope.ALL,
        Perm.PERSONAL_CONSENT: Scope.ALL,
        Perm.MCP_PERSONAL_USE: Scope.ALL,
        Perm.MEMBERS_VIEW: Scope.ALL,
        Perm.AGENTS_CREATE: Scope.ALL,
        Perm.COLLECTIONS_CREATE: Scope.ALL,
        Perm.SKILLS_CREATE: Scope.ALL,
        Perm.CONTEXT_CREATE: Scope.ALL,
        Perm.SECRETS_CREATE: Scope.ALL,
        Perm.ARTIFACTS_CREATE: Scope.ALL,
        Perm.DATASETS_CREATE: Scope.ALL,
        Perm.EVENT_SOURCES_CREATE: Scope.ALL,
        Perm.PROJECTS_CREATE: Scope.ALL,
        Perm.EVENT_SOURCES_VIEW: Scope.SHARED,
        Perm.EVENT_SOURCES_USE: Scope.SHARED,
        Perm.EVENT_SOURCES_EDIT: Scope.OWN,
    },
    # Operator keeps the running system healthy: approves, watches, reruns -
    # but does not build. `connections:view` without `connections:manage` is
    # that sentence applied to the hosts: how much memory a sandbox is allowed
    # and what is running on one are answers to a page, and neither is reached
    # by anything that can point a host at a new address.
    OrgRoleName.OPERATOR: {
        Perm.AGENTS_VIEW: Scope.ALL,
        Perm.AGENTS_CONFIGURATION: Scope.OWN,
        Perm.AGENTS_RUN: Scope.ALL,
        Perm.COLLECTIONS_VIEW: Scope.ALL,
        Perm.SKILLS_VIEW: Scope.ALL,
        Perm.CONTEXT_VIEW: Scope.ALL,
        Perm.TABLES_VIEW: Scope.ALL,
        Perm.WORKFLOWS_VIEW: Scope.ALL,
        Perm.WORKFLOWS_RUN: Scope.ALL,
        Perm.ARTIFACTS_VIEW: Scope.ALL,
        Perm.DATASETS_VIEW: Scope.ALL,
        Perm.DATASETS_RUN: Scope.ALL,
        Perm.PROJECTS_VIEW: Scope.SHARED,
        Perm.PROJECTS_USE: Scope.SHARED,
        Perm.PROJECTS_EDIT: Scope.OWN,
        Perm.SECRETS_VIEW: Scope.SHARED,
        Perm.APPROVALS_DECIDE: Scope.ALL,
        Perm.CONNECTIONS_VIEW: Scope.ALL,
        Perm.RUNS_VIEW: Scope.ALL,
        Perm.ML_INVOKE: Scope.ALL,
        Perm.API_KEYS_CREATE: Scope.ALL,
        Perm.ROOMS_CREATE: Scope.ALL,
        Perm.PERSONAL_CONSENT: Scope.ALL,
        Perm.MCP_PERSONAL_USE: Scope.ALL,
        Perm.MEMBERS_VIEW: Scope.ALL,
        Perm.PROJECTS_CREATE: Scope.ALL,
        Perm.EVENT_SOURCES_VIEW: Scope.SHARED,
        Perm.EVENT_SOURCES_USE: Scope.SHARED,
    },
    # Member is the everyday user: builds their own agents, sees nobody else's
    # unless it was shared.
    OrgRoleName.MEMBER: {
        Perm.AGENTS_VIEW: Scope.SHARED,
        Perm.AGENTS_CONFIGURATION: Scope.OWN,
        Perm.AGENTS_EDIT: Scope.OWN,
        Perm.AGENTS_RUN: Scope.SHARED,
        Perm.COLLECTIONS_VIEW: Scope.SHARED,
        Perm.COLLECTIONS_EDIT: Scope.OWN,
        Perm.SKILLS_VIEW: Scope.SHARED,
        Perm.SKILLS_EDIT: Scope.OWN,
        Perm.CONTEXT_VIEW: Scope.SHARED,
        Perm.CONTEXT_EDIT: Scope.OWN,
        Perm.TABLES_VIEW: Scope.SHARED,
        Perm.TABLES_EDIT: Scope.OWN,
        Perm.TABLES_CREATE: Scope.ALL,
        Perm.WORKFLOWS_VIEW: Scope.SHARED,
        Perm.WORKFLOWS_EDIT: Scope.OWN,
        Perm.WORKFLOWS_CREATE: Scope.ALL,
        Perm.WORKFLOWS_RUN: Scope.SHARED,
        Perm.ARTIFACTS_VIEW: Scope.SHARED,
        Perm.ARTIFACTS_EDIT: Scope.OWN,
        Perm.DATASETS_VIEW: Scope.SHARED,
        Perm.DATASETS_EDIT: Scope.OWN,
        Perm.DATASETS_RUN: Scope.SHARED,
        Perm.PROJECTS_VIEW: Scope.SHARED,
        Perm.PROJECTS_USE: Scope.SHARED,
        Perm.PROJECTS_EDIT: Scope.OWN,
        Perm.SECRETS_VIEW: Scope.SHARED,
        Perm.SECRETS_EDIT: Scope.OWN,
        Perm.ML_INVOKE: Scope.ALL,
        Perm.API_KEYS_CREATE: Scope.ALL,
        Perm.ROOMS_CREATE: Scope.ALL,
        Perm.PERSONAL_CONSENT: Scope.ALL,
        Perm.MCP_PERSONAL_USE: Scope.ALL,
        Perm.MEMBERS_VIEW: Scope.ALL,
        Perm.AGENTS_CREATE: Scope.ALL,
        Perm.COLLECTIONS_CREATE: Scope.ALL,
        Perm.SKILLS_CREATE: Scope.ALL,
        Perm.CONTEXT_CREATE: Scope.ALL,
        Perm.SECRETS_CREATE: Scope.ALL,
        Perm.ARTIFACTS_CREATE: Scope.ALL,
        Perm.DATASETS_CREATE: Scope.ALL,
        Perm.EVENT_SOURCES_CREATE: Scope.ALL,
        Perm.PROJECTS_CREATE: Scope.ALL,
        Perm.EVENT_SOURCES_VIEW: Scope.SHARED,
        Perm.EVENT_SOURCES_USE: Scope.SHARED,
        Perm.EVENT_SOURCES_EDIT: Scope.OWN,
    },
    OrgRoleName.VIEWER: {
        Perm.AGENTS_VIEW: Scope.SHARED,
        Perm.AGENTS_CONFIGURATION: Scope.OWN,
        Perm.COLLECTIONS_VIEW: Scope.SHARED,
        Perm.SKILLS_VIEW: Scope.SHARED,
        Perm.CONTEXT_VIEW: Scope.SHARED,
        Perm.WORKFLOWS_VIEW: Scope.SHARED,
        Perm.TABLES_VIEW: Scope.SHARED,
        Perm.ARTIFACTS_VIEW: Scope.SHARED,
        Perm.DATASETS_VIEW: Scope.SHARED,
        Perm.PROJECTS_VIEW: Scope.SHARED,
        Perm.MEMBERS_VIEW: Scope.ALL,
        Perm.EVENT_SOURCES_VIEW: Scope.SHARED,
    },
}


CUSTOM_ROLE = "custom"
"""The role string a membership carries while it holds a custom role.

Deliberately not a key of `ROLE_PERMS`: a context built from it without the
custom role's permissions (:attr:`AuthContext.role_perms`) holds nothing rather
than somebody else's authority.
"""

NOT_IN_CUSTOM_ROLES: frozenset[Perm] = frozenset(
    {Perm.ROLES_MANAGE, Perm.MEMBERS_MANAGE, Perm.ORG_DELETE}
)
"""Permissions a custom role may never hold.

Administering roles and members stays with Owner and Admin: a custom role
holding `roles:manage` would let somebody other than them hand out roles, and
`members:manage` invites people at a role. `org:delete` is the Owner's alone.
"""

RoleGrants = tuple[tuple[Perm, Scope], ...]
"""A custom role's permissions in a hashable form, as :class:`AuthContext` holds them."""


def parse_role_perms(raw: Mapping[str, str]) -> dict[Perm, Scope]:
    """A stored custom role's permissions, keeping only catalog values.

    A permission removed from the catalog after the role was saved is dropped
    rather than raising: the role then holds less, never something unknown.
    """
    known = {perm.value: perm for perm in Perm}
    scopes = {scope.value: scope for scope in Scope}
    return {
        known[name]: scopes[scope]
        for name, scope in raw.items()
        if name in known and scope in scopes and scopes[scope] is not Scope.NONE
    }


def role_perms_of(role: str, custom: RoleGrants | None = None) -> dict[Perm, Scope]:
    """What a role means: a built-in role's catalog entry, or a custom role's grants."""
    if role == CUSTOM_ROLE:
        return dict(custom or ())
    return dict(ROLE_PERMS.get(role, {}))


def role_has(role: str, permission: Perm, custom: RoleGrants | None = None) -> bool:
    """Whether a role holds a permission, ignoring resource scope.

    For code that has a role string but no request - a service checking what the
    *other* party may do, a background job reasoning about a stored membership.
    Call sites check permissions rather than role names for the same reason
    endpoints do: adding a role should never mean editing an authorization
    check. A membership holding a custom role passes its grants as `custom`
    (`OrganizationMember.role_perms`); without them it holds nothing.
    """
    return role_perms_of(role, custom).get(permission, Scope.NONE) is not Scope.NONE


def outranks(holder: Mapping[Perm, Scope], offered: Mapping[Perm, Scope]) -> bool:
    """Whether `holder` strictly exceeds `offered`: everything it holds, at least as
    widely, and something more.

    The rule for every role decision - assigning a role, and defining, changing or
    deleting a custom one - so nobody hands out or shapes authority they do not
    hold, and nobody creates their own level.
    """
    return covers_permissions(holder, offered) and not covers_permissions(offered, holder)


def covers_permissions(holder: Mapping[Perm, Scope], offered: Mapping[Perm, Scope]) -> bool:
    """Whether `holder` holds everything `offered` does, at least as widely."""
    return all(holder.get(perm, Scope.NONE) >= scope for perm, scope in offered.items())


def assignable_roles(role: str) -> frozenset[str]:
    """The roles a member holding `role` may hand out.

    A role may only assign one whose authority it *strictly* exceeds: every
    permission the offered role holds, held at least as widely by the assigner,
    and something the assigner holds that the offered role does not. So nobody
    assigns their own level - promoting a peer to it is an ownership decision,
    not a management one - and nobody at all assigns `owner`, since no role
    outranks it. Ownership moves through
    :meth:`app.services.member.MemberService.transfer_ownership`, which demotes
    the outgoing owner in the same breath.

    Derived from the catalog rather than from a role name, which is the whole
    point: the ceiling this replaced compared against the literal `"admin"`, so
    a role other than Admin holding `roles:manage` passed it unseen and could
    mint a second owner (#672). An unknown role holds nothing and so may assign
    nothing.
    """
    held = ROLE_PERMS.get(role, {})
    return assignable_by(held)


def assignable_by(held: Mapping[Perm, Scope]) -> frozenset[str]:
    """The built-in roles a holder of `held` strictly outranks (:func:`outranks`)."""
    return frozenset(name for name, perms in ROLE_PERMS.items() if outranks(held, perms))


# The role an anonymous context carries. Deliberately not a member of
# :class:`OrgRoleName` and deliberately not a key of `ROLE_PERMS`, so it
# cannot pick up permissions from a later edit to either.
_NO_ROLE = "anonymous"


class Credential(StrEnum):
    SESSION = "session"
    API_KEY = "api_key"
    NONE = "none"


@dataclass(frozen=True)
class AuthContext:
    """Who is asking, in which organization, and what that lets them do.

    Built once per request by :func:`app.api.deps.get_auth_context` and passed
    to whatever needs to make a decision, so a route never re-derives it.

    `user_id` is optional, and that is a statement rather than a convenience.
    Every run on this platform has a subject - budgets, resource grants, the
    audit trail and the approval gate all key on one, and
    :mod:`app.services.channels.mentions` refuses an unlinked chat identity for
    exactly that reason. A surface open to anonymous visitors breaks the
    invariant, and the honest answer is to make its absence visible in the type
    so every consumer has to handle it, rather than to invent a fallback user
    whose runs nobody could be held to. What such a run *is* accountable to is
    the exposure that admitted it.
    """

    user_id: UUID | None
    organization_id: UUID
    role: str
    is_app_admin: bool = False
    """Whether the subject's *account* is an app admin (a fact).

    Not the bypass decision. Live vs deferred and key `deployment:admin` are
    :attr:`execution` and :attr:`deployment_admin_granted`; the engine's
    `app_admin_bypass` decides from those facts.
    """

    deployment_admin_granted: bool = False
    """Whether a presented API key carries `deployment:admin` (fact)."""

    execution: Literal[
        "request", "job", "trigger_fire", "workflow_dispatch", "socket", "channel"
    ] = "request"
    """How this context was built; feeds `app_admin_bypass` via context facts."""

    custom_role_id: UUID | None = None
    role_perms: RoleGrants | None = None
    """A custom role's permissions, when `role` is :data:`CUSTOM_ROLE`.

    Read with the membership in the same query (`OrganizationMember.role_perms`),
    so an edit to the role reaches the next request. Ignored for a built-in role.
    """

    channel_identity_id: UUID | None = None
    """The chat account that asked, when the asker is not a person.

    Beside `user_id` rather than instead of it, because in a group chat the two
    are different answers: the turn runs as the binding's creator, and this is
    who typed it. It decides nothing - no permission reads it - and travels here
    only because every consumer that opens a run already holds this object
    (#639).
    """

    subject_is_publisher_fallback: bool = False
    """Whether `user_id` is a stand-in for an unidentified asker, or absent for an agent run.

    On a hosted or embedded surface there is no signed-in person, so
    `PrincipalService.for_public_surface` runs the turn as the agent's publisher: `user_id` is the
    owner, not whoever is actually chatting. This is how a consumer tells that
    apart from a real subject (web chat, API, a linked member), where `user_id`
    *is* the asker. Like `channel_identity_id` it decides no permission - it
    exists so a person store can refuse to attribute a stranger's note to the
    owner rather than leak it into the owner's store (#788).

    The full list of assignment sites is pinned by
    `tests/integration/test_publisher_standing.py::test_only_named_principals_set_the_fallback_flag`.
    Public surfaces stand in for visitors, queued jobs for their submitter and
    agent identities for the agent itself. Unattended triggers use the creator
    as authority unless the creator explicitly opted in to personal execution.
    Trigger readiness checks preserve that decision. Scheduled evaluations
    run under the suite owner's authority without a person present.
    """

    fired_as_creator: Literal["schedule", "event"] | None = None
    """Set when a trigger fires acting as its creator, and which kind fired (#2027).

    Then `user_id` is the creator as a real subject: their memory and their own
    MCP connections are open, as in their own chat. On the creator's terms,
    though, not all of them: a schedule may write their memory and an event may
    only read it, because an event's prompt carries a mail or a webhook body
    nobody vetted and a note written from it would be read by every later chat;
    and their past conversations stay closed to search either way.
    """

    api_key_id: UUID | None = None
    """The organization API key this request authenticated with, if any (#1794).

    `user_id` is still the member who issued it - every budget, grant and audit
    entry keys on a person - and this names the credential that person handed to
    a script, so an audit entry can say which key acted.
    """

    projected_credential: Credential | None = None
    """A policy projection may know the kind of credential without its identifier."""

    key_scopes: frozenset[Perm] | None = None
    """What the key was issued for, or `None` for a session.

    Effective permissions are the issuer's *current* role intersected with this,
    in :attr:`permissions`, so a key never reaches further than its issuer does
    today: demoting the issuer narrows every key they hold without touching one.
    A grant on a single row widens a role, never a key - see :meth:`key_allows`.
    """

    source_run_id: UUID | None = None
    """Internal credential bound to one run; never supplied by the model."""

    key_internal: bool = False
    """The key is a run credential the platform minted for an agent, not one the person issued.

    A person-issued key or MCP token needs explicit `personal:consent` to make
    standing decisions about personal sources. A run credential is an agent
    acting for them, which may be following text nobody vetted.
    """

    source_conversation_id: UUID | None = None
    """A private chat carried by a platform-issued run credential.

    Services still authorize the target before using it. External API keys and
    OAuth tokens never supply this hint.
    """

    routine_id: UUID | None = None
    """Trusted origin set by the trigger worker, never accepted from a public API request."""

    routine_source_policy_id: UUID | None = None
    """Exact reviewed source ceiling admitted by the trigger worker."""

    routine_dispatch_id: UUID | None = None
    """Trusted trigger fire identity, recorded as immutable run provenance."""

    routine_activation_id: UUID | None = None
    """A durable device activation, set only by its trigger worker before run admission."""

    routine_manual: bool = False
    """Run now on a paused trigger, set by the trigger worker: the run may go on while paused."""

    routine_kind: Literal["trigger", "watch"] = "trigger"

    principal_agent_id: UUID | None = None
    """The agent this context *is*, when a run acts as the agent and as no member.

    Only :meth:`app.services.authz.PrincipalService.for_agent_identity` sets it. With it the context
    has no `user_id` and no role, so it holds no permission of its own: what it
    may reach is `agent_grants`, read through `resolve_access` and nowhere else.
    """

    agent_grants: frozenset[tuple[str, UUID, str]] = frozenset()
    """What an agent principal may reach: `(resource type key, resource id, grant level)`.

    Strings rather than the resource-type and grant-level objects, so `core` does
    not import the models. Set only by :meth:`app.services.authz.PrincipalService.for_agent_identity`,
    and honoured only while `principal_agent_id` is set; on any other context it
    is inert. Permission comes from it solely through `resolve_access`.
    """

    @property
    def credential(self) -> Credential:
        if self.api_key_id is not None:
            return Credential.API_KEY
        return self.projected_credential or Credential.SESSION

    @classmethod
    def anonymous(cls, organization_id: UUID) -> AuthContext:
        """A context for a visitor nobody can name.

        The base of every subject-less context, so "where can one come from" is
        a grep rather than an audit: `PrincipalService.for_agent_identity` starts from this one and
        only adds the agent's grants. It holds no permission and
        reaches no row; whatever such a run is allowed to do comes from the
        exposure that admitted it, which was created by somebody who *did* have
        a role.
        """
        return cls(user_id=None, organization_id=organization_id, role=_NO_ROLE)

    @property
    def runs_for_member(self) -> bool:
        """Whether `user_id` is a member whose own current authority this run carries.

        A person at the keyboard, and the author of a fired routine or watch: an
        unattended run is admitted under its creator's membership, checked again
        at every tool (`app.services.routine_authority`), even when it may not
        act *as* them. Not a publisher standing in for a visitor nobody can name,
        whose `user_id` lends authority nobody chose to lend to this asker.
        """
        return self.user_id is not None and (
            not self.subject_is_publisher_fallback or self.routine_id is not None
        )

    @property
    def acts_as_agent(self) -> bool:
        """Whether this run is the agent itself rather than a member or a visitor.

        True only for a context built by :meth:`app.services.authz.PrincipalService.for_agent_identity`.
        It grants nothing by itself: reach comes from `agent_grants`.
        """
        return self.principal_agent_id is not None

    @property
    def is_anonymous(self) -> bool:
        """Whether there is a person behind this context."""
        return self.user_id is None

    @property
    def subject_id(self) -> UUID:
        """The person this context is, for work that cannot be done by nobody.

        Most of what a service does keys on a person: an audit entry names an
        actor, an approval names who decided it, and a listing of "mine plus
        what was shared with me" is meaningless without a me. Those call sites
        read this instead of :attr:`user_id`, which keeps their typing honest
        and - more usefully - makes "this needs a person" something the code
        says rather than assumes.

        Raises:
            AuthorizationError: If there is no subject. Loudly, and here: an
                authenticated path that reached this far has a person, and
                letting the absence travel writes an entry naming nobody -
                indistinguishable from the two writers that legitimately name
                nobody, and by then the request has half happened. A caller
                that genuinely has no session reads :attr:`user_id` instead,
                deliberately.
        """
        if self.user_id is None:
            raise AuthorizationError(
                message="This needs a signed-in subject, and this request has none",
                details={"org_id": str(self.organization_id)},
            )
        return self.user_id
