"use client";

import { useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { qk } from "@/lib/query-keys";

import { apiClient } from "@/lib/api-client";
import { useAuthStore, useOrgStore } from "@/stores";
import type { User } from "@/types";
import type { WorkingHours } from "@/types/auth";

/** What every agent is told about the person (#2301), as the account keeps it. */
export interface AgentContext {
  job_title?: string | null;
  about?: string | null;
  time_zone?: string | null;
  working_hours?: WorkingHours | null;
}

/**
 * Save what agents know about the signed-in person, and keep the session's copy
 * of the account in step with the answer. Throws what the request threw, for the
 * caller to say.
 */
export function useSaveAgentContext(): (changes: AgentContext) => Promise<User> {
  const setUser = useAuthStore((state) => state.setUser);
  return useCallback(
    async (changes: AgentContext) => {
      const updated = await apiClient.patch<User>("/users/me", changes);
      setUser(updated);
      return updated;
    },
    [setUser],
  );
}

/**
 * Save the name teammates and agents see, keeping the session's copy of the
 * account in step. Throws what the request threw, for the caller to say.
 */
export function useSaveAccountName(): (fullName: string) => Promise<User> {
  const setUser = useAuthStore((state) => state.setUser);
  return useCallback(
    async (fullName: string) => {
      const updated = await apiClient.patch<User>("/users/me", { full_name: fullName });
      setUser(updated);
      return updated;
    },
    [setUser],
  );
}

/**
 * Leave the signed-in person out of the organization's nightly look, or let it
 * reach them again (#2301), keeping the session's copy of the account in step.
 */
export function useSaveProactiveOptOut(): (optOut: boolean) => Promise<User> {
  const setUser = useAuthStore((state) => state.setUser);
  return useCallback(
    async (optOut: boolean) => {
      const updated = await apiClient.patch<User>("/users/me", { proactive_opt_out: optOut });
      setUser(updated);
      return updated;
    },
    [setUser],
  );
}

/**
 * Let the signed-in person's calendar show them as in a meeting, or stop it
 * (#3902), keeping the session's copy of the account in step.
 */
export function useSaveCalendarPresence(): (on: boolean) => Promise<User> {
  const queryClient = useQueryClient();
  const setUser = useAuthStore((state) => state.setUser);
  return useCallback(
    async (on: boolean) => {
      const updated = await apiClient.patch<User>("/users/me", { calendar_presence: on });
      if (useAuthStore.getState().user?.id !== updated.id) return updated;
      setUser(updated);
      await queryClient.invalidateQueries({
        queryKey: qk.presence.of(useOrgStore.getState().activeOrgId, updated.id),
      });
      return updated;
    },
    [queryClient, setUser],
  );
}

/** Upload the account portrait through the shared authenticated transport. */
export function useUploadAccountAvatar(): (file: File) => Promise<void> {
  const setUser = useAuthStore((state) => state.setUser);
  const bumpAvatarVersion = useAuthStore((state) => state.bumpAvatarVersion);
  return useCallback(
    async (file: File) => {
      const updated = await apiClient.upload<User>("/users/me/avatar", file);
      setUser(updated);
      bumpAvatarVersion();
    },
    [setUser, bumpAvatarVersion],
  );
}
