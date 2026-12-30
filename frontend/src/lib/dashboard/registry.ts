/**
 * The widget catalog: every card the dashboard can show, with its gate.
 *
 * Three rules, inherited from the design review, that must survive every
 * refactor:
 *
 * - A gate takes what it needs - `(can, isAppAdmin)` - never a closure over
 *   module state, so a widget is testable alone.
 * - Span and title ride the layout entry, not this catalog: the same widget
 *   may appear twice on one page with different spans and titles.
 * - Catalog metadata (default span, "see all" destination, i18n-keyed copy)
 *   is here from day one, because the future user-arranged dashboard picks
 *   from this list and retrofitting metadata is expensive.
 *
 * Copy lives in the `dashboard.widgets.<id>.*` i18n namespace, keyed by the
 * widget id - ids are stable registry keys, safe to persist and to translate.
 */

import { ROUTES } from "@/lib/constants";
import { runsHref } from "@/lib/runs/filter-params";
import { Perm, type Permission } from "@/types/permissions";

export type WidgetId =
  | "summary"
  | "platform"
  | "health"
  | "background-tasks"
  | "background-jobs"
  | "top-orgs"
  | "platform-ratings"
  | "runs"
  | "outcomes"
  | "surfaces"
  | "agents"
  | "latency"
  | "active-users"
  | "top-people"
  | "spend"
  | "model-mix"
  | "version-compare"
  | "approvals"
  | "recent-failures"
  | "budget-headroom"
  | "department-spend"
  | "mcp-health"
  | "knowledge-freshness"
  | "members"
  | "reachable"
  | "org-ratings"
  | "department-quality"
  | "my-agents"
  | "conversations"
  | "rooms"
  | "my-activity"
  | "my-summary"
  | "my-waiting"
  | "my-day"
  | "my-work"
  | "my-top-agents"
  | "my-quality"
  | "shared-with-you"
  | "sandbox-capacity"
  | "sandbox-sessions"
  | "sandbox-policy"
  | "channels"
  | "knowledge"
  | "activity-rhythm"
  | "routines"
  | "event-sources"
  | "notifications"
  | "artifacts"
  | "datasets"
  | "review-queue"
  | "eval-runs"
  | "eval-suites"
  | "phone-calls"
  | "voice-minutes"
  | "projects"
  | "recent-visuals"
  | "authoring-suggestions"
  | "knowledge-gaps"
  | "needs-attention"
  | "improvements-waiting"
  | "github-skills"
  | "tables"
  | "workflows"
  | "approval-outcomes"
  | "workflow-logs"
  | "suggestions";
/**
 * Every width a saved placement may carry, out of twelve columns. The backend
 * accepts exactly this set; a card is drawn at the nearest {@link CardWidth}.
 */
export type Span = "s3" | "s4" | "s5" | "s6" | "s7" | "s8" | "s12";

/** The widths a card is drawn at: a third, a half, two thirds or the full row. */
export type CardWidth = Extract<Span, "s4" | "s6" | "s8" | "s12">;

/**
 * The family a widget belongs to, used only to group the "add a widget"
 * catalog so a long list is browsable. It is not a gate and not a layout - a
 * widget's audience is its `gate`, and where it sits on a page is its layout
 * entry; this is purely how the picker sorts its shelves.
 */
export type WidgetCategory =
  "you" | "usage" | "quality" | "automation" | "data" | "people" | "system";

/** The order the picker shows its groups in, personal to deployment-wide. */
export const CATEGORY_ORDER: WidgetCategory[] = [
  "you",
  "usage",
  "quality",
  "automation",
  "data",
  "people",
  "system",
];

/**
 * Every presentation any widget can draw in.
 *
 * One union rather than a per-widget one, because it is also the backend's
 * boundary check (`WIDGET_STYLES` in `app/schemas/dashboard_layout.py`, kept
 * equal by `tests/test_dashboard_registry.py`). Which of these a given widget
 * actually offers is {@link WidgetOptionSpec.styles} below - the first entry
 * there is that widget's default, and a stored style it does not offer falls
 * back to it rather than rendering nothing.
 */
/* `donut` is one bar cut into blocks: stored layouts keep the name it had as a ring. */
export type WidgetStyle = "area" | "bars" | "donut" | "meter";

/**
 * What a person may change about one card, declared by the widget itself.
 *
 * The page carries one time filter and one organization; a card carrying its
 * own window - or its own agent - is how "the last 90 days for jarvis" sits
 * beside "this month, everything" on one dashboard. A widget that declares
 * nothing here offers no knobs, which is the honest answer for a card whose
 * data has no window and no subject (the health probes, the sandbox host).
 */
export interface WidgetOptionSpec {
  /** The card may pin its own window instead of following the page filter. */
  period?: boolean;
  /** Presentations this widget can draw in. The first is its default. */
  styles?: readonly WidgetStyle[];
  /** The card may be narrowed to one agent. */
  agent?: boolean;
  /** The card may be narrowed to one person. */
  person?: boolean;
}

/** Whether this caller may see a widget. Injected, never read off globals. */
export type Gate = (can: (permission: Permission) => boolean, isAppAdmin: boolean) => boolean;

export interface WidgetDef {
  id: WidgetId;
  gate: Gate;
  defaultSpan: CardWidth;
  /** Which shelf the picker files this card under. Not a gate, not a layout. */
  category: WidgetCategory;
  /** Where "see all" points - a page that already exists. Absent = no link. */
  seeAll?: string;
  /** What a person may change about this card. Absent = nothing. */
  options?: WidgetOptionSpec;
}

/** The knobs a widget offers, or an empty spec for one that offers none. */
export function optionSpec(id: WidgetId): WidgetOptionSpec {
  return WIDGETS[id].options ?? {};
}

/**
 * The style to draw `id` in, given what a placement asked for.
 *
 * A style the widget does not offer answers with its default: a stored option
 * outlives the release that wrote it, and a card that renders the wrong chart
 * is better than a card that renders nothing.
 */
export function resolveStyle(id: WidgetId, asked: string | undefined): WidgetStyle | null {
  const styles = optionSpec(id).styles;
  if (!styles || styles.length === 0) return null;
  return styles.includes(asked as WidgetStyle) ? (asked as WidgetStyle) : (styles[0] ?? null);
}

const adminOnly: Gate = (_can, isAppAdmin) => isAppAdmin;
const holds =
  (permission: Permission): Gate =>
  (can) =>
    can(permission);
// A card whose primary read (`GET /notifications`) needs nothing beyond being
// signed in - every membership, including a viewer's, has its own inbox.
const everyone: Gate = () => true;

export const WIDGETS: Record<WidgetId, WidgetDef> = {
  "background-tasks": {
    id: "background-tasks",
    gate: everyone,
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.CHAT,
  },
  "activity-rhythm": {
    id: "activity-rhythm",
    gate: holds(Perm.runsView),
    defaultSpan: "s8",
    category: "usage",
    options: { period: true, agent: true, person: true },
    seeAll: ROUTES.RUNS,
  },
  routines: {
    id: "routines",
    // What `GET /triggers` itself demands. Not `runsView`: the outcome half of
    // each row is a run read and is fetched only when the caller holds that,
    // where the routines themselves - cadence, paused, next fire - need only to
    // be allowed to see the agents they hang off.
    gate: holds(Perm.agentsView),
    defaultSpan: "s4",
    category: "automation",
    seeAll: ROUTES.ROUTINES,
  },
  "event-sources": {
    id: "event-sources",
    gate: holds(Perm.eventSourcesView),
    defaultSpan: "s4",
    category: "automation",
    seeAll: ROUTES.EVENT_SOURCES,
  },
  channels: {
    id: "channels",
    gate: holds(Perm.channelsManage),
    defaultSpan: "s4",
    category: "automation",
    seeAll: ROUTES.CHANNELS,
  },
  knowledge: {
    id: "knowledge",
    gate: holds(Perm.collectionsView),
    defaultSpan: "s6",
    category: "data",
    seeAll: ROUTES.RAG,
  },
  tables: {
    id: "tables",
    gate: holds(Perm.tablesView),
    defaultSpan: "s6",
    category: "data",
    seeAll: ROUTES.TABLES,
  },
  // The period sets what the figures count; the runs waiting on a person are
  // counted whatever the window, because they are waiting now.
  workflows: {
    id: "workflows",
    gate: holds(Perm.workflowsView),
    defaultSpan: "s8",
    category: "automation",
    seeAll: ROUTES.WORKFLOWS,
  },
  // Catalog only: most organizations have no approval step, and the Workflows
  // card already counts the runs waiting on a person.
  "approval-outcomes": {
    id: "approval-outcomes",
    gate: holds(Perm.workflowsView),
    defaultSpan: "s4",
    category: "automation",
    seeAll: ROUTES.WORKFLOWS,
  },
  // Catalog only: a log is only as busy as the Quick Logs its workflows set.
  "workflow-logs": {
    id: "workflow-logs",
    gate: holds(Perm.workflowsView),
    defaultSpan: "s8",
    category: "automation",
    seeAll: ROUTES.WORKFLOWS,
  },
  notifications: {
    id: "notifications",
    gate: everyone,
    defaultSpan: "s4",
    category: "you",
  },
  summary: {
    id: "summary",
    gate: holds(Perm.runsView),
    defaultSpan: "s8",
    category: "usage",
    options: { period: true, agent: true, person: true },
    seeAll: ROUTES.RUNS,
  },
  platform: {
    id: "platform",
    gate: adminOnly,
    defaultSpan: "s4",
    category: "system",
    // The people behind the counts. It pointed at `/admin`, which rendered
    // these same figures a second time and now redirects here anyway (#922).
    seeAll: ROUTES.ADMIN_USERS,
  },
  "background-jobs": {
    id: "background-jobs",
    gate: adminOnly,
    defaultSpan: "s8",
    category: "system",
    seeAll: `${ROUTES.ADMIN_SYSTEM}#jobs`,
  },
  health: {
    id: "health",
    gate: adminOnly,
    defaultSpan: "s4",
    category: "system",
    seeAll: ROUTES.ADMIN_SYSTEM,
  },
  "top-orgs": {
    id: "top-orgs",
    gate: adminOnly,
    defaultSpan: "s8",
    category: "system",
    // The whole tenant list, which is what "see all" means on a card showing
    // the largest few.
    seeAll: ROUTES.ADMIN_ORGANIZATIONS,
  },
  // No seeAll: the deployment-wide ratings page left with the admin overhaul -
  // ratings are read where the runs are, on the Activity page, per org.
  "platform-ratings": {
    id: "platform-ratings",
    gate: adminOnly,
    defaultSpan: "s4",
    category: "system",
    options: { period: true },
  },
  runs: {
    id: "runs",
    gate: holds(Perm.runsView),
    defaultSpan: "s8",
    category: "usage",
    options: { period: true, agent: true, person: true, styles: ["area", "bars"] },
    seeAll: ROUTES.RUNS,
  },
  outcomes: {
    id: "outcomes",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true, agent: true, person: true },
    seeAll: ROUTES.RUNS,
  },
  surfaces: {
    id: "surfaces",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true, agent: true, person: true, styles: ["bars", "donut"] },
    seeAll: ROUTES.RUNS,
  },
  agents: {
    id: "agents",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true, person: true, styles: ["donut", "bars"] },
    seeAll: ROUTES.AGENTS,
  },
  latency: {
    id: "latency",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true, agent: true, person: true },
  },
  // One figure and the roster it is a share of - a narrow card, not a
  // two-thirds one, which is the width it was and the reason it sat beside
  // latency with an empty half.
  "active-users": {
    id: "active-users",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "people",
    options: { period: true, agent: true },
    seeAll: ROUTES.RUNS,
  },
  // The only card that answers with names. Same gate as the count it sits
  // under, which means builder and operator see it too - the card says so
  // rather than the layouts quietly withholding it from some of them.
  "top-people": {
    id: "top-people",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "people",
    options: { period: true, agent: true },
    seeAll: ROUTES.RUNS,
  },
  spend: {
    id: "spend",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true, agent: true, person: true },
    seeAll: ROUTES.RUNS,
  },
  // Call minutes by agent, and the month against the organization's limit (#54).
  // What `GET /voice/usage` asks, and nothing more.
  "phone-calls": {
    id: "phone-calls",
    gate: everyone,
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.SETTINGS_NOTIFICATIONS,
  },
  "voice-minutes": {
    id: "voice-minutes",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true },
    seeAll: runsHref({ filters: { modality: "voice" } }),
  },
  "model-mix": {
    id: "model-mix",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
    options: { period: true, agent: true, person: true, styles: ["bars", "donut"] },
    seeAll: ROUTES.RUNS,
  },
  "version-compare": {
    id: "version-compare",
    gate: holds(Perm.runsView),
    defaultSpan: "s6",
    category: "quality",
    options: { period: true },
    seeAll: ROUTES.AGENTS,
  },
  approvals: {
    id: "approvals",
    gate: holds(Perm.approvalsDecide),
    defaultSpan: "s4",
    category: "quality",
    // The queue, not the run history. "See all" on a card counting what is
    // waiting used to open Activity on Runs, where nothing can be decided -
    // the same wrong destination the approval alert had, for the same reason:
    // there was no URL for the tab until #934.
    seeAll: runsHref({ tab: "approvals" }),
  },
  "recent-failures": {
    id: "recent-failures",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
    seeAll: ROUTES.RUNS,
  },
  // No seeAll here: the page worth reaching from the headroom card is the
  // organization's settings, whose path carries an id this catalog has no
  // access to, so the widget computes its own.
  "budget-headroom": {
    id: "budget-headroom",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
  },
  "department-spend": {
    id: "department-spend",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "usage",
  },
  "mcp-health": {
    id: "mcp-health",
    gate: holds(Perm.mcpManage),
    defaultSpan: "s4",
    category: "automation",
    seeAll: ROUTES.MCP_SERVERS,
  },
  "knowledge-freshness": {
    id: "knowledge-freshness",
    gate: holds(Perm.collectionsView),
    defaultSpan: "s6",
    category: "data",
    seeAll: ROUTES.RAG,
  },
  // The agents with answers rated down, failed runs or a failing suite, gated on
  // what `GET /stats/attention` asks: it counts over everybody's runs.
  "needs-attention": {
    id: "needs-attention",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
  },
  // `runs:view`, as `GET /improvements` asks: a session is read from its agent's runs.
  "improvements-waiting": {
    id: "improvements-waiting",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
  },
  "github-skills": {
    id: "github-skills",
    gate: holds(Perm.skillsView),
    defaultSpan: "s4",
    category: "quality",
    seeAll: ROUTES.SKILLS,
  },
  // `runs:view`, not `collections:view`: a topic is made of people's questions,
  // which `GET /knowledge-gaps` shows only to a member who reads every run.
  "knowledge-gaps": {
    id: "knowledge-gaps",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
    seeAll: ROUTES.RAG,
  },
  members: {
    id: "members",
    gate: holds(Perm.membersManage),
    defaultSpan: "s4",
    category: "people",
    options: { styles: ["meter", "bars"] },
    seeAll: ROUTES.ORGS,
  },
  // `members:view`, what `GET /presence` asks: whoever may see a colleague's
  // face may see whether they can be reached (#3902).
  reachable: {
    id: "reachable",
    gate: holds(Perm.membersView),
    defaultSpan: "s12",
    category: "people",
  },
  "org-ratings": {
    id: "org-ratings",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
    options: { period: true },
  },
  "department-quality": {
    id: "department-quality",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
    seeAll: ROUTES.GROUPS,
    options: { period: true },
  },
  "my-agents": {
    id: "my-agents",
    gate: holds(Perm.agentsView),
    defaultSpan: "s6",
    category: "you",
    options: { period: true },
    seeAll: ROUTES.AGENTS,
  },
  conversations: {
    id: "conversations",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.CHAT,
  },
  // The reader's rooms with what is new in them (#3902). `GET /rooms` asks for
  // nothing beyond being in the organization, and a room is read by its members.
  rooms: {
    id: "rooms",
    gate: everyone,
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.ROOM,
  },
  // The person's briefing (#2301): what their watches found and the nightly look
  // proposed - their own, so anybody who may talk to an agent may see it.
  suggestions: {
    id: "suggestions",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.INBOX,
  },
  "my-waiting": {
    id: "my-waiting",
    gate: everyone,
    defaultSpan: "s8",
    category: "you",
    seeAll: ROUTES.INBOX,
  },
  "my-day": {
    id: "my-day",
    gate: (can) => can(Perm.tablesView) || can(Perm.agentsView),
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.ROUTINES,
  },
  "my-work": {
    id: "my-work",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s4",
    category: "you",
    seeAll: ROUTES.WORK,
  },
  "my-summary": {
    id: "my-summary",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s8",
    category: "you",
    options: { period: true },
  },
  "my-activity": {
    id: "my-activity",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s8",
    category: "you",
    options: { period: true },
  },
  "my-top-agents": {
    id: "my-top-agents",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s4",
    category: "you",
    options: { period: true },
    seeAll: ROUTES.AGENTS,
  },
  "my-quality": {
    id: "my-quality",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s4",
    category: "you",
    options: { period: true },
  },
  // The pages agents published that the caller may open, newest first. What
  // `GET /apps` itself asks, and nothing more.
  artifacts: {
    id: "artifacts",
    gate: holds(Perm.artifactsView),
    defaultSpan: "s6",
    category: "data",
    seeAll: ROUTES.ARTIFACTS,
  },
  // The datasets an eval would run over, gated on the permission `GET /datasets`
  // itself asks.
  datasets: {
    id: "datasets",
    gate: holds(Perm.datasetsView),
    defaultSpan: "s4",
    category: "quality",
    seeAll: ROUTES.DATASETS,
  },
  // Eval results waiting for a verdict, gated on what `GET /datasets/review-queue`
  // asks; the queue itself only holds datasets the reader may see. Its "See all"
  // is the Review tab of the dataset holding the most, which the card works out.
  "review-queue": {
    id: "review-queue",
    gate: holds(Perm.datasetsView),
    defaultSpan: "s4",
    category: "quality",
  },
  // The latest eval runs, gated on what `GET /eval-runs/recent` asks; the list
  // holds only runs over agents and datasets the reader may see.
  "eval-runs": {
    id: "eval-runs",
    gate: holds(Perm.runsView),
    defaultSpan: "s6",
    category: "quality",
    seeAll: ROUTES.EVALS,
  },
  // The organization's eval suites by how they last came out, gated on what
  // `GET /eval-suites` asks; it lists suites only on agents the reader may see.
  "eval-suites": {
    id: "eval-suites",
    gate: holds(Perm.runsView),
    defaultSpan: "s4",
    category: "quality",
  },
  // What the authoring assistant suggested and nobody decided, gated on what
  // `GET /authoring/waiting` asks; it lists only agents the reader may edit.
  "authoring-suggestions": {
    id: "authoring-suggestions",
    gate: holds(Perm.agentsEdit),
    defaultSpan: "s4",
    category: "quality",
  },
  // The reader's projects, most recently changed first - what `GET /projects`
  // itself asks, and nothing more.
  projects: {
    id: "projects",
    gate: holds(Perm.projectsView),
    defaultSpan: "s6",
    category: "you",
    seeAll: ROUTES.PROJECTS,
  },
  // The drawings agents made for the caller (#2171). Gated on running agents, the
  // one thing that makes a drawing: `GET /visuals` lists only the caller's own.
  "recent-visuals": {
    id: "recent-visuals",
    gate: holds(Perm.agentsRun),
    defaultSpan: "s12",
    category: "you",
  },
  "shared-with-you": {
    id: "shared-with-you",
    gate: holds(Perm.agentsView),
    defaultSpan: "s4",
    category: "you",
  },
  // The sandbox cards are read-only views of a host, so they gate on
  // `connections:view` - the watch-a-connection scope that reads its sessions
  // and ceilings without the manage authority that points a host somewhere or
  // attaches its credential. That is why an operator, who holds the read and not
  // the write, sees these.
  "sandbox-capacity": {
    id: "sandbox-capacity",
    gate: holds(Perm.connectionsView),
    defaultSpan: "s4",
    category: "system",
    seeAll: ROUTES.SANDBOXES,
  },
  "sandbox-sessions": {
    id: "sandbox-sessions",
    gate: holds(Perm.connectionsView),
    defaultSpan: "s12",
    category: "system",
    seeAll: ROUTES.SANDBOXES,
  },
  "sandbox-policy": {
    id: "sandbox-policy",
    gate: holds(Perm.connectionsView),
    defaultSpan: "s4",
    category: "system",
    seeAll: ROUTES.SANDBOXES,
  },
};

export const WIDGET_IDS = Object.keys(WIDGETS) as WidgetId[];
