import { ROUTES } from "@/lib/constants";
import { Perm, type Permission } from "@/types/permissions";
import type { WidgetId } from "./registry";

/** What a card's content looks like, for its skeleton and its empty outline. */
export type CardShape = "list" | "rank" | "table" | "split" | "bars" | "heat" | "thumb";

/** An address, or how to make one for the organization the reader is in. */
type StepHref = string | ((orgId: string) => string);

export interface EmptyCard {
  /** The outline drawn above the sentence. Absent where empty is the good news. */
  shape?: CardShape;
  /** Where the card's one action leads. Its label is `widgets.<id>.empty.action`. */
  action?: { href: StepHref; permission?: Permission };
}

const list = (href?: StepHref, permission?: Permission): EmptyCard => ({
  shape: "list",
  action: href ? { href, permission } : undefined,
});
const shaped = (shape: CardShape, href?: StepHref, permission?: Permission): EmptyCard => ({
  ...list(href, permission),
  shape,
});
const GOOD_NEWS: EmptyCard = {};

/**
 * What every card shows before it has anything to show, and the next step it
 * offers. The words live in `dashboard.widgets.<id>.empty`; a step the reader
 * may not take is left out, and the sentence stands alone.
 */
export const EMPTY_CARDS: Record<WidgetId, EmptyCard> = {
  "my-waiting": GOOD_NEWS,
  "my-day": list(),
  "my-work": list(ROUTES.CHAT, Perm.agentsRun),
  conversations: list(ROUTES.CHAT, Perm.agentsRun),
  "my-top-agents": list(ROUTES.AGENTS, Perm.agentsRun),
  "background-tasks": GOOD_NEWS,
  rooms: list(ROUTES.ROOM, Perm.roomsCreate),
  suggestions: GOOD_NEWS,
  notifications: GOOD_NEWS,
  "phone-calls": list(ROUTES.CHANNELS, Perm.channelsManage),
  projects: list(ROUTES.PROJECTS, Perm.projectsCreate),
  "my-agents": list(ROUTES.AGENTS, Perm.agentsCreate),
  "my-summary": shaped("bars", ROUTES.CHAT, Perm.agentsRun),
  "my-quality": shaped("split"),
  "my-activity": shaped("bars"),
  "shared-with-you": list(),
  "recent-visuals": shaped("thumb"),
  summary: shaped("bars"),
  outcomes: shaped("split"),
  runs: shaped("bars"),
  agents: shaped("rank", ROUTES.AGENTS, Perm.agentsCreate),
  spend: shaped("rank", ROUTES.ORG_SETTINGS, Perm.budgetsManage),
  "budget-headroom": list(ROUTES.ORG_SETTINGS, Perm.budgetsManage),
  "department-spend": shaped("rank", ROUTES.GROUPS, Perm.membersManage),
  "model-mix": shaped("rank", ROUTES.VAULT, Perm.modelsManage),
  "activity-rhythm": shaped("heat"),
  surfaces: shaped("rank"),
  latency: shaped("rank"),
  "voice-minutes": shaped("rank", ROUTES.AGENTS, Perm.agentsEdit),
  approvals: GOOD_NEWS,
  "recent-failures": GOOD_NEWS,
  "needs-attention": GOOD_NEWS,
  "improvements-waiting": GOOD_NEWS,
  "authoring-suggestions": GOOD_NEWS,
  "knowledge-gaps": GOOD_NEWS,
  "org-ratings": shaped("split"),
  "department-quality": shaped("rank"),
  "review-queue": GOOD_NEWS,
  "version-compare": shaped("table"),
  "eval-runs": list(ROUTES.EVALS, Perm.datasetsRun),
  "eval-suites": list(ROUTES.EVALS, Perm.datasetsRun),
  datasets: list(ROUTES.DATASETS, Perm.datasetsCreate),
  "github-skills": list(ROUTES.SKILLS, Perm.skillsCreate),
  workflows: shaped("table", ROUTES.WORKFLOWS, Perm.workflowsCreate),
  routines: list(ROUTES.ROUTINES, Perm.agentsRun),
  "workflow-logs": shaped("table"),
  "approval-outcomes": shaped("split"),
  "event-sources": list(ROUTES.EVENT_SOURCES, Perm.eventSourcesCreate),
  channels: list(ROUTES.CHANNELS, Perm.channelsManage),
  "mcp-health": list(ROUTES.MCP_SERVERS, Perm.mcpManage),
  artifacts: shaped("thumb", ROUTES.ARTIFACTS, Perm.artifactsCreate),
  tables: shaped("thumb", ROUTES.TABLES, Perm.tablesCreate),
  knowledge: list(ROUTES.RAG, Perm.collectionsCreate),
  "knowledge-freshness": list(ROUTES.RAG, Perm.collectionsEdit),
  "top-people": list(ROUTES.ORGS, Perm.membersManage),
  "active-users": shaped("bars"),
  members: shaped("rank", ROUTES.ORGS, Perm.membersManage),
  reachable: list(ROUTES.ORGS, Perm.membersManage),
  "background-jobs": shaped("bars"),
  health: list(),
  "top-orgs": shaped("table", ROUTES.ORGS_CREATE),
  platform: list(),
  "platform-ratings": shaped("split"),
  "sandbox-capacity": list(ROUTES.SANDBOXES, Perm.connectionsManage),
  "sandbox-policy": list(ROUTES.SANDBOXES, Perm.connectionsManage),
  "sandbox-sessions": GOOD_NEWS,
};
