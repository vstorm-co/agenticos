"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  clearMyStatus,
  setMyStatus,
  type PersonPresence,
  type StatusUpdate,
} from "@/lib/presence-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

/**
 * Who "me" is in the presence cache, and how to ask again what my face shows.
 *
 * The server announces a status change on the console's socket, but only where
 * Redis is configured, so each write also marks my own presence stale itself.
 */
function useMyPresence(userId: string) {
  const queryClient = useQueryClient();
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return {
    show: (shown: PersonPresence) =>
      queryClient.setQueryData(qk.presence.person(organizationId, userId, subjectId), shown),
    refresh: () =>
      queryClient.invalidateQueries({ queryKey: qk.presence.of(organizationId, userId) }),
  };
}

/** Set my Focus or Away in the active organization; `userId` is the signed-in person. */
export function useSetMyStatus(userId: string) {
  const mine = useMyPresence(userId);
  return useMutation({
    mutationFn: (update: StatusUpdate) => setMyStatus(update),
    onSuccess: mine.show,
    onSettled: mine.refresh,
  });
}

/** Clear my status in the active organization; `userId` is the signed-in person. */
export function useClearMyStatus(userId: string) {
  const mine = useMyPresence(userId);
  return useMutation({ mutationFn: clearMyStatus, onSettled: mine.refresh });
}
