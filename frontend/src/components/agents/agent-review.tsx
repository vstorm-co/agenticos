"use client";

import { useTranslations } from "next-intl";

import { type FindingAction, UsageCard } from "@/components/housekeeping";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import type { BoundResource } from "@/lib/agent-unbind";
import {
  archivedBindingsOf,
  stillApplies,
  type HousekeepingFinding,
  type HousekeepingResourceType,
} from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { Agent } from "@/types/agents";

const AGENT_TYPES = ["agent"] as const satisfies readonly HousekeepingResourceType[];
const NO_TYPES: readonly HousekeepingResourceType[] = [];

type ReviewedAgent = Pick<Agent, "id" | "status" | "current_version_id" | "owner_user_id">;

/**
 * The agent's own suggestion that still fits it, other than a cheaper model, which
 * `ExpensiveModelNotice` reviews with its own actions. Asked only for a reader who
 * may edit the agent.
 */
export function useAgentFinding(
  agent: ReviewedAgent | undefined,
  enabled: boolean,
): HousekeepingFinding | undefined {
  const { findings } = useHousekeepingFindings(enabled ? AGENT_TYPES : NO_TYPES);
  if (agent === undefined) return undefined;
  // An agent is never paused, only archived.
  return findings.find(
    (finding) =>
      finding.resource_id === agent.id &&
      finding.rule !== "agent_expensive_model" &&
      stillApplies(finding, {
        active: true,
        archived: agent.status === "archived",
        published: agent.current_version_id !== null,
      }),
  );
}

interface AgentReviewProps {
  agent: ReviewedAgent;
  finding: HousekeepingFinding;
  onArchive: () => void;
  onDelete: () => void;
  onRemove: (resource: BoundResource) => void;
}

/** The agent's suggestion in the Usage card, with the Review menu its page can act on. */
export function AgentReview({ agent, finding, onArchive, onDelete, onRemove }: AgentReviewProps) {
  const t = useTranslations("housekeeping.actions");
  const me = useAuthStore((state) => state.user?.id);
  const deletes =
    finding.reason_key === "archived_long" ||
    (finding.reason_key === "never_published" && agent.owner_user_id === me);
  const actions: FindingAction[] =
    finding.reason_key === "archived_bindings"
      ? archivedBindingsOf(finding).map((resource) => ({
          key: `unbind-${resource.id}`,
          label: t("removeFromAgent", { name: resource.name }),
          onSelect: () => onRemove(resource),
        }))
      : deletes
        ? [{ key: "delete", label: t("delete"), destructive: true, onSelect: onDelete }]
        : [{ key: "archive", label: t("archive"), onSelect: onArchive }];
  return <UsageCard resourceType="agent" resourceId={agent.id} review={{ finding, actions }} />;
}
