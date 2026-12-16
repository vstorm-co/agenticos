"use client";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { choosableForOthers } from "@/lib/model-profiles";
import type { Agent } from "@/types/agents";
import type { ModelProfile } from "@/types/providers";
import { serverFallbackOrg, useOrganizationList } from "./use-organizations";
import {
  chatControlScope,
  DEFAULT_CHAT_CONTROLS,
  useChatControlsStore,
} from "@/stores/chat-controls-store";

/** The `code` of the error frame the server refuses a locked `ask_all` with. */
export const ASK_ALL_NEEDS_CONFIGURATION = "ASK_ALL_NEEDS_CONFIGURATION";
/** The run waiting reason the backend stores when an ask-all owner lost configuration access. */
export const ASK_ALL_OWNER_LOST_CONFIGURATION = "ask_all_owner_lost_configuration";

/**
 * Whether asking about every tool is closed to this person on this agent: it hides
 * tool calls, which every card would name, and they may not view its configuration.
 */
export function locksAskAll(
  agent: Pick<Agent, "hides_tool_calls" | "can_view_configuration"> | undefined,
): boolean {
  return agent?.hides_tool_calls === true && agent.can_view_configuration !== true;
}

export function useSavedChatControls(mayWaive?: boolean, askAllLocked = false) {
  const user = useAuthStore((s) => s.user?.id);
  const org = useOrgStore((s) => s.activeOrgId);
  const scope = chatControlScope(user, org);
  const prefs = useChatControlsStore((s) => s.byScope[scope] ?? DEFAULT_CHAT_CONTROLS);
  const update = useChatControlsStore((s) => s.update);
  return {
    ...prefs,
    // Older browsers saved "approve_all" for optional prompts only. Only
    // restore full consent after the person selected the new mode.
    approvalMode:
      (prefs.approvalMode === "ask_all" && !askAllLocked) ||
      (prefs.approvalMode === "approve_everything" && mayWaive !== false)
        ? prefs.approvalMode
        : ("follow_agent" as const),
    update: (patch: Parameters<typeof update>[1]) => update(scope, patch),
  };
}

/** Resolve the same model for the composer and the context gauge. */
export function useChatModelOverride(
  agent: Pick<Agent, "is_starter" | "setup_required" | "published_model"> | undefined,
  canChangeModel: boolean,
  savedProfileId: string | null,
  profiles: readonly Pick<
    ModelProfile,
    "id" | "chat_capable" | "missing_key" | "signs_in" | "fallback_profile_ids"
  >[],
): string | null {
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { data: organizations = [] } = useOrganizationList();
  const org = activeOrgId
    ? organizations.find((entry) => entry.id === activeOrgId)
    : serverFallbackOrg(organizations);
  if (canChangeModel) return savedProfileId;
  if (agent?.published_model) return null;
  const policy = org?.member_setup;
  if (agent?.is_starter && agent.setup_required && policy?.hide_models) {
    const profile = profiles.find((entry) => entry.id === policy.default_model_profile_id);
    if (profile && choosableForOthers(profile, profiles)) return profile.id;
  }
  return savedProfileId;
}
