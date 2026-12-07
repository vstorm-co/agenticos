"use client";

import { useAgents } from "@/hooks/use-agents";
import { useModelProviders } from "@/hooks/use-model-providers";

import { useAgentSelectionStore } from "@/stores/agent-selection-store";

/**
 * How many tokens the usage ring divides by, or `null` when it draws no share.
 *
 * The agent's listed window and a picked model's recorded length are both
 * ceilings. Long conversations compacts against the agent's window, so a ring
 * that ignores it stays near empty while the history is already being
 * summarised. The provider refuses a request past the model's own length, so
 * the model's window still wins when it is the tighter one. With no model
 * picked, the agent's window stands alone. A picked profile that recorded no
 * length draws no share: a percentage against an assumed window is a guess.
 */
export function contextWindowDenominator(
  agentWindow: number | null,
  profilePicked: boolean,
  profileWindow: number | null,
): number | null {
  if (profilePicked) {
    if (agentWindow !== null && profileWindow !== null) {
      return Math.min(agentWindow, profileWindow);
    }
    return profileWindow;
  }
  return agentWindow;
}

/**
 * How many tokens the model that will answer next accepts, or `null`.
 *
 * The denominator of the context gauge, and deliberately not stored with the
 * reading it divides: how much history there is survives a model change, what
 * share of a window that is does not. A history of 500,000 tokens is half of a
 * 1M-context model and 390% of a 128K one, and the second is a request the
 * provider refuses outright — so the figure has to move the moment somebody
 * switches, which it does because this is read from the current selection.
 */
export function useContextWindow(modelProfileId: string | null): number | null {
  const { profiles } = useModelProviders();
  const { agents } = useAgents({ includeArchived: true });
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const agentWindow =
    agents.find((agent) => agent.id === selectedAgentId)?.context_window_tokens ?? null;
  const profilePicked = modelProfileId !== null;
  const profileWindow = profilePicked
    ? (profiles.find((profile) => profile.id === modelProfileId)?.context_length ?? null)
    : null;
  return contextWindowDenominator(agentWindow, profilePicked, profileWindow);
}
