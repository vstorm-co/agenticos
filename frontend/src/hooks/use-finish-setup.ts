"use client";

import { useRef, useState } from "react";

import { useDeploymentSettings } from "@/hooks/use-deployment-settings";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { useStart } from "@/hooks/use-start";
import { apiClient } from "@/lib/api-client";
import { choosableForOthers } from "@/lib/model-profiles";
import type { Onboarding } from "@/lib/onboarding-api";
import { useAuthStore } from "@/stores";
import type { ModelProfile } from "@/types/providers";

export interface FinishedSetup {
  /** Who answers the first task, or null when no agent is there to ask. */
  agentId: string | null;
  /** An open sign-up was closed to invitations, which nobody was asked about. */
  closedSignup: boolean;
}

/**
 * Record the first run as finished, and make sure somebody can answer.
 *
 * Every stage is recorded, so leaving for the app - or anywhere else - never
 * starts setup again. An open sign-up becomes invitation-only: nobody was asked,
 * and an open door is the one default that is not safe to leave. A model the
 * whole organization may use publishes AgenticOS; a person's own subscription
 * becomes the model of their own chats.
 */
export function useFinishSetup(data: Onboarding) {
  const state = useStart();
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const deployment = useDeploymentSettings();
  const { profiles, loaded } = useModelProfiles();
  const saved = useSavedChatControls();
  const running = useRef<Promise<FinishedSetup> | null>(null);
  const [pending, setPending] = useState(false);
  const pendingScope = (name: string) =>
    data.scopes?.some((item) => item.scope === name && item.applicable && !item.completed) === true;

  const run = async (profile: ModelProfile | null): Promise<FinishedSetup> => {
    let closedSignup = false;
    if (pendingScope("deployment")) {
      if (deployment.settings?.signup_mode === "open") {
        await apiClient.patch("/admin/settings", { signup_mode: "invite_only" });
        closedSignup = true;
      }
      await state.saveScope.mutateAsync({ scope: "deployment", data: { completed: true } });
    }
    if (pendingScope("organization"))
      await state.saveScope.mutateAsync({ scope: "organization", data: { completed: true } });
    if (!data.completed) await state.save.mutateAsync({ completed: true });
    if (profile) saved.update({ modelProfileId: profile.id });
    const ready = data.agents.at(0);
    if (ready) return { agentId: ready.id, closedSignup };
    const shared =
      profile && choosableForOthers(profile, profiles)
        ? profile
        : profiles.find((entry) => choosableForOthers(entry, profiles));
    if (data.can_prepare && shared) {
      const { agent } = await state.prepare.mutateAsync(shared.id);
      return { agentId: agent.id, closedSignup };
    }
    return { agentId: data.setup_agent?.id ?? null, closedSignup };
  };

  return {
    /** What finishing reads has loaded. */
    ready: loaded && (!appAdmin || deployment.settings !== null),
    pending,
    /** Finish once; a failure may be tried again. */
    finish: (profile: ModelProfile | null): Promise<FinishedSetup> => {
      if (running.current === null) {
        setPending(true);
        running.current = run(profile)
          .catch((error: unknown) => {
            running.current = null;
            throw error;
          })
          .finally(() => setPending(false));
      }
      return running.current;
    },
  };
}
