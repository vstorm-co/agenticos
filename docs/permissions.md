# Permissions

One rule, which the whole codebase follows:

!!! quote "Permissions are defined in code. Roles are composed from them."

    Call sites check **permissions**, never role names — so adding or re-shaping a
    role never means editing an endpoint.

The catalog is [`app/core/permissions.py`](reference/permissions.md). It is the
single source of truth, and this page explains it.

!!! warning "There are three layers, and they are independent"

    They do not form a hierarchy and none implies another. Most confusion about
    access on this platform comes from assuming otherwise.

    There used to be a fourth - a `users.role` column of `admin` | `user`,
    inherited from the project template, with `User.has_role()`, `RoleChecker`
    and a `CurrentAdmin` alias behind it. It was removed before the migration chain was squashed. It
    was a third answer to a question the two below already answered, and it
    agreed with neither: an account called `admin@example.com` sat at
    `role = 'user'`, which reads as a broken installation and sent people to fix
    the wrong layer.

    It was not quite inert, which is why removing it was a behaviour change:
    `GET /conversations/{id}` and its `/messages` sibling dropped the ownership
    filter for anybody whose `role` said `admin`. There is no cross-user
    conversation *read* anywhere now: the deployment-wide browser was removed in
    favour of Activity, and `/admin/conversations?user_id=` lists one account's
    threads without opening any of them.

```mermaid
flowchart TD
    subgraph L1["Layer 1 · the deployment"]
        A["<code>users.is_app_admin</code><br/>a boolean outside every organization"]
    end
    subgraph L2["Layer 2 · the organization"]
        B["a row in <code>organization_members</code><br/>carrying a name from <code>OrgRoleName</code>"]
    end
    subgraph L3["Layer 3 · one row"]
        C["<code>resource_grants</code><br/>and a resource's own visibility"]
    end
    A -.->|"bypasses, and the audit log is what holds it"| B
    B -->|"role scope"| E{{"effective access<br/><code>max(role scope, grant)</code>"}}
    C -->|"grant on that row"| E
```

## Layer 1: `users.is_app_admin` - the deployment superadmin

A boolean on the user, entirely outside organizations. Two effects:

1. **A gate on deployment routes.** `CurrentAppAdmin` guards `/admin/users`,
   `/admin/stats`, `/admin/conversations` (a listing, never a transcript),
   `/admin/ratings`, `/admin/announcements`, `/admin/notifications/deliveries`
   and the bulk `/rag` endpoints. Announcements sit here rather than behind a
   `Perm` because every entry in the permission catalog resolves against one
   organization, and none of them can express "every organization"
   ([Governance](governance.md#alerts)).
2. **Live administrative access.** `PrincipalService` checks the execution
   context and credential. An administrator using a session or live socket can
   act across the deployment where the route admits them. An API key also needs
   `deployment:admin` and remains limited to its issued scopes. Organization
   admission and ownership checks still apply.

Queued jobs, workflows, recurring runs and linked channel messages use the
member's current role. They cannot inherit administrative access from a past
session. The account flag remains available for auditing. The decision lives
in `app.services.authz.policies.app_admin_bypass`.

```bash
# Grant, or revoke with --revoke.
agenticos cmd create-app-admin someone@example.com
```

`agenticos cmd bootstrap` also grants it to the owner it creates, idempotently.

!!! note "A fresh clone, an old database"

    If `/admin` is refused for the account bootstrap created, the database was
    almost certainly bootstrapped before that grant existed. The column defaults
    to `false` and nothing backfills it. Run `create-app-admin` above.

## Layer 2: the organization role

A row in `organization_members` - one per organization per user - carrying a value
from `OrgRoleName`. This is where the great majority of decisions are made.

Two kinds of permission, and they behave differently.

**Global** permissions are binary and org-wide: `members:view`, `members:manage`, `roles:manage`,
`org:settings`, `org:delete`, `budgets:manage`, `approvals:decide`,
`promotions:override`, `connections:view`, `connections:manage`, `models:manage`, `channels:manage`,
`runs:view`, `audit:read`, `ml:invoke`, `api_keys:create`, `api_keys:view`, `api_keys:revoke`, `personal:consent`, `mcp:personal:use`, `rooms:create`.

**Creating** is a global permission of its own for each resource type:
`agents:create`, `collections:create`, `skills:create`, `context:create`, `tables:create`,
`workflows:create`, `secrets:create`, `artifacts:create`, `datasets:create`,
`event_sources:create` and `projects:create`. It carries no scope, because there is no row yet for a
scope to reach. It is separate from `edit` because a grant widens `edit` on one
row, and a share must never become the authority to add new rows. Every built-in
role holds `<resource>:create` exactly where it holds `<resource>:edit` at some
scope, so an Operator holds `projects:create` and no other. MCP connections are
the exception: `mcp:manage` covers adding one.

Preparing the installed AgenticOS starter requires permission to edit and publish that agent. If the organization has no starter yet, installation also requires `agents:create`.

When you create a resource, you can choose its initial audience, including named people and groups. Changing who can access it later requires edit access to that resource.

To save a new integration credential, you need `secrets:create`. You can load the setup form without `secrets:view`, which controls the list of stored credentials. To connect an application that can act on behalf of a user, you also need edit access to the selected credential.

Saving a chat visual as a new app requires `artifacts:create`. Updating a saved app requires `artifacts:edit` on that app. When an agent with
Apps enabled publishes a new page for a member, the service checks the current
membership before creating the page. A custom role needs `artifacts:create`.
Built-in roles keep their existing ability to publish through an authorized
run, including Operators. Updating an existing page still requires ownership
or edit access.

After undoing a skill suggestion, an agent editor who can review runs and read the unchanged skill can bind it again without creating a copy. Starting a skill test set requires both `datasets:create` and `datasets:edit`. The service configures scoring even for an empty set.

Organization memory requires `context:view` at `SHARED` or above. Group shares also require current membership in that group. The same limits apply to agent recall and Inbox notifications. Personal memory remains available separately.

API keys and OAuth grants issued
before the split gained the create permission for each `edit` they held
(`0494_create_permissions.py`).

The explicit `mcp:personal:use` scope lets external API or OAuth runs use the credential issuer's personal MCP connections. Select it under **Custom** and confirm this delegation; no preset, including **Full access**, includes it, and existing credentials keep organization-only access. It grants no personal memory, conversation search or routine consent. Approval resumes retain the original owner and credential; connected accounts, live key scopes and access to the root and discovered delegates are rechecked before personal tool calls.

Approving personal routines and watches requires the explicit `personal:consent` scope, selected under **Custom** when issuing a key or authorizing an MCP client. It is excluded from every preset, including **Full access**. The confirmation allows the credential to approve persistent routines and watches using your personal connections and data; ordinary `agents:run` and `runs:view` scopes do not. Existing keys and MCP authorizations gain no personal consent automatically.

`approvals:decide` answers the organization's approvals queue. A platform call that
always asks - the Architect accepting an improvement or publishing an agent - is the
exception: it runs with the platform authority of the person its run acts for, so
only that person, signed in as themselves, may approve it, and they need no
permission to do so. Anybody else holding `approvals:decide` may reject it, and an
API key or an impersonated session may not approve it. The queue marks such a call
with who may approve it.

Without `approvals:decide`, the queue lists only the person's own such calls, which their Inbox shows too, so a routine's call reaches
them though it was asked in no conversation.

`promotions:override` promotes a version onto an
[environment its eval suites guard](environments.md#guarding-a-promotion-with-evals)
although they have not passed on it, and changes which suites guard one. Owners
and admins hold it; promoting at all is still `agents:publish` on the agent.

`rooms:create` opens a [room](console.md#rooms), a conversation people share by
membership. Every built-in role except `viewer` has it. A custom role can also grant it. Who reads a room is decided by
membership, not by the role: an owner or admin who is not in a private room does
not see it, and an open room is found and joined, never read from outside.

`api_keys:create` lets a member issue [API keys](api.md#organization-api-keys)
for themselves, and everybody sees and revokes their own. `api_keys:view` lists
everybody's and `api_keys:revoke` revokes everybody's - two permissions, so a role
can review every key without being able to cut off somebody's integration. A key
holds a subset of the permissions here, never more than its issuer holds now.

!!! example "Why `ml:invoke` is not `agents:run`"

    The [ML services](ml-services.md) are called by another component holding a
    key, with no conversation and no agent. Folding them into `agents:run` would
    hand every such integration the ability to spend the organization's model
    budget as well, for no reason other than that both are "asking the platform
    to do work".

    Every role but `viewer` holds it, because reading a document's structure is
    not a privileged act; spending money on a model is.

!!! example "Why `connections:view` and `connections:manage` are two"

    Watching a sandbox host — its session list, its activity log, the memory and
    CPU ceilings its service enforces — is what answers "why did that agent just
    get a 429", a question an operator is paged about.

    Registering a host, pointing it at an address and attaching the vault secret
    that can start containers there is a different authority.

    Folded into one, an operator could only get the read by being granted create,
    edit and delete as well. Nothing here implies one permission from another, so a
    role that manages connections holds both.

    Model profiles are not part of it. Creating, changing and deleting one is
    `models:manage`, held by Owners, Admins and Builders. An edit moves every agent on
    the profile, including agents the editor cannot edit, and a profile with no
    key can be pointed at any host. Setting a profile's key, or moving the
    endpoint of a profile that has one, also needs `secrets:view` on that key
    ([Models](models.md#changing-a-profiles-key-or-endpoint)).

    `connections:manage` is also what lists the organization's sync integrations:
    the sources of every base, with their configuration, the vault secret each
    uses and their last error, and the unassigned ones. `/org/integrations`
    and `GET /rag/sync/sources` return that list, and the knowledge base wizard's
    offer to reuse one (`GET /kb/{kb_id}/sync-sources/org-integrations`) returns
    it without the base it is open on. Reading one base, or holding a grant on it,
    does not open that list. Without the permission, `GET /rag/sync/sources` lists only the sources that feed a base
    the caller reads, and the wizard leaves out the offer.

**Resource** permissions carry a `Scope`, because they answer the second question
a role cannot: not "may this role touch agents?" but *which* agents.

`mcp:manage` is one of them: an organization's MCP server can be narrowed to
groups or people, like a skill ([Departments](departments.md#a-departments-mcp-servers)).
A role holding it at `SHARED` sees the organization's servers, its own, and
those shared with it; `ALL` sees every one.

With `OWN`, a member can manage connections they created and connections
shared with them by an explicit grant. The management list, connection settings
and exports all apply that scope. A workflow or trigger can still bind a
server available to the whole organization. Binding it gives no right to
reconfigure it.

The Vault lists organization accounts for members with `connections:view`. Reconnecting or disconnecting an account requires `mcp:manage` on that account. The same check applies when a new consent would replace a connection for the same address.

Reauthorizing an organization server checks access to the existing connection by name or catalog entry. For new organization OAuth flows the callback checks the initiator’s current access again before completing consent.

Creating, editing or withdrawing a personal server template changes the gallery for the whole organization. These actions require at least `SHARED` scope on `mcp:manage`. A grant on an individual connection does not extend to its template.

The same scope is required to connect or replace an organization portal, change a mailbox polling interval, select a shared Outlook mailbox or a SharePoint site, or write mail through a workflow. Routines and workflows check access again before they run. Reading the connected account's own mailbox or OneDrive still works without this permission.

### Scope

Ordered `NONE < OWN < SHARED < TEAM < ALL`.

| Scope | Reaches |
| --- | --- |
| `NONE` | nothing |
| `OWN` | rows this person owns |
| `SHARED` | their own, plus anything org-visible |
| `TEAM` | their own, plus team-visible and org-visible |
| `ALL` | every row in the organization |

!!! info "Why the comparison operators are overloaded"

    `Scope` subclasses `str`, so without them Python would compare the values
    alphabetically - `all < none < own`, the opposite of what they mean. Mixed
    comparisons raise `TypeError` rather than returning a silently wrong answer,
    because a wrong answer in an authorization check is worse than a loud one.

`TEAM` is not used by any built-in role today; it exists for custom roles.

### The built-in roles

| Role | Idea | Agents | Secrets | Global |
| --- | --- | --- | --- | --- |
| `owner` | owns the organization | all `ALL` | `ALL` | everything, including `org:delete` |
| `admin` | runs it day to day | all `ALL` | `ALL` | everything **except** `org:delete` |
| `builder` | builds, and learns from the whole org | `view`/`run` `ALL`, `edit`/`publish` `SHARED` | `view` `SHARED`, `edit` `OWN` | `mcp:manage` `SHARED`, `connections:view`+`connections:manage`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `operator` | keeps the running system healthy | `view`/`run` `ALL`, no edit | `view` `SHARED` | `approvals:decide`, `connections:view`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `member` | the everyday user | `view`/`run` `SHARED`, `edit` `OWN` | `view` `SHARED`, `edit` `OWN` | `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `viewer` | reads | `view` `SHARED` | none | `members:view` |

The `builder` / `admin` distinction is the interesting one: a builder sees the
whole organization in order to learn from it, but edits only what is theirs or was
shared with them - so one builder cannot rewrite another's agent.

The six built-in roles are not user-editable, and nothing seeds them. A built-in
role is a string on the membership row, and what it means is `ROLE_PERMS` in
code - so changing one is an edit there rather than a migration, which is the
point of composing roles from permissions. An organization adds its own as
[custom roles](#custom-roles).

What keeps an invented role name out is a validator on the member and invitation
schemas, and if one ever got through, an unknown role resolves to no permissions
rather than to somebody else's.

### Who may hand out which role

Holding `roles:manage` says a member may change roles; it does not say *which*.
`assignable_roles` answers that from the catalog: a role may assign one whose
authority it strictly exceeds - every permission the offered role holds, held at
least as widely by the assigner, plus something the assigner holds that it does
not. Two consequences, and both are the point:

- **Nobody assigns `owner`**, because no role outranks it. Ownership moves
  through `POST /orgs/{id}/transfer-ownership`, which demotes the outgoing owner
  in the same breath; a role change that only promotes would leave two owners
  and an audit entry reading `member.role_changed` (#672). The transfer needs a
  [recent sign-in](api.md#confirming-its-you), as deleting the organization and
  inviting people do, and is recorded as `organization.ownership_transferred`.
- **Nobody assigns their own level.** An Admin may make a Builder or a Viewer,
  never a second Admin - promoting a peer to your own level is an ownership
  decision.

Derived from the catalog rather than from a role name, so a custom role is
bounded by what it actually holds. The ceiling this replaced compared
against the literal `"admin"` and could not see one at all - on the invitation
paths as well as on `change_role`, which is what #696 closed.

!!! warning "A page's organization is the one in its URL"

    `X-Organization-Id` travels on every request from the *active* selection, so a
    page acting on the organization in its path while reading permissions for the
    active one decides Acme's members by the caller's role in Globex.

The organizations list opens `/orgs/{id}/members` without switching, so that page
used to hold two notions of "which tenant".

They are one now. The dashboard's `ActiveOrgGuard` adopts the organization a path
names, before the page asks anything, so what a caller may do there is what they
may do *there* (#1032).

**An invitation is a link, and the sender always gets a copy of it.**

The invite dialog shows the link once, after sending, with a copy button — and
says whether the email carrying it actually left. Those are two facts rather than
one: a deployment with no `SMTP_*` configured mails nobody, which is every
deployment on its first day, and the dialog used to say "invitation sent" anyway.

The link is shown once because it is a bearer credential: nothing caches it, no
listing carries it, and no later request returns it. Closing the dialog is
therefore the moment it is gone — the invitation stays pending and can be revoked,
but a fresh link means a fresh invitation.

**The console computes the same relation rather than being told it.**

Every role picker — the two invite dialogs and the member details panel — offers what
`assignableRoles` in `frontend/src/lib/assignable-roles.ts` answers, over the role
catalog `GET /roles/catalog` already returns with each role's permissions.

It is arithmetic on the client for the same reason it is on the server: a picker
holding a *list* offered every role bar `owner` whoever was asking, so an Admin was
offered Admin and refused after typing the email address (#1028).

The member details panel offers role editing only when the server allows the caller to change that member and the catalog contains a role the caller can assign. Changing a role assigned by Directory or Discord requires confirming that the membership will become manually managed.

To transfer ownership, open another member's details on the **Members** page and
choose **Account actions** → **Transfer ownership**. Check the name and email
before confirming. You become an Admin. Only the new Owner can give ownership back.

Only the Owner acting in person can transfer a non-personal organization.
`POST /orgs/{id}/transfer-ownership` requires a recent sign-in. If the recipient's
account is disabled or has reached the deployment's organization limit, you
see the reason and both roles stay the same.

### Custom roles { #custom-roles }

An organization can define its own roles on the **Roles** page: a name, a
description, and any of the permissions above at any scope. A membership holding
one carries the role `custom` and the role's id, and what the role means is read
with the membership on every request.

The editor sends only changed fields and the version you opened. If another administrator has changed the role, saving returns HTTP 409 and keeps your draft open. Review the current role before applying your changes again. API clients can send the catalog’s `version` as `expected_version` on PATCH. Open consoles refresh permissions and holder counts after role and membership changes.

Search the matrix and editor by name or permission ID. Select **Granted only**
in the editor to see which permissions the role grants and at what scope.

- **Only Owner and Admin define and give them.** Creating, changing, deleting and
  assigning a custom role takes `roles:manage`, and a custom role can never hold
  `roles:manage`, `members:manage` or `org:delete`, so administering roles and
  people stays with Owner and Admin.
- **Never more than the person defining it.** The role, before and after a change,
  must be one the editor [strictly outranks](#who-may-hand-out-which-role). An
  Admin defines roles below Admin; nobody defines their own level.
- **In person.** Roles are defined and custom roles are given by a signed-in person
  in their own name - not through an API key, an MCP client or under
  impersonation.
- **A change reaches everyone holding it.** Editing a role changes access for every
  holder from their next request, and for their API keys too, within the
  permissions each key lists. The console shows how many people hold the role and
  what they gain or lose before you save. Each change is audited with the role's
  permissions before and after.
- **Deleted only when unused.** A role somebody holds, a pending invitation offers,
  a directory or Discord mapping hands out, or new accounts are given cannot be
  deleted; the database refuses it as well.

Authority to manage roles is read off the requester's own membership. An
application administrator's deployment-wide bypass does not reach role management
in an organization where their role does not.

Clients cannot invent permissions; a custom role only recombines the catalog.

## Layer 3: visibility and grants

Every shareable resource carries an `owner_user_id` and a `visibility`
(`private` | `team` | `org`). On top of that, `resource_grants` holds one row per
share: one resource, one person or one [group](directory.md#groups), one level.

**A new agent is `org` unless its author says otherwise**, and the dialog that
creates one asks. An agent is a thing a company builds, so the company can find
it; private is the exception, for the one somebody is still working out. It used
to be the rule, which meant every agent was made invisible and then shared by
hand - and the second person to go looking for one was told it did not exist. A
draft cannot run and no exposure reaches it either way, so what this decides is
who can see it, not what it does.

The following ordered levels apply to resources other than agents; see [Agent profiles and configuration](#agent-profiles-and-configuration) for agent sharing.

| Level | Allows |
| --- | --- |
| `read` | see the configuration |
| `use` | also run or attach it |
| `edit` | also change it |
| `edit_data` | also change what data the page shows - [pages only](#a-page-that-reads-data) |

In the console this is one dialog, the way a document is shared: the **Share**
button on an agent, a skill, a knowledge base or a context file - at any time
after it was made, not only when it is created - adds a person or a group at a level, lists who has access with
the owner first, and sets **General access** - *Only people with access* is
`private`, *Everyone in the organization* is `org`.

A grant to a group reaches whoever is in the group at the moment access is
checked, so joining the group is gaining the access and leaving it is losing it.
For resources other than agents, a person holding several grants on one row - their own and their groups' - gets
the highest of them. The database holds a grant to exactly one subject, a person
or a group, and a group from another organization reaches nobody here even if a
row named one.

The table is deliberately generic - `resource_type` + `resource_id`, with no
foreign key to the target - because agents, collections, skills, context files,
[tables](virtual-tables.md), workflows and stored keys all share the same
rules. The trade-off is that the database cannot cascade-delete a grant when
its target goes away, so services delete grants alongside the resource.

### Changing the owner { #changing-the-owner }

An agent, a workflow, an organization knowledge base, a skill or a dataset can be
handed to another member with **Transfer** on the owner's row of the Share
dialog. A routine and an eval suite are handed over from their own row. The
change is immediate; nobody has to accept it.

| | |
| --- | --- |
| Who may | its owner, or a holder of the kind's edit permission at scope `ALL` (an Owner or Admin). Never through a grant, and never while impersonating |
| Who may receive it | an active member of the same organization whose role can edit that kind. A routine also needs a recipient who can run its agent; an eval suite, one who can edit and run the agent, run its dataset and see runs |
| What the previous owner keeps | an `edit` grant, unless whoever made the change turned that off. Routines and eval suites have no grants: the previous owner keeps only the access they already have to the agent |
| What never moves | credentials. Connections the item uses stay with whoever stored them |

A routine that acted as its creator (**Run as me**) stops doing so, leaves the
creator's computer and chat, and pauses until the new owner reviews what it may
reach. So does any other routine: its review was the previous creator's consent, and the new owner gives their own. An eval suite keeps
its schedule and runs as the new owner.

Both owners are notified, except whoever made the change. The audit log records
`resource.owner_changed`. The API is `PUT /{kind}/{id}/owner` for the five shared
kinds, and `PUT /agents/{agent_id}/triggers/{id}/owner` and
`PUT /agents/{agent_id}/eval-suites/{id}/owner` in the console. Personal knowledge
bases, keys, MCP servers and API keys never change hands, and a page keeps its own
[change of owner](#a-page-that-reads-data).

## How the layers combine

One formula, in `app/services/access.py`:

```
effective access to one row = max(role scope, grant on that row)
```

"Grant on that row" is the best of the person's own grant and the grants to the
groups they are in.

!!! danger "A grant widens what a role allows; it never narrows it"

    Sharing one agent with a Viewer works without promoting them, and a
    Builder's org-wide view is not taken away by the absence of a grant.

`resolve_access` in order:

```mermaid
flowchart TD
    S{"a subject in the context?"} -->|no| R1([refused])
    S -->|yes| T{"same organization<br/>as the row?"}
    T -->|no| R2([refused])
    T -->|yes| Sc{"does the role's scope<br/>reach this row?"}
    Sc -->|yes| Y([allowed — no query])
    Sc -->|no| G{"a grant on the row,<br/>at or above the level<br/>the permission needs?"}
    G -->|yes| Y2([allowed])
    G -->|no| R3([refused])
```

Tenancy is checked before anything else, and a context with no subject is refused
whatever its role says.

### Work that runs after the request

A knowledge-gap check is admitted as a signed-in session, then executed as a job
for the same member. `AuthorizationService` decides both questions from facts
built by `PrincipalService` (`request_facts` / `direct_job_facts`). The account's
app-admin flag is recorded either way; only a live request credential can turn it
into a bypass. The request therefore preflights the job's authority before it
queues anything, and each worker batch asks again with current membership.

### A surface with nobody in front of it

`PrincipalService.for_public_surface` (`app/services/authz/`) answers a different question: **which role
does a turn take when the person cannot be named?** A widget on somebody's site, a
hosted page behind a link, an agent bound to a Slack channel — the visitor is
anonymous, or a chat account with no platform user behind it, and a run still needs
a subject, because the role is what resolves what the agent may reach.

The answer is **whoever published the surface**, and the fallback is the part worth
knowing: `viewer` when that person is no longer a member, `viewer` when their
account has been deactivated, and `viewer` when no publisher was recorded at all. A
departure must not silently *widen* what a public surface reaches, and a widget on a
customer's site outlives the person who pasted it.

Deactivation counts because the membership row survives it. Being deactivated is
refused on every path a person signs in through, so a role read off the membership
alone left a deactivated Owner's widget, hosted page and channel binding answering
at full authority — an account that cannot sign in, still spending the
organization's budget. It is one joined read (`member_repo.get_active`) rather than
two, because it is answered on every turn a public surface takes.

A WhatsApp bot with its [public line](channels.md#whatsapp-public-line) on is the
exception to "a run needs a member's role". A stranger there runs **as the agent**:
the run has no role at all, and what it may reach is the grants carried on the
agent's published spec, nothing a member has. The publisher fallback is still
recorded on the run, and the run is marked as acting as the agent, so it is
distinguishable afterwards.

Who **asked** is carried separately — `channel_identity_id`, the chat account that
spoke. Merging the two would make a channel run claim the sender's authority, which
is exactly what an unlinked sender does not have.

One function rather than one per surface, since #640: it was written twice, against
`agent_embeds.owner_user_id` and `agent_exposures.created_by_user_id`, and two
copies of an authorization decision is one that gets fixed once.

### Listings

`visible_resource_ids` answers the same question for a list, and has one trap
worth knowing: it returns `None` when the role already reaches everything ("no
filtering needed") and an **empty list** for a context with no subject. Those are
opposites, so confusing them would widen a listing to the whole organization at
exactly the moment it should be narrowed to nothing.

`accessible_ids` is the batch counterpart of `resolve_access`: given a page of
rows already loaded, it returns the subset the caller may exercise a permission
on, applying the same `max(role scope, grant)` rule per row but reading every
grant in one lookup rather than one per row (and none at all when the role
reaches everything).

`accessible_ids` is what fills a listing's per-row capability flags -
`AgentRead.can_run`, the floor for offering "new trigger" on a card,
`AgentRead.can_edit`, which the console reads for the agent page's edit
controls, testing a draft and stopping an eval run, and `AgentRead.can_publish`,
for publishing - so a Viewer granted run on one agent sees the control there and
nowhere else.

A context with no subject, and an empty input, both resolve to the empty set
before any query.

Context, skill and vault listings carry `can_edit` for each resource. The console
uses that effective access for editing, deletion and sharing, and for rotating a
key. A Viewer with an edit grant gets those controls; a Builder with only read
access to another person's private resource does not. Collection creation still
uses the role's permission. The server checks access again on every write.

The vault lists visible keys even when the caller lacks `members:view`.
In that case the owner and creator IDs, email addresses and creator avatar
are all `null`. The same rule applies to API keys with limited scopes.

Version history, promotion overrides, evaluation suites, workspaces and
sharing lists also require `members:view` to show member email addresses.
Without it, the history keeps the reasons for promotions and the sharing
confirmation lists recipients by account ID. Share requests omit requester
names and recipient addresses.

The agents, skills and kb listings also take `?shared_with_me=true`: only rows
deliberately shared with the caller - org-visible or explicitly granted, and
never their own. The narrowing applies whatever the role's scope, which needs
one care: a role that reaches everything never looks its grants up for a plain
listing, so the filter fetches them anyway - without that, a Builder's "shared
with me" would degenerate into "the whole organization minus mine". For kb it
also excludes personal rows (the caller's by construction) and app-scope rows
(the deployment's - never shared *with* anybody).

### Workflow runs

A run has no visibility of its own: it inherits its workflow's. Starting one
takes `workflows:run` on the workflow, and a `test` run of the unpublished draft
takes `workflows:edit` as well. Reading a run and its events takes
`workflows:view`, and the unfiltered list shows runs of the workflows the caller
can see - their own, organization-visible ones and those shared with them. A run
the caller cannot see answers exactly like a run that does not exist.

**Cancelling is narrower than starting.** The person who started a run may
cancel it while they may still run the workflow, and anyone who may edit the
workflow may cancel any of its runs. A Member who can run an organization-visible
workflow can stop their own runs, not a colleague's; seeing the run without
either right is refused with `403`. Retrying a cancelled run takes the same right,
so a run somebody stopped is not started again by a member who could not stop it.

**A run acts as the person who started it, checked again at every node.** A
node can be dispatched days after the run began, so each dispatch requires the
account to still be active, still a member of the organization - an app admin
included, as on every request - and still allowed `workflows:run` on the
workflow, and `workflows:edit` as well for a `test` run. When any of that has
changed, the run
fails with `PRINCIPAL_REVOKED` before the node's handler runs. A run needs a
person to act as, so a context with no subject cannot start one.

## A page that reads data { #a-page-that-reads-data }

A published [page bound to table data](artifacts.md#live-data) is the one place a
person reads a table **on somebody else's authority**. Every viewer is served the
page's records through its page queries, read with the access of the page's
**owner**, whatever their own role or grants on the table. So the layers above
decide who may open the page, and a further set of rules decides who may widen that.

**The owner's access backs every load.** The page's owner must be an active member and
hold `read` on every table the queries reach, on every serve; otherwise the data is
`unavailable` (`creator_gone`, `creator_lost_access`). The person publishing is held to
reading every table too, at publish, so nobody binds what they cannot read.

**Consent shares it.** The owner's agreement to share a version's data is per
version, given as themselves (not under impersonation, not through an API key, never by an
agent tool), and stored with the owner's membership. An Owner or Admin - `artifacts:edit`
at scope `ALL` - may confirm for the owner, audited as such. A grant to edit
the page is not enough. Any editor may withdraw it, since withdrawing only narrows; it also lowers
every `edit_data` grant on the page to `edit`.

**`edit_data`** is a separate grant for Apps. The sharing menu offers View, Comment
and Edit. Existing data grants continue to authorize changes to queries on
republication. The API requires confirmation by the owner, an Owner or an Admin.
Anyone with edit access can lower the grant. Check `grant_level` for this permission.
A role alone never provides it.

**Ownership is changed, never claimed.** The owner, or an Owner or Admin for any
page, hands it to an active member as themselves; a grant to edit does not allow it.
The switch voids every consent, drops `edit_data` grants to `edit` and turns auto-consent
off. Taking over an owner-less page by making it private is the same act and the same rule.

**Widening is guarded.** In front of the generic sharing routes sits a guard for pages that read
data: a wider visibility, a new grant or a higher level is the owner's call, or an Owner's
or Admin's for them, once the data is confirmed. Anyone else with `edit` gets a
[request](artifacts.md#share-requests) in place of a refusal. Narrowing is open to every
editor, and a page that reads no data keeps the generic rules. Admins act directly
rather than file a request. The three permissions a page uses are `artifacts:view`,
`artifacts:edit` and, for tables, `tables:view`; Owner, Admin, Builder and Operator hold
the first and the last at scope `ALL`, which is why they are part of every page's
audience.

## Where the gates go

!!! danger "`require(...)` belongs on collection routes, not per-resource ones"

    Listing, creating and reading a catalog carry a role gate. Anything acting on
    *one* agent, skill or collection must not.

    A role gate cannot see the grants on a row, so it would refuse a Viewer
    holding an explicit `edit` grant before `resolve_access` ever widened their
    access - which contradicts "a grant widens what a role allows". Per-resource
    routes hand the decision to a service that calls `resolve_access`.

    `tests/api/test_platform_routes.py` enforces both halves.

There is a third placement, for a route whose **parameter** decides the question.

`GET /stats/usage` and `GET /ratings/summary` serve two askers behind one path.
`scope=org` reads everybody's rows and demands `runs:view`; `scope=own` reads only
the caller's own and demands nothing beyond a signed-in membership.

A route-level `require(runs:view)` would refuse a member's `scope=own` before the
parameter was ever read. So the route carries no gate and `StatsService` makes the
decision — the same principle as per-resource routes, that the layer which can see
the deciding fact decides, where the fact is the scope parameter rather than a grant
on a row.

The route sweep recognizes such a service the same way it recognizes the grant-aware
ones, and
`tests/api/test_platform_routes.py::TestStatsScopeIsDecidedInTheService` proves the
refusals.

!!! warning "`?group_by=user` answers with names, emails and what each person's runs cost"

    It is the same scope rule and no additional permission: `runs:view` is what
    reveals it, which means **builder and operator see it** as well as owner and
    admin.

    That is a deliberate call rather than an oversight. The dashboard card carrying
    these rows says so in its own copy, because a permission wider than its
    subjects expect is only defensible if they can find that out. A narrower answer
    would be a permission of its own, not a quieter route.

### A system agent is an organization setting { #system-agents }

A [system agent](concepts.md#system-agents) - a judge, a case generator, a gap
drafter or classifier, the authoring assistant - grades, drafts or proposes for
everyone who uses what it serves. So changing one takes `org:settings` on top of
`agents:edit` or `agents:publish` on the row: its draft, a YAML import, a
publish, a restore, archiving or deleting it, its environments. A Builder would
otherwise reach the seeded ones through their organization-wide visibility.
Reading, running and creating one keep their usual permissions; a judge a
Builder makes for a dataset publishes at once, and later changes need an
administrator.

The check is in `AgentRegistryService.get`, so every write path holds it, and
`can_edit`/`can_publish` read false for a caller without it.

## Delegation is not a privilege boundary

An agent can [delegate to another agent](concepts.md#delegate-vs-inline-specialist),
and the authorization model for that is the one collections and MCP connections
already follow: **the reference is checked once, when the parent is published, and
the delegate then runs for everyone who can run the parent.**

Concretely, publishing an agent that names a delegate requires the publisher to
hold `AGENTS_RUN` on that delegate's row - through `resolve_access`, so an explicit
grant counts and a Viewer who was shared one agent can pin it. At run time nothing
is re-checked: the delegation acts as the same user, in the same organization, on
the delegate's own published capabilities.

That is deliberate, and the alternative is worse. Re-checking per caller would make
one published agent work for one colleague and not another, on the same version,
with the difference visible nowhere - and it would mean a support agent's answer
depended on which of its delegates the *asker* happened to have been granted.
Lending a delegate is lending what you hold, exactly as binding a collection is.

!!! note "A refusal reads 'Agent not found'"

    A missing row, another organization's row, and a row this publisher may not run
    are reported identically and on purpose. A refusal that distinguished them
    would map the organization's private agents one guess at a time.

    The pinned *version* is checked to belong to the agent named, not merely to
    exist: a version id from another agent is a cross-tenant read wearing a
    valid-looking UUID.

An inline specialist gets the same checks the parent's own bindings get - capability
scopes, secret ownership, collection access, [skill access](skills.md#access), and
its model profile if it names one - each reported with the specialist's name so a
Builder form can point at the right input. A specialist is the tempting place to
smuggle in a collection nobody shared, precisely because nobody thinks of it as an
agent.

The deployment-wide switch is separate, and it is a capability scope rather than a
permission: `agents:delegate`. It answers "may agents call agents in this
deployment at all", which no per-row check can. See
[Scopes](reference/capabilities.md#scopes).

## Contexts with no subject

`AuthContext.user_id` is optional, and that is a statement rather than a
convenience. Every run on this platform has a subject: budgets, grants, the audit
trail and the approval gate all key on one.

- `AuthContext.anonymous()` is the only constructor for such a context, so "where
  can a subject-less context come from" is a `grep` rather than an audit.
- Its role is the string `"anonymous"`, deliberately not a member of
  `OrgRoleName` and not a key of `ROLE_PERMS`, so it can never pick up
  permissions from a later edit to either.
- `.permissions` returns `{}` when there is no subject - checked on the subject
  rather than on the role string, because a subject-less context built with
  `"owner"` would otherwise reach every row in the organization.
- `.subject_id` raises `AuthorizationError` rather than returning `None`: an
  authenticated path that got this far has a person, and letting the absence
  travel writes an entry naming nobody - indistinguishable from the two writers
  that legitimately do, and by then the request has half happened. A caller with
  no session at all reads `.user_id` and says so.

The surfaces open to people this deployment cannot name do not use that
constructor. A hosted page, a widget and a channel each run the turn under
whoever *published* it - the embed's owner, or the binding that put the agent on
the bot - falling back to `viewer` when that person has left the organization or
their account has been deactivated, so neither can silently widen what a public
surface reaches. The subject is therefore a real one, and it is not the person who
typed the message.

A channel sender who *has* linked a member account runs as that member — and the
same joined read decides whether they still are one. Deactivation leaves both the
membership row and the chat account's link in place, so a role read off the
membership alone kept an offboarded Owner running turns from Slack at Owner. A
deactivated or departed sender is treated as unlinked instead: refused in a direct
message, run under the binding in a room.

`AuthContext.channel_identity_id` is who typed it, when that is a chat account
rather than a member. It carries no authority - no permission reads it - and
exists so a channel turn is attributable: it is stamped on `agent_runs`, and
linking that chat account later attributes those runs to a person without
rewriting what they ran as. See
[Channels](channels.md#what-every-channel-shares).

What such a run is allowed to do comes from the **exposure** that admitted it,
created by somebody who did have a role.

A run that acts as its agent is the one case where no member's role is read:

- It holds only the agent’s published grants and explicitly bound organization connections. It cannot borrow personal accounts or use the platform MCP server, including its table operations. A person deciding an approval must still be an active member.
- Binding an agent to a public-line bot needs `channels:manage`, or a request that
  a holder approves. A Builder who publishes a wider version of an agent already
  bound to a public line needs no `channels:manage`; the publish is still refused
  when it would leave the line without a spending ceiling.

## What the frontend reads

| Endpoint | Answers |
| --- | --- |
| `GET /me/permissions` | the caller's role, `is_app_admin`, every permission with its scope, and, for an agent's run credential, `run_agent_id` |
| `GET /roles/catalog` | the whole catalog and what each role bundles |

Both are **a convenience for the UI and nothing more**. The server re-checks every
permission on the endpoint that performs the action, so a client that ignores
these APIs gains nothing.

## Recap

- **Three layers, independent.** A deployment superadmin flag, an organization
  role, and a grant on one row. None implies another.
- A built-in role is a **string on a membership row**, and what it means is
  `ROLE_PERMS` in code. A **custom role** is a row the organization defines, read
  with the membership on every request.
- Effective access to one row is `max(role scope, grant)`. **A grant widens; it
  never narrows.**
- `require(...)` goes on **collection** routes. Anything acting on one row hands
  the decision to a service that calls `resolve_access`.
- A page that reads table data is read with its **owner's** access and shared only by
  the owner's consent; widening it is the owner's, and anyone else files a request.
- A surface with nobody in front of it runs as **whoever published it**, falling
  back to `viewer` when that person left or was deactivated.

## Reference

[Permission catalog (`Perm`, `Scope`, `AuthContext`)](reference/permissions.md)

Installation administration through MCP requires the live application-admin flag and a separately approved OAuth `deployment:admin` scope. It is not a `Perm`, role permission or preset. Organization administration alone cannot grant it. Only an explicitly authorized external client receives it; internal agents, routines and ordinary API keys never inherit it. Reauthorize existing connections to opt in. See [MCP administration](mcp.md#administration-through-mcp).

## Agent profiles and configuration

`agents:view` discovers an agent and its public chat metadata. It does not read instructions, draft specs, tool bindings, exports or version history. `GET /agents/{id}/card` returns the name, description, avatar, published starters and caller-specific access flags. The console mounts the Builder only when configuration access is allowed; other readers see the public profile and, when permitted, an Open in chat action.

The channel and widget lists (`GET /agents/{id}/exposures` and `GET /agents/{id}/embeds`) show discovery readers only the channel platform or widget kind and whether each publication is active. Bot identities, prompts, tools, observation settings, widget keys and context require configuration access. Only configuration readers can list publications for archived agents.

`agents:configuration` reads stored configuration. Owners, administrators and builders hold it at `ALL`; other built-in roles hold it at `OWN`. The agent-only `use_only` grant gives discovery and chat without configuration. Existing `read` grants read configuration, `use` also allows chat, and `edit` also allows changes. Direct and group grants combine: `read` plus `use_only` retains both actions. The sharing dialog defaults new agent shares to Can use (`use_only`); Can view configuration uses `use`. Existing read-only shares remain explicitly labelled.

Configuration routes recheck authority in the service, including exports, versions, knowledge reach, binding inspection and sharing details. Archived agents are absent from public profiles, discovery results and facets unless the caller may read their configuration. A chat mention picker exposes only independently accessible public agent identities and conversations to a chat-only reader. The listing retains public interaction feature ids needed for browser/desktop previews, local-work consent and chat controls, without exposing binding parameters.

Existing grants keep their meaning. Change an existing agent `use` share to `use_only` when the recipient should only chat. Existing API keys do not acquire `agents:configuration` automatically; configuration clients need that scope within the issuer's current authority, while discovery clients use the card endpoint. Migration `0393_agent_use_only_grants.py` adds the new level without rewriting rows. Its downgrade refuses while `use_only` grants exist: an operator must explicitly replace or revoke them, because older levels cannot preserve chat-only authority.

Run manifests retain request timings, usage and called tool names. Readers without configuration access do not receive prompts, tool schemas or raw model context.
