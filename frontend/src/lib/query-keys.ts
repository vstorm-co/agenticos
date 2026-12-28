/**
 * Centralized, typed React Query key factory.
 *
 * One source of truth for cache keys so queries dedupe and mutations can
 * invalidate precisely (e.g. `queryClient.invalidateQueries({ queryKey: qk.runs.all() })`).
 * Keep keys hierarchical: broader prefixes invalidate everything beneath them.
 */
import { canonicalFacet } from "@/lib/agent-facets";
import type { LogQuery, RunHistoryQuery } from "@/lib/workflows/types";
import type { WorkingQuery } from "@/lib/table-views-api";
import type { SharingResourceType } from "@/types/sharing";
import type { FillMode } from "@/types/tables";

export const qk = {
  presence: {
    /** One person's presence in one organization, whoever reads it: what their arrival marks stale. */
    of: (organizationId: string | null, userId: string | null) =>
      ["presence", organizationId, userId] as const,
    person: (organizationId: string | null, userId: string, subjectId: string | null) =>
      ["presence", organizationId, userId, subjectId] as const,
  },
  people: {
    /** A member's card, as one reader in one organization sees it. */
    card: (organizationId: string | null, userId: string, subjectId: string | null) =>
      ["people", organizationId, userId, subjectId] as const,
  },
  currencies: {
    all: () => ["currencies"] as const,
    current: (org: string | null) => ["currencies", org, "current"] as const,
    organization: (org: string) => ["currencies", org, "settings"] as const,
  },
  conversationEnvironments: {
    context: (
      owner: string | null,
      actor: string | null,
      org: string | null,
      conversation: string | null,
      agent: string | null,
      target: "agent" | "project" = "agent",
    ) => ["conversation-environments", owner, actor, org, conversation, agent, target] as const,
  },
  portability: {
    exportPreview: (
      org: string | null,
      user: string | null,
      kind: "agent" | "workflow" | "project",
      id: string,
    ) => ["portability", org, user, kind, id, "export-preview"] as const,
    destinations: (
      org: string | null,
      user: string | null,
      query: { kind: string; parent_id?: string; search: string; skip: number; limit: number },
    ) => ["portability", org, user, "destinations", query] as const,
    transfer: (org: string | null, user: string | null, id: string | null) =>
      ["portability", org, user, id] as const,
  },
  eventSources: {
    all: () => ["event-sources"] as const,
    list: () => ["event-sources", "list"] as const,
    detail: (id: string) => ["event-sources", id] as const,
    usage: (id?: string) =>
      id === undefined
        ? (["event-sources", "usage"] as const)
        : (["event-sources", "usage", id] as const),
    capture: (id: string, token: string) => ["event-sources", id, "capture", token] as const,
    deliveries: (id: string) => ["event-sources", id, "deliveries"] as const,
    delivery: (sourceId: string, deliveryId: string) =>
      ["event-sources", sourceId, "deliveries", deliveryId] as const,
  },
  sidebarPromotions: {
    all: () => ["sidebar-promotions"] as const,
    actor: (owner: string | null, actor: string | null) =>
      ["sidebar-promotions", owner, actor] as const,
    scope: (
      owner: string | null,
      actor: string | null,
      org: string | null,
      client: string | null,
    ) => ["sidebar-promotions", owner, actor, org, client] as const,
  },
  consoleExperience: {
    all: () => ["console-experience"] as const,
    member: (org: string | null, user: string | null) => ["console-experience", org, user] as const,
  },
  accountPreferences: (userId: string | null) => ["account-preferences", userId] as const,
  personalModelKeys: {
    all: (scope: string) => ["personal-model-keys", scope] as const,
    agent: (scope: string, agentId: string | null) =>
      ["personal-model-keys", scope, agentId] as const,
  },
  improvements: {
    all: () => ["improvements"] as const,
    awaiting: () => ["improvements", "awaiting"] as const,
    evidence: (agentId: string, sessionId: string | null, datasetId: string | null) =>
      ["improvements", agentId, "evidence", sessionId, datasetId] as const,
    agent: (agentId: string) => ["improvements", agentId] as const,
    detail: (agentId: string, runId: string) => ["improvements", agentId, runId] as const,
    changes: (agentId: string, runId: string) =>
      ["improvements", agentId, runId, "changes"] as const,
    skills: (agentId: string, runId: string) => ["improvements", agentId, runId, "skills"] as const,
    attemptChanges: (agentId: string, runId: string, attempt: number) =>
      ["improvements", agentId, runId, "changes", attempt] as const,
  },
  onboarding: {
    deployment: (user: string) => ["onboarding", "deployment", user] as const,
    preview: (org: string, user: string) => ["onboarding", "preview", org, user] as const,
    all: () => ["onboarding"] as const,
    state: (user: string, org: string) => ["onboarding", user, org] as const,
  },
  codingAccounts: {
    all: () => ["coding-accounts"] as const,
    mine: (scope: string) => ["coding-accounts", scope] as const,
  },
  subscriptionAccounts: {
    usage: (scope: string, name: string) =>
      ["subscription-accounts", scope, "usage", name] as const,
    mine: (scope: string) => ["subscription-accounts", scope] as const,
    models: (scope: string, name: string) =>
      ["subscription-accounts", scope, "models", name] as const,
    signIn: (scope: string, state: string) =>
      ["subscription-accounts", scope, "sign-in", state] as const,
  },
  durableTasks: {
    root: () => ["durable-tasks"] as const,
    all: (scope: string) => ["durable-tasks", scope] as const,
    boards: (scope: string) => ["durable-tasks", scope, "boards"] as const,
    records: (scope: string, table: string | undefined, skip: number) =>
      ["durable-tasks", scope, "records", table, skip] as const,
  },
  phone: {
    all: (org: string) => ["phone", org] as const,
    settings: (org: string) => ["phone", org, "settings"] as const,
    calls: (org: string) => ["phone", org, "calls"] as const,
    call: (org: string, id: string) => ["phone", org, "call", id] as const,
    transfers: (org: string, id: string) => ["phone", org, "call", id, "transfers"] as const,
  },
  conversationTasks: {
    all: (tenant: string) => ["conversation-tasks", tenant] as const,
    list: (tenant: string, conversationId: string | null | undefined) =>
      ["conversation-tasks", tenant, conversationId] as const,
  },
  auth: {
    me: () => ["auth", "me"] as const,
  },
  health: () => ["health"] as const,
  releases: {
    latest: () => ["releases", "latest"] as const,
    current: (version: string) => ["releases", "notes", version] as const,
  },
  // The same document for everybody and every organization: it changes on a
  // redeploy, not while somebody reads it.
  publicApi: {
    openapi: () => ["public-api", "openapi"] as const,
  },
  browserSignIns: {
    /** The caller's kept browser sign-ins in one organization (#2129). */
    mine: (orgId: string) => ["browser-sign-ins", orgId] as const,
    /** Whether the deployment names a browser to sign in with from Settings. */
    browser: () => ["browser-sign-ins", "browser"] as const,
  },
  systemAgents: {
    /** The platform roles and their history in one organization. */
    list: (orgId: string) => ["system-agents", orgId] as const,
  },
  memory: {
    /** Every page of one organization's notes, for invalidating after a write. */
    all: (orgId: string) => ["memory", orgId] as const,
    /** One page of what the agents in one organization have written about the caller. */
    mine: (orgId: string, skip: number, q = "") => ["memory", orgId, "mine", skip, q] as const,
    inboxRule: (orgId: string) => ["memory", orgId, "inbox-rule"] as const,
    inboxDecisions: (orgId: string, version: number) =>
      ["memory", orgId, "inbox-decisions", version] as const,
    inboxModelDecisions: (org: string, version: number) =>
      ["memory", org, "inbox-model-decisions", version] as const,
    objectBackfill: (orgId: string) => ["memory", orgId, "object-backfill"] as const,
    objectAliases: (orgId: string, library: string, id: string, cursor: string | null) =>
      ["memory", orgId, "aliases", library, id, cursor] as const,
    objectMergeCandidates: (
      orgId: string,
      library: string,
      id: string,
      q: string,
      cursor: string | null,
    ) => ["memory", orgId, "merge-candidates", library, id, q, cursor] as const,
    noteRevisions: (orgId: string, noteId: string, skip: number) =>
      ["memory", orgId, "note-revisions", noteId, skip] as const,
    /** What one of the caller's own notes matches, as saved. */
    noteScan: (orgId: string, noteId: string) => ["memory", orgId, "note-scan", noteId] as const,
    /** One claim with its ancestry, read from a library. */
    claimDetail: (orgId: string, library: string, claimId: string) =>
      ["memory", orgId, "detail", library, claimId] as const,
    /** The claims recorded about the caller; history adds what they replaced. */
    claims: (
      orgId: string,
      history: boolean,
      skip: number,
      filters: import("./memory-api").MemoryClaimFilters = {},
    ) => ["memory", orgId, "claims", history, skip, filters] as const,
  },
  organizations: {
    all: () => ["organizations"] as const,
    list: () => ["organizations", "list"] as const,
    detail: (orgId: string) => ["organizations", orgId, "detail"] as const,
    members: (orgId: string) => ["organizations", orgId, "members"] as const,
    permissions: (orgId: string) => ["organizations", orgId, "permissions"] as const,
    roleCatalog: (orgId?: string) =>
      orgId === undefined
        ? (["organizations", "role-catalog"] as const)
        : (["organizations", "role-catalog", orgId] as const),
    audit: (orgId: string) => ["organizations", orgId, "audit"] as const,
    retention: (orgId: string) => ["organizations", orgId, "retention"] as const,
    housekeeping: (orgId: string) => ["organizations", orgId, "housekeeping"] as const,
    // One group's members sit beneath the list, so invalidating the list after a
    // change also refetches every member list - a member count moves with them.
    groups: (orgId: string) => ["organizations", orgId, "groups"] as const,
    groupMembers: (orgId: string, groupId: string) =>
      ["organizations", orgId, "groups", groupId, "members"] as const,
    groupResources: (orgId: string, groupId: string) =>
      ["organizations", orgId, "groups", groupId, "resources"] as const,
    groupShareable: (orgId: string, groupId: string) =>
      ["organizations", orgId, "groups", groupId, "shareable"] as const,
    groupSpend: (orgId: string) => ["organizations", orgId, "groups", "spend"] as const,
    groupsQuality: (orgId: string, window: { from?: string; to?: string }) =>
      ["organizations", orgId, "groups", "quality", window] as const,
    groupQuality: (orgId: string, groupId: string) =>
      ["organizations", orgId, "groups", groupId, "quality"] as const,
    directoryMappings: (orgId: string) => ["organizations", orgId, "directory-mappings"] as const,
  },
  housekeeping: {
    /** Every organization's housekeeping reads, for a change made where the tenant is not to hand. */
    everywhere: () => ["housekeeping"] as const,
    all: (orgId: string | null) => ["housekeeping", orgId] as const,
    findings: (orgId: string | null, resourceType: string) =>
      ["housekeeping", orgId, "findings", resourceType] as const,
    summary: (orgId: string | null) => ["housekeeping", orgId, "summary"] as const,
    weekly: (orgId: string | null) => ["housekeeping", orgId, "weekly"] as const,
    history: (
      orgId: string | null,
      page: number,
      own: boolean,
      actor: string | null,
      type: string | null,
      resource: string | null = null,
    ) => ["housekeeping", orgId, "history", own, actor, type, resource, page] as const,
    keeps: (orgId: string | null, resourceType: string) =>
      ["housekeeping", orgId, "keeps", resourceType] as const,
    mutes: (orgId: string | null, resourceType: string) =>
      ["housekeeping", orgId, "mutes", resourceType] as const,
    planned: (orgId: string | null, resourceType: string) =>
      ["housekeeping", orgId, "planned", resourceType] as const,
    usage: (orgId: string | null, resourceType: string, resourceId: string) =>
      ["housekeeping", orgId, "usage", resourceType, resourceId] as const,
    item: (orgId: string | null, resourceType: string, resourceId: string) =>
      ["housekeeping", orgId, "item", resourceType, resourceId] as const,
    estate: (orgId: string | null, membershipId: string) =>
      ["housekeeping", orgId, "estate", membershipId] as const,
  },
  agents: {
    all: () => ["agents"] as const,
    card: (id: string, organizationId: string | null, subjectId: string | null) =>
      ["agents", "card", organizationId, subjectId, id] as const,
    /** Every agent the caller sees, all pages read - the eval start dialog's picker. */
    every: () => ["agents", "every"] as const,
    archiveImpact: (agentId: string) => ["agents", "archive-impact", agentId] as const,
    archiveStops: (agentId: string) => ["agents", "archive-stops", agentId] as const,
    archivedConnections: (agentId: string) => ["agents", "archived-connections", agentId] as const,
    /**
     * What the caller's agents are doing for them - the chat sidebar's Agents.
     * Per person and organization: it is their runs, and nobody else's.
     */
    presence: (organizationId: string | null, subjectId: string | null) =>
      ["agents", "presence", organizationId, subjectId] as const,
    // What `@` offers in the composer for one agent - under `agents`, so a
    // republish that changes its servers or knowledge refreshes the menu.
    mentionables: (agentId: string, draft: boolean) =>
      ["agents", "mentionables", agentId, draft] as const,
    /**
     * `includeArchived` is part of the key: the two lists are different rows.
     * So is the discovery facet - the server applies it, so two category/tag
     * selections are two lists and neither may answer for the other from a stale
     * cache. Keyed on a *sorted* copy so the order the chips were typed in does
     * not split the cache.
     */
    list: (includeArchived = false, categories: string[] = [], tags: string[] = []) =>
      [
        "agents",
        "list",
        includeArchived,
        canonicalFacet(categories),
        canonicalFacet(tags),
      ] as const,
    // One boolean assembled from as many pages as it takes - "may this caller
    // create a trigger anywhere". Its own key, not a list page's, and under
    // "agents" so the same invalidations that move the list refresh the answer.
    anyRunnable: () => ["agents", "any-runnable"] as const,
    ofKind: (kind: string) => ["agents", "kind", kind] as const,
    // The agent limit and the count against it - its own key, not a list
    // page's, so a filter change cannot unset it; under "agents" so whatever
    // moves the list refreshes it.
    ceiling: () => ["agents", "ceiling"] as const,
    archive: () => ["agents", "archive"] as const,
    remove: () => ["agents", "remove"] as const,
    create: () => ["agents", "create"] as const,
    detail: (id: string) => ["agents", id] as const,
    shippedUpdate: (id: string) => ["agents", id, "shipped-update"] as const,
    templates: () => ["agents", "templates"] as const,
    // The page is part of the key: a history past its page size is several
    // answers, and caching one as another shows the wrong decade of the timeline.
    versions: (id: string, skip = 0, limit = 50) =>
      ["agents", id, "versions", skip, limit] as const,
    // Every version, walked page by page - what the pickers read. Its own key
    // rather than one page's, because it is one answer assembled from several and
    // caching it as a page would hand a pager the whole history.
    allVersions: (id: string) => ["agents", id, "versions", "all"] as const,
    delegationTree: (id: string) => ["agents", id, "delegation-tree"] as const,
    callers: (id: string) => ["agents", id, "callers"] as const,
    version: (id: string, versionId: string) => ["agents", id, "versions", versionId] as const,
    capabilityCatalog: () => ["agents", "capability-catalog"] as const,
    // What the virtual terminal can mount here; fixed until the deployment changes.
    mirageBackends: () => ["agents", "mirage-backends"] as const,
    // The system variables instructions may use; fixed for the deployment.
    promptVariables: () => ["agents", "prompt-variables"] as const,
  },
  workflows: {
    all: () => ["workflows"] as const,
    // Called with nothing it is the prefix over every page, which is what a
    // mutation invalidates and what the registry query reads: the list is walked
    // to completion and held under one key, filtered and paged in the browser.
    // A `(skip, limit)` variant stays a sub-key of that prefix, so a caller that
    // ever reads one server page is invalidated by the same bare `list()`.
    list: (skip?: number, limit?: number) =>
      skip === undefined
        ? (["workflows", "list"] as const)
        : (["workflows", "list", skip, limit] as const),
    detail: (id: string) => ["workflows", id] as const,
    // Infinite metadata pages must not reuse the old flat-list cache shape.
    versions: (id: string) => ["workflows", id, "versions", "pages"] as const,
    stats: (id: string, days: number) => ["workflows", id, "stats", days] as const,
    summary: (from: string, to: string) => ["workflows", "summary", from, to] as const,
    approvalsSummary: (from: string, to: string) =>
      ["workflows", "approvals-summary", from, to] as const,
    evals: (id: string, nodeId: string) => ["workflows", id, "evals", nodeId] as const,
    version: (id: string, versionId: string) => ["workflows", id, "versions", versionId] as const,
    // Every registered node type, for the editor's palette. Changes on redeploy,
    // not while someone edits - so its own key, cached like the capability catalog.
    nodeCatalog: () => ["workflows", "node-catalog"] as const,
    // The virtual tables a node's `TableIORef` pins, read by the table + column
    // picker. Under "workflows" so an editor-wide invalidation refreshes them; the
    // list the picker filters in the browser, and one table for its live schema.
    tables: () => ["workflows", "tables"] as const,
    table: (id: string) => ["workflows", "tables", id] as const,
    // A workflow's runs, and one run's state, steps and graph. Under the workflow
    // so starting a run from its page refreshes the list beside it.
    runs: (id: string) => ["workflows", id, "runs"] as const,
    allRuns: () => ["workflows", "all-runs"] as const,
    // A filtered page of runs: one workflow's, under it, or every workflow's.
    runHistory: (query: RunHistoryQuery) =>
      [
        ...(query.workflowId === undefined
          ? qk.workflows.allRuns()
          : ["workflows", query.workflowId, "runs"]),
        "history",
        query,
      ] as const,
    // A workflow's log: a filtered page of its lines, and one run's own lines.
    logs: (query: LogQuery) => ["workflows", query.workflowId, "logs", query] as const,
    // The alert rules on a workflow's log, under the workflow.
    logAlerts: (id: string) => ["workflows", id, "log-alerts"] as const,
    // The dashboard card: the newest lines across every workflow the caller may view.
    recentLogs: (limit: number) => ["workflows", "recent-logs", limit] as const,
    runLogs: (runId: string) => ["workflows", "run", runId, "logs"] as const,
    run: (runId: string) => ["workflows", "run", runId] as const,
    runQuestions: (runId: string) => ["workflows", "run", runId, "questions"] as const,
    waitingQuestions: () => ["workflows", "waiting-questions"] as const,
    runNodes: (runId: string) => ["workflows", "run", runId, "nodes"] as const,
    runGraph: (runId: string) => ["workflows", "run", runId, "graph"] as const,
    runFiles: (runId: string) => ["workflows", "run", runId, "files"] as const,
    // The decisions workflow steps wait on. Under "workflows" so a decision's
    // invalidation of every run refreshes the queue with them.
    approvals: (skip = 0) => ["workflows", "approvals", skip] as const,
    // The requests the reader may decide, under the queue's key so a decision refreshes it.
    approvalsWaitingOnMe: () => ["workflows", "approvals", "waiting-on-me"] as const,
    // One run's waiting steps, for its run page; under the queue's key for the same reason.
    runApprovals: (runId: string) => ["workflows", "approvals", "run", runId] as const,
    // The record of what was decided over a window: its own question, so its own key.
    approvalHistory: (from: string, to: string) =>
      ["workflows", "approvals", "history", from, to] as const,
    // The webhooks and schedules that run a workflow unattended.
    exposure: (id: string) => ["workflows", id, "exposure"] as const,
    webhookTest: (id: string, token: string) => ["workflows", id, "webhook-test", token] as const,
  },
  channelBots: {
    diagnostics: (botId: string) => ["channel-bots", "diagnostics", botId] as const,
    list: () => ["channel-bots"] as const,
    // Under the list's prefix, so every bot mutation refreshes the one a dialog
    // has open too - its "inherit" hint reads the bot's agent.
    detail: (botId: string) => ["channel-bots", botId] as const,
    /** The Teams channels and group chats a trigger can post into (#1985). */
    // Per agent: a routine posts only through its own agent's bot (#3854).
    teamsConversations: (agentId: string | null = null) =>
      ["channel-bots", "teams-conversations", agentId] as const,
    // Outside the list's prefix on purpose: the servers are read from Discord on
    // every fetch, and renaming a bot is no reason to ask Discord again (#2569).
    discordRoleMappings: (botId?: string) =>
      botId === undefined
        ? (["discord-role-mappings"] as const)
        : (["discord-role-mappings", botId] as const),
    discordServers: (botId: string) => ["discord-servers", botId] as const,
    /** The templates Meta lists for one WhatsApp bot's account (#2076). */
    whatsappTemplates: (botId: string) => ["channel-bots", botId, "whatsapp-templates"] as const,
    /** What a public line reaches; under the bot, so a bot update refreshes the warning. */
    publicLine: (botId: string) => ["channel-bots", botId, "public-line"] as const,
    /** Requests waiting for somebody with `channels:manage`. */
    bindingRequests: () => ["channel-bots", "binding-requests"] as const,
    /** The people who wrote to one WhatsApp bot with no account. */
    whatsappCustomers: (botId: string) => ["channel-bots", botId, "whatsapp-customers"] as const,
  },
  dictation: {
    // Whether the composer can dictate to one agent, and on which provider. Its
    // own prefix because five unrelated writes change the answer - the
    // organization's voice settings, a publish, a promotion, a model profile and
    // the vault - and each invalidates every agent's at once.
    all: () => ["dictation"] as const,
    agent: (agentId: string) => ["dictation", agentId] as const,
  },
  voice: {
    // Whether one agent can take a call, and the organization's call minutes (#54).
    all: () => ["voice"] as const,
    readiness: (agentId: string) => ["voice", "readiness", agentId] as const,
    usage: (start: string, end: string) => ["voice", "usage", start, end] as const,
  },
  ml: {
    // How much the organization transcribed over a window, by agent and bot.
    transcriptionUsage: (days: number) => ["ml", "transcription-usage", days] as const,
  },
  catalog: {
    icons: () => ["catalog", "icons"] as const,
  },
  environments: {
    all: () => ["environments"] as const,
    list: (agentId: string) => ["environments", agentId] as const,
  },
  exposures: {
    all: () => ["exposures"] as const,
    list: (agentId: string) => ["exposures", agentId] as const,
    targets: (agentId: string) => ["exposures", agentId, "targets"] as const,
    /** One agent's requests to bind, re-environment or resume a public line. */
    requests: (agentId: string) => ["exposures", agentId, "requests"] as const,
  },
  triggers: {
    filteredEvent: (agentId: string, triggerId: string) =>
      ["triggers", agentId, "filtered-event", triggerId] as const,
    activation: (agentId: string, triggerId: string, activationId: string, jobId: string | null) =>
      ["triggers", agentId, "activation", triggerId, activationId, jobId] as const,
    attempts: (agentId: string, triggerId: string, page: number) =>
      ["triggers", agentId, "attempts", triggerId, page] as const,
    // Under `all()`, so a connection check or a trigger write reads it again.
    // Keyed by who reads it: a review answers its creator alone, so another
    // session or organization must never be shown this one from the cache.
    access: (ownerId: string | null, orgId: string | null, agentId: string, triggerId: string) =>
      ["triggers", agentId, "access", triggerId, ownerId, orgId] as const,
    // Every routine one screen shows, read together; the prefix is what a run,
    // an agent or a membership change refreshes without touching the listings.
    readinessAll: () => ["triggers", "readiness"] as const,
    readiness: (triggerIds: string[]) => ["triggers", "readiness", ...triggerIds] as const,
    all: () => ["triggers"] as const,
    // One agent's schedules and event triggers, for the Builder's panel.
    list: (agentId: string) => ["triggers", agentId] as const,
    // Every trigger across the organization, for the sidebar and the Activity
    // tab. A separate key from `list`: it is a different question and a different
    // endpoint, and a mutation on one agent's trigger invalidates both under the
    // shared `all()` prefix.
    orgList: (includeArchived = false) =>
      includeArchived
        ? (["triggers", "org", "with-archived"] as const)
        : (["triggers", "org"] as const),
  },
  triggerTemplates: {
    all: () => ["trigger-templates"] as const,
    // The seeded template catalog, both modes. Curated and compiled into the
    // deployment, so it changes on redeploy and never on a mutation - cached
    // like the portal one.
    catalog: () => ["trigger-templates", "catalog"] as const,
  },
  portals: {
    all: () => ["portals"] as const,
    // The trigger-portals catalog. Curated and compiled into the deployment, so
    // it changes on redeploy and never on a mutation - cached like the MCP one.
    catalog: () => ["portals", "catalog"] as const,
    // The repositories one connected account can point a preset at. Keyed per
    // (portal, connection) because that is what is fetched - two accounts see two
    // different lists, and a shared key would serve one for the other.
    // The agent is part of the key: the server answers per the caller's access
    // on that agent, so one agent's answer must not serve another's picker.
    targets: (portalKey: string, connectionId: string, agentId: string) =>
      ["portals", "targets", portalKey, connectionId, agentId] as const,
  },
  embeds: {
    all: () => ["embeds"] as const,
    list: (agentId: string) => ["embeds", agentId] as const,
  },
  providers: {
    all: () => ["providers"] as const,
    // What the platform can talk to, which changes on redeploy and not on a
    // mutation. Under `providers` all the same: the credential form cannot be
    // opened without it, so a refetch of one is a refetch of the other.
    catalog: () => ["providers", "catalog"] as const,
    modelProfiles: () => ["providers", "model-profiles"] as const,
    // What one provider offers, for the model field's suggestions. Keyed per
    // provider because that is what is fetched - a shared key would make
    // switching provider serve the previous one's list.
    models: (providerId: string, baseUrl?: string, secretId?: string) =>
      secretId
        ? (["providers", providerId, "models", baseUrl ?? "", secretId] as const)
        : baseUrl
          ? (["providers", providerId, "models", baseUrl] as const)
          : (["providers", providerId, "models"] as const),
    // Which providers can draw an image and what each may be asked to draw with.
    // One request rather than the catalog plus a listing per provider: which
    // models qualify is a rule the SDK enforces, so the server answers it.
    imageModels: () => ["providers", "image-models"] as const,
    speechToTextModels: () => ["providers", "speech-to-text-models"] as const,
    textToSpeechModels: () => ["providers", "text-to-speech-models"] as const,
    videoModels: () => ["providers", "video-models"] as const,
    realtimeModels: () => ["providers", "realtime-models"] as const,
  },
  secrets: {
    all: () => ["secrets"] as const,
    list: () => ["secrets", "list"] as const,
    // The shapes a secret can take, with the schema each form is generated
    // from. Deployment-wide and immutable at runtime, so no mutation touches it.
    kinds: () => ["secrets", "kinds"] as const,
    dropboxRedirectUri: () => ["secrets", "dropbox", "redirect-uri"] as const,
    // What a secret can be for. Generated from the provider table server-side,
    // so it changes on redeploy and never on a mutation.
    purposes: () => ["secrets", "purposes"] as const,
  },
  runs: {
    consents: (org: string | null, user: string | undefined) =>
      ["runs", "consents", org, user] as const,
    all: () => ["runs"] as const,
    rag: (org: string | null, user: string | undefined, params: Readonly<Record<string, string>>) =>
      ["runs", "rag", org, user, "list", params] as const,
    ragDetail: (org: string | null, user: string | undefined, id: string) =>
      ["runs", "rag", org, user, "detail", id] as const,
    canStop: (orgId: string | null, accountId: string | null, runId: string) =>
      ["runs", "can-stop", orgId, accountId, runId] as const,
    // The AI Architect's bubble: approvals waiting, no agents yet, the reader's
    // failed run. Under `runs` because two of the three are run events.
    assistantSignals: (orgId: string) => ["runs", "assistant-signals", orgId] as const,
    // The window is part of the key: the same agent over two windows is two
    // answers, and caching one as the other is how a figure ends up describing a
    // period nobody asked for. The sort, the minimum-duration filter and the
    // "rated down" filter are here for the same reason: the slowest runs, the
    // newest runs and the runs somebody rated down are different answers over one
    // window, and caching one as another draws the wrong list.
    list: (
      opts: {
        agentId?: string;
        startedFrom?: string;
        startedTo?: string;
        orderBy?: string;
        descending?: boolean;
        rated?: string;
        statuses?: string[];
        partial?: boolean;
        surface?: string;
        source?: string;
        modality?: string;
        modelLabel?: string;
        userId?: string;
        conversationId?: string;
        triggerId?: string;
        agentVersionId?: string;
        isTest?: boolean;
        skip?: number;
      } = {},
    ) =>
      [
        "runs",
        "list",
        opts.agentId ?? "all",
        opts.startedFrom ?? "all-time",
        opts.startedTo ?? "no-end",
        opts.orderBy ?? "started_at",
        opts.descending ?? true,
        opts.rated ?? "any-rating",
        opts.statuses?.join(",") ?? "any-status",
        opts.partial ?? "any-answer",
        opts.surface ?? "any-surface",
        opts.modality ?? "any-modality",
        opts.modelLabel ?? "any-model",
        opts.userId ?? "anyone",
        opts.conversationId ?? "any-conversation",
        opts.agentVersionId ?? "any-version",
        opts.isTest ?? "tests-included",
        opts.skip ?? 0,
        ...(opts.triggerId ? ["trigger", opts.triggerId] : []),
      ] as const,
    detail: (id: string) => ["runs", id] as const,
    // One run's transcript, where the run-detail surface reads the answers
    // people rated down and their comments. Its own key: it is a different body
    // from the run row, and a caching collision would draw one as the other.
    // The scope is part of it - the run's own turns and the whole thread are
    // two different answers.
    transcript: (runId: string, scope: "run" | "conversation" = "run") =>
      ["runs", runId, "transcript", scope] as const,
    // What the run handed its model. Its own key like the transcript's, and for
    // the same reason: a different body from the run row, written once when the
    // run ends and never invalidated by anything the run row is invalidated by.
    manifest: (runId: string) => ["runs", runId, "manifest"] as const,
    // A separate key from `list`, because it is a separate question: `list`
    // answers "the top level", this answers "what did this run delegate", and
    // caching one as the other would show a run's children as the whole history.
    delegations: (parentRunId: string) => ["runs", "list", "delegations", parentRunId] as const,
    // Keyed on the page, because the queue is server-paged: one key for every
    // page would show page one's rows under page three's pager (#1336).
    approvals: (skip = 0) => ["runs", "approvals", skip] as const,
    // The calls the console may decide, without those a live voice call is deciding.
    approvalsWaitingOnMe: () => ["runs", "approvals", "waiting-on-me"] as const,
    linkedApproval: (runId: string, id: string) =>
      ["runs", "approvals", "review", runId, id] as const,
    // The calls some runs are parked on - a workflow run's agent steps.
    approvalsOf: (runIds: readonly string[]) => ["runs", "approvals", "of", ...runIds] as const,
    // The decided record over a window - a different question from the queue,
    // so a different key: the queue must refresh on a decision, the record on
    // a window change.
    approvalHistory: (from: string, to: string) =>
      ["runs", "approvals", "history", from, to] as const,
    // A rolling day count and an explicit range are different answers, so the
    // window descriptor is the key, whichever shape it takes.
    spend: (range: number | { from: string; to: string }) => ["runs", "spend", range] as const,
    /** Failed or out-of-budget runs, for the dashboard's recent-failures card. */
    failures: (limit: number) => ["runs", "failures", limit] as const,
  },
  stats: {
    all: () => ["stats"] as const,
    // The window is part of the key: several widgets asking the same window
    // dedupe into one request, which is the composed response's whole point.
    // `filter` is a card's own narrowing (one agent, one person). It is part of
    // the key because it is part of the question: without it, a card pinned to
    // an agent and a card asking about everybody would share one cached answer
    // and each would show the other's.
    usage: (scope: string, from: string, to: string, filter?: unknown) =>
      ["stats", "usage", scope, from, to, filter ?? null] as const,
    usageByVersion: (agentId: string, from: string, to: string) =>
      ["stats", "usage", "version", agentId, from, to] as const,
    usageByUser: (scope: string, from: string, to: string, limit: number, filter?: unknown) =>
      ["stats", "usage", "user", scope, from, to, limit, filter ?? null] as const,
    usageByHour: (scope: string, from: string, to: string, filter?: unknown) =>
      ["stats", "usage", "hour", scope, from, to, filter ?? null] as const,
    attention: (from: string, to: string) => ["stats", "attention", from, to] as const,
    attentionAll: () => ["stats", "attention"] as const,
  },
  ratings: {
    summary: (scope: string, from: string, to: string) =>
      ["ratings", "summary", scope, from, to] as const,
  },
  moderation: {
    /** Keyed on the organization: reports and blocks belong to one. */
    reports: (org: string | null, status: string) =>
      ["moderation", org, "reports", status] as const,
    allReports: (org: string | null) => ["moderation", org, "reports"] as const,
    blocks: (org: string | null) => ["moderation", org, "blocks"] as const,
    aiProcessing: (org: string | null) => ["moderation", org, "ai-processing"] as const,
  },
  dashboard: {
    /** One card, one query: the three shared_with_me counts travel together. */
    sharedWithMe: () => ["dashboard", "shared-with-me"] as const,
    /**
     * The caller's saved arrangement, keyed on the organization: the layout is
     * per user *and* per org, so switching org must refetch rather than paint
     * one org's arrangement onto another's dashboard.
     */
    layout: (orgId: string) => ["dashboard", "layout", orgId] as const,
    /** The caller's named presets, keyed on the organization for the same reason. */
    presets: (orgId: string) => ["dashboard", "presets", orgId] as const,
  },
  sharing: {
    all: () => ["sharing"] as const,
    detail: (resourceType: SharingResourceType, resourceId: string) =>
      ["sharing", resourceType, resourceId] as const,
  },
  skills: {
    all: () => ["skills"] as const,
    list: (query: {
      search: string;
      categories: string[];
      sort: string;
      skip: number;
      limit: number;
      groupId: string;
      section?: string;
      archived?: boolean;
      ids?: string[];
    }) => ["skills", "list", query] as const,
    sections: (query: {
      arrange: string;
      search: string;
      categories: string[];
      sort: string;
      groupId: string;
    }) => ["skills", "sections", query] as const,
    detail: (id: string) => ["skills", id] as const,
    archiveImpact: (id: string) => ["skills", id, "archive-impact"] as const,
    gallery: () => ["skills", "gallery"] as const,
    galleryPreview: (key: string) => ["skills", "gallery", "preview", key] as const,
    resource: (skillId: string, resourceId: string) =>
      ["skills", skillId, "resources", resourceId] as const,
    versions: (skillId: string, forkId: string | null, skip: number) =>
      ["skills", skillId, "versions", forkId ?? "main", skip] as const,
    version: (skillId: string, versionId: string) =>
      ["skills", skillId, "version", versionId] as const,
    forks: (skillId: string) => ["skills", skillId, "forks"] as const,
    archivedForks: (skillId: string) => ["skills", skillId, "forks", "archived"] as const,
    github: (skillId: string) => ["skills", skillId, "github"] as const,
    githubAttention: () => ["skills", "github-attention"] as const,
    githubFile: (skillId: string, commitSha: string, name: string) =>
      ["skills", skillId, "github", commitSha, name] as const,
    agents: (skillId: string) => ["skills", skillId, "agents"] as const,
    improvements: (skillId: string, forkId: string | null) =>
      ["skills", skillId, "improvements", forkId ?? "main"] as const,
    improvementHistory: (skillId: string, forkId: string | null) =>
      ["skills", skillId, "improvements", forkId ?? "main", "history"] as const,
    problems: (skillId: string, sessionId: string) =>
      ["skills", skillId, "problems", sessionId] as const,
    awaiting: () => ["skills", "improvements-awaiting"] as const,
    behindMain: () => ["skills", "behind-main"] as const,
    /** `at` is where the session stands, so a merge the model filled is read again. */
    merge: (skillId: string, sessionId: string, at: string) =>
      ["skills", skillId, "merge", sessionId, at] as const,
    testSet: (skillId: string) => ["skills", skillId, "test-set"] as const,
    usage: (skillId: string, days: number) => ["skills", skillId, "usage", days] as const,
  },
  mcpOauth: {
    request: (orgId: string, requestId: string) =>
      ["mcp-oauth", orgId, "request", requestId] as const,
    grants: (orgId: string) => ["mcp-oauth", orgId, "grants"] as const,
  },
  // The organization's AI Architect: its agent, status and settings (#2063).
  assistant: (orgId: string) => ["assistant", orgId] as const,
  apiKeys: {
    /** Every key query in one organization, for invalidating after a create or revoke. */
    all: (orgId: string) => ["api-keys", orgId] as const,
    list: (orgId: string) => ["api-keys", orgId, "list"] as const,
    scopes: (orgId: string) => ["api-keys", orgId, "scopes"] as const,
  },
  // The drawings agents made for the caller (#2171).
  visuals: {
    preview: (id: string) => ["visuals", "preview", id] as const,
    all: () => ["visuals"] as const,
    recent: (limit: number) => ["visuals", "recent", limit] as const,
  },
  artifacts: {
    file: (
      id: string | null,
      org: string | null,
      generation: number,
      src: string,
      cover: boolean,
    ) => ["artifacts", id, "file", org, generation, src, cover] as const,
    publishedSource: (
      id: string | undefined,
      org: string | null,
      generation: number,
      version: string | undefined,
    ) => ["artifacts", id, "published-source", org, generation, version] as const,
    discussion: (id: string, org: string | null, generation: number, version: string | null) =>
      ["artifacts", id, "discussion", org, generation, version] as const,
    resumedProposal: (id: string, org: string | null, generation: number, runId: string | null) =>
      ["artifacts", "resumed-proposal", org, generation, id, runId] as const,
    proposals: (id: string, org: string | null, generation: number) =>
      ["artifacts", "proposals", org, generation, id] as const,
    history: (id: string, org: string | null, generation: number, revision: number) =>
      ["artifacts", id, "history", org, generation, revision] as const,
    changes: (
      id: string,
      org: string | null,
      generation: number,
      open: number | null,
      previous?: number,
    ) => ["artifacts", id, "changes", org, generation, open, previous] as const,
    explore: (scope: string | null) => ["artifacts", "explore", scope] as const,
    all: () => ["artifacts"] as const,
    list: (query: {
      search: string;
      agentId: string | null;
      includeArchived: boolean;
      skip: number;
      limit: number;
      groupId: string;
      projectId?: string;
    }) => ["artifacts", "list", query] as const,
    agents: () => ["artifacts", "agents"] as const,
    detail: (id: string) => ["artifacts", id] as const,
    versions: (id: string) => ["artifacts", id, "versions"] as const,
    thumbnail: (id: string, version: string | null, org: string | null, user: string | null) =>
      ["artifacts", id, "thumbnail", version ?? "current", org, user] as const,
    view: (id: string, versionId: string | null, withData = false) =>
      ["artifacts", id, "view", versionId ?? "current", withData ? "data" : "plain"] as const,
    data: (id: string, versionId: string) => ["artifacts", id, "data", versionId] as const,
    reasons: (id: string, versionId: string, nonce: string) =>
      ["artifacts", id, "data", versionId, "reasons", nonce] as const,
    actionRun: (id: string, runId: string) => ["artifacts", id, "action-run", runId] as const,
    disclosure: (id: string, versionId: string) =>
      ["artifacts", id, "disclosure", versionId] as const,
    publicDataDisclosure: (id: string) => ["artifacts", id, "public-data"] as const,
    requestsAll: (id: string) => ["artifacts", id, "requests"] as const,
    requests: (id: string, includeDecided: boolean) =>
      ["artifacts", id, "requests", includeDecided ? "all" : "pending"] as const,
    review: (id: string, versionId: string) => ["artifacts", id, "review", versionId] as const,
    public: (key: string) => ["artifacts", "public", key] as const,
  },
  datasets: {
    sourceMessage: (messageId: string) => ["datasets", "source-message", messageId] as const,
    all: () => ["datasets"] as const,
    /** Every dataset the caller sees, all pages read - the eval start dialog's picker. */
    every: () => ["datasets", "every"] as const,
    /** Whether the caller may run any dataset with a case - one row, read for its total. */
    runnable: () => ["datasets", "runnable"] as const,
    lists: () => ["datasets", "list"] as const,
    list: (query: {
      search: string;
      sort: string;
      skip: number;
      limit: number;
      editable: boolean;
      asksRun: string;
      agent: string;
    }) => ["datasets", "list", query] as const,
    detail: (id: string) => ["datasets", id] as const,
    versions: (id: string) => ["datasets", id, "versions"] as const,
    cases: (id: string, query: { version: number | null; skip: number; limit: number }) =>
      ["datasets", id, "cases", query] as const,
    case: (id: string, caseId: string) => ["datasets", id, "case", caseId] as const,
    generations: (id: string) => ["datasets", id, "generations"] as const,
    keyDraft: (id: string, caseId: string) => ["datasets", id, "key-draft", caseId] as const,
    keyCoverage: (id: string, agentId: string) =>
      ["datasets", id, "key-coverage", agentId] as const,
    proposals: (id: string, query: { skip: number; limit: number }) =>
      ["datasets", id, "proposals", query] as const,
    allScores: (id: string) => ["datasets", id, "scores"] as const,
    scores: (
      id: string,
      query: {
        caseId: string | null;
        pending: boolean;
        outcome: string | null;
        agentId: string | null;
        judgeId: string | null;
        tag: string | null;
        skip: number;
        limit: number;
      },
    ) => ["datasets", id, "scores", query] as const,
    allReviewQueue: () => ["datasets", "review-queue"] as const,
    judgeTemplate: (id: string) => ["datasets", id, "judge-template"] as const,
    reviewQueue: (query: { skip: number; limit: number }) =>
      ["datasets", "review-queue", query] as const,
  },
  contextChanges: {
    all: () => ["context-changes"] as const,
    list: (status: string) => ["context-changes", status] as const,
  },
  authoring: {
    all: () => ["authoring"] as const,
    agent: (agentId: string) => ["authoring", "agent", agentId] as const,
    skill: (skillId: string) => ["authoring", "skill", skillId] as const,
    contexts: () => ["authoring", "context"] as const,
    context: (contextId: string) => ["authoring", "context", contextId] as const,
    waiting: () => ["authoring", "waiting"] as const,
  },
  knowledgeGaps: {
    all: () => ["knowledge-gaps"] as const,
    /** `scope` is `organization`, `collection:<id>` or `agent:<id>`. */
    list: (scope: string, query: { status: string; skip: number; limit: number }) =>
      ["knowledge-gaps", "list", scope, query] as const,
    detail: (id: string) => ["knowledge-gaps", id] as const,
    draftEstimate: (id: string) => ["knowledge-gaps", id, "draft-estimate"] as const,
  },
  evalRuns: {
    all: () => ["eval-runs"] as const,
    forAgent: (agentId: string, query: { skip: number; limit: number }) =>
      ["eval-runs", "agent", agentId, query] as const,
    recent: (limit: number, skip = 0) => ["eval-runs", "recent", limit, skip] as const,
    forDataset: (datasetId: string, query: { skip: number; limit: number }) =>
      ["eval-runs", "dataset", datasetId, query] as const,
    forDraft: (agentId: string, draft: "current" | "earlier" = "current", limit = 1) =>
      ["eval-runs", "draft", agentId, draft, limit] as const,
    armSpec: (runId: string, armId: string) => ["eval-runs", runId, "arm", armId, "spec"] as const,
    detail: (id: string) => ["eval-runs", id] as const,
    cases: (
      id: string,
      query: {
        arm: string | null;
        outcome: string | null;
        tag: string | null;
        caseIds: string[] | null;
        skip: number;
        limit: number;
      },
    ) => ["eval-runs", id, "cases", query] as const,
    comparison: (id: string, query: { arm: string | null; baseline: string | null }) =>
      ["eval-runs", id, "comparison", query] as const,
  },
  evalSuites: {
    all: () => ["eval-suites"] as const,
    forAgent: (agentId: string) => ["eval-suites", "agent", agentId] as const,
    visible: () => ["eval-suites", "visible"] as const,
    results: (agentId: string, suiteId: string, query: { skip: number; limit: number }) =>
      ["eval-suites", "agent", agentId, suiteId, "results", query] as const,
    /** Under the suites, so a result settling refreshes the gate it decides. */
    gate: (agentId: string, environmentId: string, versionId: string) =>
      ["eval-suites", "gate", agentId, environmentId, versionId] as const,
  },
  context: {
    all: () => ["context"] as const,
    list: (query: { search: string; sort: string; skip: number; limit: number; groupId: string }) =>
      ["context", "list", query] as const,
    detail: (id: string) => ["context", id] as const,
  },
  invitations: {
    received: (user: string) => ["invitations", "received", user] as const,
    staged: (flow: string) => ["invitations", "staged", flow] as const,
    all: () => ["invitations"] as const,
    list: (orgId: string) => ["invitations", orgId] as const,
  },
  conversations: {
    search: (term: string) => ["conversations", "search", term] as const,
    waitingQuestions: () => ["conversations", "waiting-questions"] as const,
    unreadCount: (org: string | null) => ["conversations", "unread-count", org] as const,
    all: () => ["conversations"] as const,
    /**
     * One page of the sidebar, under the filters it was fetched with.
     *
     * The filters are part of the key because the server applies them: a
     * search is a request, not a slice of what the client already holds, so
     * two searches are two lists and neither may answer for the other.
     *
     * Called with nothing it is the prefix over every one of them, which is
     * what a mutation invalidates - archiving a thread changes which lists it
     * belongs to, and the ones not on screen are the ones that would otherwise
     * still be holding it when somebody switches tab.
     */
    widget: (
      org: string | null,
      user: string | undefined,
      generation: number,
      muted: readonly string[],
    ) => ["conversations", "list", "widget", org, user, generation, muted] as const,
    list: (params?: string) =>
      params ? (["conversations", "list", params] as const) : (["conversations", "list"] as const),
    /**
     * The newest few, for the dashboard. Its own key because `list()` is owned
     * by the chat sidebar, which caches a different page under a different
     * shape - one key with two fetchers is one of them silently winning.
     */
    recent: (limit: number) => ["conversations", "recent", limit] as const,
    messages: (id: string) => ["conversations", id, "messages"] as const,
    /** One project's chats, paged - under `all()` so a chat's change refreshes it. */
    inProject: (projectId: string) => ["conversations", "project", projectId] as const,
    /** Which project a conversation is in - fixed once it exists. */
    projectOf: (id: string) => ["conversations", "project-of", id] as const,
    /** Every column of the chat board; a status change moves a chat between them. */
    board: () => ["conversations", "board"] as const,
    /** One column of the chat board: the caller's chats and those shared with them. */
    boardColumn: (column: string, orgId: string | null) =>
      ["conversations", "board", column, orgId] as const,
  },
  rooms: {
    all: () => ["rooms"] as const,
    list: (orgId: string | null) => ["rooms", "joined", orgId] as const,
    directory: (orgId: string | null, page: number) => ["rooms", "directory", orgId, page] as const,
    members: (roomId: string, orgId: string | null) => ["rooms", "members", roomId, orgId] as const,
    /** Outside `rooms`: a message read in a room refreshes the list, not what the room keeps. */
    activity: (roomId: string, orgId: string | null) => ["room-activity", roomId, orgId] as const,
    /** Under every organization, for the socket's news of one room. */
    activityOf: (roomId: string) => ["room-activity", roomId] as const,
    search: (roomId: string, orgId: string | null, query: string) =>
      ["room-search", roomId, orgId, query] as const,
    searchesOf: (roomId: string) => ["room-search", roomId] as const,
    catchUpsOf: (roomId: string) => ["room-catch-up", roomId] as const,
    catchUp: (roomId: string, orgId: string | null, since: string | null) =>
      ["room-catch-up", roomId, orgId, since] as const,
  },
  conversationShares: {
    accessAll: () => ["conversation-shares", "access"] as const,
    all: () => ["conversation-shares"] as const,
    list: (conversationId: string) => ["conversation-shares", conversationId] as const,
    sharedLists: () => ["conversation-shares", "shared-with-me"] as const,
    sharedWithMe: (
      skip: number,
      limit: number,
      orgId: string | null = null,
      includeArchived = true,
    ) => ["conversation-shares", "shared-with-me", skip, limit, orgId, includeArchived] as const,
    /** What the reader may do in one conversation their own listing does not hold. */
    access: (conversationId: string, orgId: string | null) =>
      ["conversation-shares", "access", conversationId, orgId] as const,
  },
  kb: {
    all: () => ["kb"] as const,
    list: () => ["kb", "list"] as const,
    // `["kb", id]` is also the prefix over everything below, so invalidating it
    // refreshes the whole detail page - the collection, its documents and the
    // three sources feeding it - in one call.
    detail: (id: string) => ["kb", id] as const,
    archiveImpact: (id: string) => ["kb", id, "archive-impact"] as const,
    documents: (id: string) => ["kb", id, "documents"] as const,
    // Which files are versions of one document, and what waits for a decision.
    editions: (id: string, query?: object) =>
      ["kb", id, "editions", ...(query ? [query] : [])] as const,
    documentSearch: (id: string, text: string) => ["kb", id, "document-search", text] as const,
    // One numbered page of the documents list, beside the per-document keys
    // under the same prefix; `isDocumentsPage` tells the two apart.
    documentsPage: (id: string, page: number, query = "") =>
      ["kb", id, "documents", page, ...(query ? [query] : [])] as const,
    probeEstimate: (id: string) => ["kb", id, "embedding-probe-estimate"] as const,
    // The three sources feeding a collection, each its own key so a failure in
    // one is that section's rather than the page's. They sit behind
    // `connections:manage`, so a member who may read the collection but not the
    // integrations gets the page with these three empty, not an error.
    syncSources: (id: string) => ["kb", id, "sync-sources"] as const,
    orgIntegrations: (id: string) => ["kb", id, "org-integrations"] as const,
    connectors: (id: string) => ["kb", id, "connectors"] as const,
    // One source's run history, beneath `syncSources` so whatever refreshes the
    // sources - the page's Refresh, an ingest poll - refreshes an open history too.
    syncLogs: (id: string, sourceId: string) =>
      ["kb", id, "sync-sources", sourceId, "logs"] as const,
    // Whether the KB's documents are still indexing, from `/kb/{id}/ingestion`.
    ingestion: (id: string) => ["kb", id, "ingestion"] as const,
    // One document's stored file, as the viewer reads it. Text and bytes keyed
    // apart because they are two different bodies for one download route, and a
    // viewer showing a PDF must not be handed a cached string for it.
    documentText: (id: string, documentId: string) =>
      ["kb", id, "documents", documentId, "text"] as const,
    documentBytes: (id: string, documentId: string) =>
      ["kb", id, "documents", documentId, "bytes"] as const,
    // What the parser made of one document, read back out of the chunks it
    // produced. Registered because two tabs of the viewer read it - the parse as
    // pages, and the same payload as the JSON that was actually stored - and a
    // stored parse does not change, so the second tab must not fetch it again.
    documentParsed: (id: string, documentId: string) =>
      ["kb", id, "documents", documentId, "parsed"] as const,
    // A PDF original's pages and each page drawn, for the upload preview. A
    // stored original does not change, so neither do these.
    documentPages: (id: string, documentId: string) =>
      ["kb", id, "documents", documentId, "pages"] as const,
    documentPage: (id: string, documentId: string, pageNum: number) =>
      ["kb", id, "documents", documentId, "pages", pageNum] as const,
    // A picture an indexed description names; stored once, so it does not change.
    documentPicture: (id: string, documentId: string, pictureId: string) =>
      ["kb", id, "documents", documentId, "pictures", pictureId] as const,
    // One document's row, polled by the upload preview while its parse runs:
    // the listing pages, and the file just added may not be on the loaded one.
    documentRow: (id: string, documentId: string) =>
      ["kb", id, "documents", documentId, "row"] as const,
    // A document found by the name a citation gave it, under the base's
    // documents so an upload or a delete there refreshes what it resolves to.
    documentNamed: (id: string, filename: string) =>
      ["kb", id, "documents", "named", filename] as const,
  },
  attachments: {
    // A chat attachment, which is scoped to the user rather than to a collection
    // or a workspace - so it is keyed on nothing but the file's own id.
    text: (fileId: string) => ["attachment", fileId, "text"] as const,
    bytes: (fileId: string) => ["attachment", fileId, "bytes"] as const,
    // The same file read through a run rather than through its uploader, and
    // keyed apart on purpose: the two addresses authorise different callers, so a
    // reviewer's 200 must not be answered from a cache entry a 404 wrote.
    runText: (runId: string, fileId: string) =>
      ["attachment", "run", runId, fileId, "text"] as const,
    runBytes: (runId: string, fileId: string) =>
      ["attachment", "run", runId, fileId, "bytes"] as const,
  },
  rag: {
    // Keyed on the organization: a sync source names a collection and a remote
    // folder, both of which belong to one tenant, and a cache that outlived an
    // org switch would paint the previous tenant's names onto the new one's
    // dashboard for as long as the refetch took.
    syncSources: (orgId: string) => ["rag", "sync", orgId, "sources"] as const,
  },
  integrations: {
    all: () => ["integrations"] as const,
    // Keyed on the organization, not shared with `kb`: these rows belong to the
    // organization rather than to any collection, and a cache that outlived an
    // org switch would show the previous tenant's connectors on the new one's
    // page - with the connector names being the part worth not leaking.
    reusable: (orgId: string) => ["integrations", "reusable", orgId] as const,
    connectors: (orgId: string) => ["integrations", "connectors", orgId] as const,
  },
  slashCommands: {
    list: () => ["slash-commands", "list"] as const,
  },
  // What the platform proposed to the signed-in person overnight (#2301).
  watches: {
    connections: () => ["watches", "connections"] as const,
    mine: () => ["watches"] as const,
    mineWithArchived: () => ["watches", "with-archived"] as const,
    presets: () => ["watches", "presets"] as const,
  },
  suggestions: {
    mine: () => ["suggestions"] as const,
    // Under `mine`'s prefix, so an answer anywhere refreshes the history too.
    history: () => ["suggestions", "history"] as const,
    starters: () => ["suggestions", "starters"] as const,
  },
  outcomes: {
    all: () => ["outcomes"] as const,
    // Under `all`'s prefix, so settling one anywhere refreshes every card showing it.
    conversation: (conversationId: string) => ["outcomes", "conversation", conversationId] as const,
  },
  notifications: {
    all: () => ["notifications"] as const,
    preferences: () => ["notifications", "preferences"] as const,
    destinations: (organizationId: string | null) =>
      ["notifications", "destinations", organizationId] as const,
    inbox: () => ["notifications", "inbox"] as const,
    unreadCount: () => ["notifications", "unread-count"] as const,
  },
  connectedAccounts: {
    setup: (provider: string) => ["connected-accounts", "setup", provider] as const,
    all: () => ["connected-accounts"] as const,
    // A person's own, and the organization's: two owners, two lists.
    mine: () => ["connected-accounts", "mine"] as const,
    organization: () => ["connected-accounts", "organization"] as const,
  },
  mcpConnections: {
    all: () => ["mcp-connections"] as const,
    list: () => ["mcp-connections", "list"] as const,
    workspace: () => ["mcp-connections", "workspace"] as const,
    // The organization's own servers. A separate key rather than a parameter on
    // `list()`, because the two are different resources from different
    // endpoints - sharing a key would let one page's refetch overwrite the
    // other's data with rows it has no business showing.
    org: () => ["mcp-connections", "org"] as const,
    // What the editor of one workflow may pick: its own endpoint and projection, so its own key.
    usable: (workflowId: string) => ["mcp-connections", "usable", workflowId] as const,
    calls: (connectionId: string) => ["mcp-connections", "calls", connectionId] as const,
    archived: (scope: string) => ["mcp-connections", "archived", scope] as const,
    archiveImpact: (scope: string, connectionId: string) =>
      ["mcp-connections", "archive-impact", scope, connectionId] as const,
  },
  // A task's recorded changes and the current reader's permission to revert them.
  codingChanges: {
    all: () => ["coding-changes"] as const,
    detail: (changeId: string) => ["coding-changes", changeId] as const,
  },
  conversationWorkspace: {
    context: (ownerId: string | null, orgId: string | null, conversationId: string | null) =>
      ["conversation-workspace", "context", ownerId, orgId, conversationId] as const,
    all: () => ["conversation-workspace"] as const,
    files: (conversationId: string) => ["conversation-workspace", conversationId] as const,
    file: (conversationId: string, path: string) =>
      ["conversation-workspace", conversationId, path] as const,
    // The same file's bytes, keyed apart from its text: two different bodies, and
    // a viewer showing a PDF must not read a cached string for it.
    bytes: (conversationId: string, path: string) =>
      ["conversation-workspace", conversationId, path, "bytes"] as const,
  },
  sandboxWorkspaces: {
    all: () => ["sandbox-workspaces"] as const,
    files: (id: string) => ["sandbox-workspaces", "files", id] as const,
    // Every file across every visible workspace, which is a different request
    // from any one workspace's - and an expensive one, so it gets its own entry
    // rather than sharing the listing's.
    allFiles: () => ["sandbox-workspaces", "all-files"] as const,
    // One file's bytes, for a download or an image. Keyed apart from `file`, which
    // holds the same file's text - they are two different bodies.
    bytes: (id: string, path: string) => ["sandbox-workspaces", "bytes", id, path] as const,
    file: (id: string, path: string) => ["sandbox-workspaces", "file", id, path] as const,
  },
  skillChecks: {
    all: () => ["skill-checks"] as const,
    skill: (skillId: string) => ["skill-checks", skillId] as const,
    detail: (skillId: string, checkId: string) => ["skill-checks", skillId, checkId] as const,
    line: (skillId: string, forkId: string | null, page = 0) =>
      ["skill-checks", skillId, "line", forkId ?? "main", page] as const,
    awaiting: () => ["skill-checks", "awaiting"] as const,
  },
  skillChanges: {
    all: () => ["skill-changes"] as const,
    // Keyed by filter: the reviewer's list is the pending ones, and a page
    // showing every decided proposal must not overwrite it in the cache.
    list: (status: string) => ["skill-changes", "list", status] as const,
    // A run rewrites a waiting change in place, so one change is read per revision.
    detail: (id: string, revision: number) => ["skill-changes", "detail", id, revision] as const,
  },
  serviceConnections: {
    all: () => ["service-connections"] as const,
    list: () => ["service-connections", "list"] as const,
    probeEstimate: (id: string) => ["service-connections", id, "probe-estimate"] as const,
  },
  wikiGraph: {
    source: (source: import("./workspace-files").FileSource) => ["wiki-graph", source] as const,
  },
  appTasks: {
    all: () => ["app-tasks"] as const,
    ofApp: (artifactId: string, search: { q: string; limit: number }) =>
      ["app-tasks", "app", artifactId, search] as const,
    ofProject: (projectId: string, filters: object) =>
      ["app-tasks", "project", projectId, filters] as const,
    projectAll: (projectId: string) => ["app-tasks", "project", projectId] as const,
    detail: (taskId: string) => ["app-tasks", taskId] as const,
    files: (taskId: string) => ["app-tasks", taskId, "files"] as const,
    file: (taskId: string, path: string) => ["app-tasks", taskId, "file", path] as const,
    bytes: (taskId: string, path: string) => ["app-tasks", taskId, "bytes", path] as const,
  },
  projects: {
    executionReadiness: (
      projectId: string | null,
      agentId: string | null,
      conversationId: string | null,
    ) => ["projects", projectId, "execution-readiness", agentId, conversationId] as const,
    resources: (id: string, search: string) => ["projects", id, "resources", search] as const,
    candidates: (kind: string) => ["projects", "candidates", kind] as const,
    tracking: (id: string) => ["projects", id, "tracking"] as const,
    trackingReviews: (id: string) => ["projects", id, "tracking-review"] as const,
    trackingReview: (id: string, agentId: string | null, versionId: string | null) =>
      ["projects", id, "tracking-review", agentId, versionId] as const,
    all: () => ["projects"] as const,
    list: (query: { search: string; skip: number; limit: number }) =>
      ["projects", "list", query] as const,
    detail: (id: string) => ["projects", id] as const,
    files: (id: string) => ["projects", id, "files"] as const,
    file: (id: string, path: string) => ["projects", id, "file", path] as const,
    // The same file's bytes, keyed apart from its text: two bodies for one path.
    bytes: (id: string, path: string) => ["projects", id, "bytes", path] as const,
  },
  externalAgents: {
    all: () => ["external-agents"] as const,
    list: () => ["external-agents", "list"] as const,
  },
  sandboxConnections: {
    all: () => ["sandbox-connections"] as const,
    list: () => ["sandbox-connections", "list"] as const,
    // What one connection's service allows, keyed per connection: a policy is a
    // round trip to a host that may be down, and two connections must not share
    // a cache entry that one of them cannot fill.
    policy: (id: string) => ["sandbox-connections", "policy", id] as const,
    // Whether this deployment runs a service of its own. One entry: it is a fact
    // about the deployment rather than about any connection.
    local: () => ["sandbox-connections", "local"] as const,
    // The library's runtime catalog. Static for the life of the deployment, so it
    // is keyed once and never invalidated.
    runtimes: () => ["sandbox-connections", "runtimes"] as const,
    // Live state on a host, keyed per connection for the same reason the policy
    // is: two hosts must not share a cache entry one of them cannot fill. `usage`
    // is part of the key rather than appended at the call site: a listing the
    // service sampled for per-sandbox usage is a different, more expensive
    // request than one without, so the two must not share a cache entry.
    sessions: (id: string, usage = false) =>
      ["sandbox-connections", "sessions", id, usage] as const,
    // The durable record, keyed on the whole query: the filters narrow a request
    // rather than an array, so two filters are two cache entries - which is what
    // makes paging back and forth free.
    operations: (query: Record<string, unknown>) =>
      ["sandbox-connections", "operations", query] as const,
    events: (id: string, sessionId: string) =>
      ["sandbox-connections", "events", id, sessionId] as const,
  },
  mcpServers: {
    // The organization catalog. Not under `agents`: the same list backs the
    // Builder and Settings, and invalidating the agent registry must not
    // discard a catalog that only changes on redeploy.
    catalog: () => ["mcp-servers", "catalog"] as const,
    // The platform's own server's tools: fixed for a deployment, like the catalog.
    platformTools: () => ["mcp-servers", "platform-tools"] as const,
    // Keyed on the query and the page: the list is a request now, so each page
    // of each query is its own resource rather than a filter over one blob.
    lists: () => ["mcp-servers", "list"] as const,
    listPage: (
      query: string,
      category: string,
      auth: string,
      skip: number,
      limit: number,
      state = "all",
    ) => ["mcp-servers", "list", query, category, auth, skip, limit, state] as const,
    // Every page of one query, read one after another - what a review has to see whole.
    listEvery: (query: string, category: string, auth: string, state: string) =>
      ["mcp-servers", "list", query, category, auth, "every", state] as const,
    // One server by its key, curated or mirrored - what a chat's connection card shows.
    entries: () => ["mcp-servers", "entry"] as const,
    entry: (key: string) => ["mcp-servers", "entry", key] as const,
  },
  mfa: (userId: string) => ["mfa", userId] as const,
  actingCredentials: {
    // Across every organization the person belongs to, so no organization in it.
    all: () => ["acting-credentials"] as const,
  },
  preConfirmation: {
    mine: () => ["pre-confirmation"] as const,
  },
  accountActivity: {
    mine: () => ["account-activity", "mine"] as const,
    members: (organizationId: string, memberId?: string) =>
      ["account-activity", "members", organizationId, memberId ?? null] as const,
  },
  sessions: {
    // The namespace, for invalidating every page at once: a revocation shifts
    // rows across all of them, so refreshing only the page on screen leaves
    // revoked sessions cached on the others.
    all: () => ["sessions"] as const,
    list: (page: number) => ["sessions", "list", page] as const,
  },
  admin: {
    stats: () => ["admin", "stats"] as const,
    // One user's recent conversations, for the admin user drawer. Both are part
    // of the key because both are part of the request: a different user or a
    // different limit is a different answer, and `unknown` let a caller drift
    // onto a fresh key with a typo instead of failing.
    conversations: (params: { userId?: string; limit?: number }) =>
      ["admin", "conversations", params] as const,
    system: () => ["admin", "system"] as const,
    /** One person's memberships, last-seen and open sessions - the user drawer. */
    userDetail: (userId: string) => ["admin", "users", userId, "detail"] as const,
    // The deployment-wide answer-quality summary over a window. The window is
    // the key, so picking another period refetches rather than re-rendering the
    // last one's chart.
    ratings: (params: { from?: string; to?: string }) => ["admin", "ratings", params] as const,
    // The params are part of the key because they are part of the request. The
    // top-organizations card asks for five and the admin list for fifty of
    // whatever it is narrowed to; under a bare key whichever mounted first
    // filled the cache and the other rendered its answer.
    organizations: (params: Record<string, string>) => ["admin", "organizations", params] as const,
    // One tenant in full, for the per-tenant page the admin drawer links to (#1245).
    organizationDetail: (orgId: string) => ["admin", "organizations", orgId, "detail"] as const,
    // This deployment's own identity and access policy, as its administrator
    // edits it. Distinct from `branding.notice()` below, which is the same row
    // read by everybody: invalidating one must not refetch the other, since the
    // form and the banner answer different questions about it.
    settings: () => ["admin", "settings"] as const,
    // The deployment's job queue (#2219). One root, so a retry or a resume
    // refreshes the header's counts and every filtered page under it at once.
    updates: () => ["admin", "updates"] as const,
    diagnostics: () => ["admin", "diagnostics"] as const,
    backgroundJobs: () => ["admin", "background-jobs"] as const,
    backgroundJobActivity: (window: string) =>
      ["admin", "background-jobs", "activity", window] as const,
    backgroundJobList: (filters: { status?: string; pool?: string }) =>
      ["admin", "background-jobs", "list", filters] as const,
  },
  mobile: {
    settings: () => ["mobile", "settings"] as const,
    push: (userId?: string, tenant?: string | null) => ["mobile", "push", userId, tenant] as const,
    pushPreferences: (userId?: string, tenant?: string | null) =>
      ["mobile", "push-preferences", userId, tenant] as const,
  },
  desktop: {
    focus: () => ["desktop", "focus"] as const,
    readiness: () => ["desktop", "readiness"] as const,
    // What the desktop app holds for this person - blobby, the shortcuts, the
    // window - read over IPC rather than HTTP, but the same kind of answer: a
    // page reads it, a change writes it back and invalidates it.
    state: () => ["desktop", "state"] as const,
    /** This computer's own connection, which the shell reports and pushes. */
    device: () => ["desktop", "device"] as const,
    routineGrants: (org: string | null, user: string | null, device: string | null) =>
      ["desktop", "routine-grants", org, user, device] as const,
    local: () => ["desktop", "local"] as const,
    services: () => ["desktop", "services"] as const,
    agents: () => ["desktop", "agents"] as const,
    externalAgents: () => ["desktop", "external-agents"] as const,
    codingOptions: (harness: string | null) => ["desktop", "coding-options", harness] as const,
    externalOptionsAll: () => ["desktop", "external-options"] as const,
    externalOptions: (id: string | null) => ["desktop", "external-options", id] as const,
    skills: () => ["desktop", "skills"] as const,
    localFiles: (root: string) => ["desktop", "local", "files", root] as const,
    localFile: (root: string, path: string) => ["desktop", "local", "file", root, path] as const,
    /** The inbox's newest page as the desktop bridge reads it, once per unread count. */
    inbox: (unread: number) => ["desktop", "inbox", unread] as const,
  },
  branding: {
    // The announcement banner. Not the public branding read - that one is
    // resolved on the server above `[locale]` and handed down through a context,
    // so it never enters the query cache at all.
    notice: () => ["branding", "notice"] as const,
  },
  tables: {
    linkedRecord: (org: string | null, generation: number, table?: string, record?: string) =>
      ["tables", "app-record", org, generation, table, record] as const,
    linkedName: (org: string | null, generation: number, table?: string) =>
      ["tables", "app-name", org, generation, table] as const,
    linkOptions: (org: string | null, generation: number, table: string, search: string) =>
      ["tables", "app-link", org, generation, table, search] as const,
    assignees: (id: string) => ["tables", id, "assignees"] as const,
    all: () => ["tables"] as const,
    pages: (search: string) => ["tables", "pages", search] as const,
    // The whole query object as the key, matching `skills.list`/`context.list`:
    // the server applies `search`/`includeArchived`/paging, so two filters are
    // two cache entries rather than one list narrowed on the client.
    list: (query: {
      search: string;
      includeArchived: boolean;
      sort: string;
      scope: string | null;
      skip: number;
      limit: number;
    }) => ["tables", "list", query] as const,
    templates: () => ["tables", "templates"] as const,
    // Every `list(...)` page at once: what creating, renaming or archiving a
    // table invalidates, without refetching every cached table's records.
    lists: () => ["tables", "list"] as const,
    catalog: () => ["tables", "list", "catalog"] as const,
    detail: (id: string) => ["tables", id] as const,
    /** Who has the table open (#3902): under the table, so it goes with it. */
    viewers: (id: string) => ["tables", id, "viewers"] as const,
    schemaVersions: (id: string) => ["tables", id, "schema-versions"] as const,
    // The workflows a table runs when a record is added, and what each record led to.
    triggers: (id: string) => ["tables", id, "triggers"] as const,
    triggerAdmissions: (id: string, triggerId: string) =>
      ["tables", id, "triggers", triggerId, "admissions"] as const,
    // A table's records under one query - the active view's filters/sort/page,
    // or a kanban lane's own narrowed one. Keyed on the whole query object so a
    // lane's filtered fetch and the grid's unfiltered one never collide.
    records: (tableId: string, query: unknown) => ["tables", tableId, "records", query] as const,
    // Every `records(tableId, …)` query at once: what a record write invalidates,
    // without also refetching the table itself, its views and its schema versions.
    recordsAll: (tableId: string) => ["tables", tableId, "records"] as const,
    // An agent column's latest fill: its own key, polled while it runs.
    fill: (tableId: string, columnId: string) => ["tables", tableId, "fills", columnId] as const,
    // Every agent column's fill: a record write can start one, so it reads them again.
    fills: (tableId: string) => ["tables", tableId, "fills"] as const,
    // The cells of an agent column waiting on a person: under `recordsAll`, since a
    // write to a record can take one off the list.
    cellsToReview: (tableId: string, columnId: string) =>
      ["tables", tableId, "records", "review", columnId] as const,
    // The table's background imports: polled while one uploads or runs.
    imports: (tableId: string) => ["tables", tableId, "imports"] as const,
    // What filling it would cost now: under `recordsAll`, since it counts the empty cells.
    fillEstimate: (tableId: string, columnId: string, mode: FillMode) =>
      ["tables", tableId, "records", "fill-estimate", columnId, mode.refill, mode.rest] as const,
    // What a type change would rewrite: under `recordsAll`, since it counts their values.
    schemaPreview: (tableId: string, change: unknown) =>
      ["tables", tableId, "records", "schema-preview", change] as const,
    // The grid's records loaded page after page, and how many match: both under
    // `recordsAll`, so a record write refreshes them with every other listing.
    recordsInfinite: (tableId: string, query: unknown) =>
      ["tables", tableId, "records", "infinite", query] as const,
    recordCount: (tableId: string, query: unknown) =>
      ["tables", tableId, "records", "count", query] as const,
    // A calendar view's visible range: under `recordsAll`, so moving a record refreshes it.
    // The filters and search on screen are part of a read: changing them reads again.
    calendar: (
      tableId: string,
      viewId: string,
      range: { from: string; to: string },
      working: WorkingQuery | null = null,
    ) => ["tables", tableId, "records", "calendar", viewId, range, working] as const,
    timeline: (
      tableId: string,
      viewId: string,
      range: { from: string; to: string },
      working: WorkingQuery | null = null,
    ) => ["tables", tableId, "records", "timeline", viewId, range, working] as const,
    // A sprint board's summary: under `recordsAll`, so moving a card refreshes its burndown.
    sprint: (tableId: string, viewId: string, on: string) =>
      ["tables", tableId, "records", "sprint", viewId, on] as const,
    // One record, as "reload and reapply" refetches it after a conflict.
    record: (tableId: string, recordId: string) => ["tables", tableId, "record", recordId] as const,
    // What the record page reads beside the record, under it so one invalidation refreshes all.
    revisions: (tableId: string, recordId: string) =>
      ["tables", tableId, "record", recordId, "revisions"] as const,
    comments: (tableId: string, recordId: string) =>
      ["tables", tableId, "record", recordId, "comments"] as const,
    // The answers of agents the reader asked in the comments, awaiting them.
    commentAnswers: (tableId: string, recordId: string) =>
      ["tables", tableId, "record", recordId, "comment-answers"] as const,
    linkedFrom: (tableId: string, recordId: string) =>
      ["tables", tableId, "record", recordId, "linked-from"] as const,
    // An agent asked to draft into the record or to answer in its comments.
    agentRun: (tableId: string, recordId: string, requestId: string) =>
      ["tables", tableId, "record", recordId, "agent-run", requestId] as const,
    views: (tableId: string) => ["tables", tableId, "views"] as const,
    // One kind's views, as the picker for that tab reads them; under `views` so
    // one invalidation refreshes every kind.
    viewsOfKind: (tableId: string, kind: string | null) =>
      ["tables", tableId, "views", kind ?? "all"] as const,
  },
} as const;

/**
 * For invalidating `qk.artifacts.all()`: every artifact query except one
 * artifact's open page - its signed address and its live data. A change that
 * leaves the page as it is (a public link, its visibility) would otherwise mint
 * the page again and blank it while it reloads.
 */
export function exceptOpenPage(artifactId: string | null) {
  return ({ queryKey }: { queryKey: readonly unknown[] }): boolean => {
    const [, id, kind] = queryKey;
    return !(id === artifactId && (kind === "view" || kind === "data"));
  };
}
