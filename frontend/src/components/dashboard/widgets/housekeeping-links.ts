import { ROUTES } from "@/lib/constants";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";

export const TYPES: readonly HousekeepingResourceType[] = [
  "agent",
  "workflow",
  "routine",
  "watch",
  "knowledge_base",
  "skill",
  "skill_fork",
  "mcp_connection",
  "channel_bot",
  "api_key",
  "secret",
  "eval_suite",
  "model_profile",
  "member",
];

/**
 * The tab whose To review filter lists a type; models are reviewed in AI & services, and
 * members on the Housekeeping page itself.
 */
const TYPE_HREF: Record<Exclude<HousekeepingResourceType, "model_profile">, string> = {
  agent: `${ROUTES.AGENTS}?show=review`,
  workflow: `${ROUTES.WORKFLOWS}?show=review`,
  routine: `${ROUTES.ROUTINES}?show=review`,
  watch: `${ROUTES.ROUTINES}?show=review`,
  knowledge_base: `${ROUTES.RAG}?show=review`,
  skill: `${ROUTES.SKILLS}?show=review`,
  skill_fork: `${ROUTES.SKILLS}?show=review`,
  mcp_connection: `${ROUTES.MCP_SERVERS}?show=review`,
  channel_bot: `${ROUTES.CHANNELS}?show=review`,
  api_key: `${ROUTES.SETTINGS_API_KEYS}?show=review`,
  secret: `${ROUTES.VAULT}?show=review`,
  eval_suite: ROUTES.EVALS_SUITES,
  member: `${ROUTES.HOUSEKEEPING}?type=member`,
};

/** The organization's AI & services tab, where the models nothing uses are listed. */
function modelsHref(orgId: string | null): string {
  return orgId ? `${ROUTES.ORG_MEMBERS(orgId)}?tab=assistant` : ROUTES.ORGS;
}

/** The organization's Members tab, where a member is removed. */
export function membersHref(orgId: string | null): string {
  return orgId ? ROUTES.ORG_MEMBERS(orgId) : ROUTES.ORGS;
}

/** Where a type's suggestions are listed for review, in the organization `orgId`. */
export function typeHref(type: HousekeepingResourceType, orgId: string | null): string {
  return type === "model_profile" ? modelsHref(orgId) : TYPE_HREF[type];
}

/** Where one suggestion's resource is reviewed, in the organization `orgId`. */
export function resourceHref(finding: HousekeepingFinding, orgId: string | null): string {
  switch (finding.resource_type) {
    case "agent":
      return finding.rule === "agent_expensive_model"
        ? `${ROUTES.AGENT_DETAIL(finding.resource_id)}?focus=model`
        : ROUTES.AGENT_DETAIL(finding.resource_id);
    case "workflow":
      return ROUTES.WORKFLOW_DETAIL(finding.resource_id);
    case "routine":
      return `${ROUTES.ROUTINES}?routine=${finding.resource_id}`;
    case "watch":
      return `${ROUTES.ROUTINES}?watch=${finding.resource_id}`;
    case "knowledge_base":
      return ROUTES.RAG_DETAIL(finding.resource_id);
    case "skill":
      return `${ROUTES.SKILLS}?skill=${finding.resource_id}`;
    case "skill_fork":
      return `${ROUTES.SKILLS}?skill=${String(finding.params.skill_id)}`;
    case "mcp_connection":
      return typeof finding.params.server_key === "string"
        ? `${ROUTES.MCP_SERVERS}?server=${encodeURIComponent(finding.params.server_key)}`
        : `${ROUTES.MCP_SERVERS}?show=review`;
    case "channel_bot":
      return `${ROUTES.CHANNELS}?show=review`;
    case "api_key":
      return `${ROUTES.SETTINGS_API_KEYS}?show=review`;
    case "secret":
      return `${ROUTES.VAULT}?show=review`;
    case "eval_suite":
      return typeof finding.params.agent_id === "string"
        ? `${ROUTES.AGENT_DETAIL(finding.params.agent_id)}?tab=evals`
        : ROUTES.EVALS_SUITES;
    case "model_profile":
      return modelsHref(orgId);
    case "member":
      return membersHref(orgId);
  }
}

function saving(finding: HousekeepingFinding): number {
  return finding.estimated_monthly_usd === null ? 0 : Number(finding.estimated_monthly_usd);
}

/** The largest saving first, and the oldest first where amounts are hidden or equal. */
export function byPriority(findings: HousekeepingFinding[]): HousekeepingFinding[] {
  return [...findings].sort(
    (a, b) => saving(b) - saving(a) || a.first_seen_at.localeCompare(b.first_seen_at),
  );
}

/**
 * One suggestion per resource - a resource's suggestions are alternatives - in
 * `byPriority` order.
 */
export function topFindings(findings: HousekeepingFinding[], count: number): HousekeepingFinding[] {
  const best = new Map<string, HousekeepingFinding>();
  for (const finding of findings) {
    const key = `${finding.resource_type}:${finding.resource_id}`;
    const held = best.get(key);
    if (held === undefined || saving(finding) > saving(held)) best.set(key, finding);
  }
  return byPriority([...best.values()]).slice(0, count);
}
