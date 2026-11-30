"use client";

import { useMemo } from "react";

import { specText } from "@/components/agents/version-history";
import { useAgent, useAgentVersion } from "@/hooks";
import { useAgentCard } from "@/hooks/use-agent-card";
import type { EvalRunRequest } from "@/types/eval-runs";

/**
 * What a run tests: the draft against what is live, what is live alone, or the
 * draft alone - the only choice an agent nobody published has.
 */
export type EvalTarget = "compare" | "version" | "draft";

export const TARGET_REQUEST: Record<
  EvalTarget,
  Pick<EvalRunRequest, "candidate" | "paired_baseline">
> = {
  compare: { candidate: "draft", paired_baseline: true },
  version: { candidate: "version", paired_baseline: false },
  draft: { candidate: "draft", paired_baseline: false },
};

/**
 * The agent a run would test, read for the choices the dialog offers: which
 * version is live, whether the draft differs from it, and whether the caller
 * may run the draft at all - the editors' work in progress.
 */
export function useEvalTarget(agentId: string | null) {
  const { data: card, isLoading: cardLoading, error: cardError } = useAgentCard(agentId);
  const canViewConfiguration = card?.can_view_configuration === true;
  const configurationId = canViewConfiguration ? agentId : null;
  const { agent, isLoading: agentLoading, error: agentError } = useAgent(configurationId);
  const {
    version,
    isLoading: versionLoading,
    error: versionError,
  } = useAgentVersion(configurationId, card?.current_version_id ?? null);
  const canRunDraft = canViewConfiguration && card?.can_edit === true;
  const draftDiffers = useMemo(
    () =>
      canViewConfiguration && agent && version
        ? specText(agent.draft_spec) !== specText(version.spec)
        : false,
    [canViewConfiguration, agent, version],
  );
  const currentVersion = card?.current_version ?? null;
  const targets: EvalTarget[] =
    card?.current_version_id === null
      ? canRunDraft
        ? ["draft"]
        : []
      : currentVersion === null
        ? []
        : canRunDraft
          ? ["compare", "version"]
          : ["version"];
  // The draft against what is live is the question a change asks; with nothing
  // changed there is nothing to compare, and what is live is what to measure.
  const preferred: EvalTarget | null = targets.includes("compare")
    ? draftDiffers
      ? "compare"
      : "version"
    : (targets[0] ?? null);
  const ready =
    card !== undefined &&
    (!canViewConfiguration ||
      (agent !== undefined && (card.current_version_id === null || version !== undefined)));
  return {
    canViewConfiguration,
    currentVersion,
    draftDiffers,
    targets,
    preferred: ready ? preferred : null,
    isLoading: Boolean(cardLoading || (canViewConfiguration && (agentLoading || versionLoading))),
    error: cardError ?? (canViewConfiguration ? (agentError ?? versionError) : null) ?? null,
  };
}
