"use client";

import { useEffect, useRef } from "react";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useTranslations } from "next-intl";
import { routineAccessApi, type RoutineAccessUpdate } from "@/lib/routine-access-api";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";

/** A save refused because the routine, its sources or its tools changed since the read. */
export function isStaleReview(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409;
}

function sessionOwner(): string | null {
  const auth = useAuthStore.getState();
  return auth.sessionOwnerId ?? auth.user?.id ?? null;
}

interface AccessWrite {
  update: RoutineAccessUpdate;
  key: ReturnType<typeof qk.triggers.access>;
  ownerId: string | null;
  orgId: string | null;
  generation: number;
}

/**
 * A routine's access review: its sources and a setting for each tool.
 *
 * Read again on every opening rather than from the console's cache: publishing,
 * a rollback, an edited skill or a reconnected account all change what the
 * routine reaches - more writers than any one invalidation list keeps up with.
 */
export function useRoutineAccess(agentId: string, triggerId: string) {
  const client = useQueryClient();
  const t = useTranslations("errors");
  const ownerId = useAuthStore((state) => state.sessionOwnerId ?? state.user?.id ?? null);
  const orgId = useOrgStore((state) => state.activeOrgId);
  const scope = useRef({ active: false, generation: 0 });
  useEffect(() => {
    const lifetime = scope.current;
    lifetime.active = true;
    const cancel = () => {
      lifetime.generation += 1;
    };
    const leaveAccount = useAuthStore.subscribe((next, previous) => {
      if (
        next.sessionOwnerId !== previous.sessionOwnerId ||
        next.user?.id !== previous.user?.id ||
        next.isAuthenticated !== previous.isAuthenticated
      )
        cancel();
    });
    const leaveOrganization = useOrgStore.subscribe((next, previous) => {
      if (next.activeOrgId !== previous.activeOrgId) cancel();
    });
    return () => {
      lifetime.active = false;
      cancel();
      leaveAccount();
      leaveOrganization();
    };
  }, [agentId, triggerId]);
  const current = (write: AccessWrite) =>
    scope.current.active &&
    scope.current.generation === write.generation &&
    sessionOwner() === write.ownerId &&
    useOrgStore.getState().activeOrgId === write.orgId;
  const key = qk.triggers.access(ownerId, orgId, agentId, triggerId);
  const query = useQuery({
    queryKey: key,
    queryFn: () => routineAccessApi.get(agentId, triggerId),
    enabled: ownerId !== null,
    staleTime: 0,
  });
  const mutation = useMutation({
    mutationFn: async (write: AccessWrite) => {
      // A save started for one session must not be sent as another.
      if (write.ownerId === null || !current(write)) {
        throw new Error(t("sessionExpired"));
      }
      return routineAccessApi.replace(agentId, triggerId, write.update);
    },
    onSuccess: (data, write) => {
      // A late answer is not cached for whoever signed in meanwhile.
      if (!current(write)) return;
      client.setQueryData(write.key, data);
      // The routine lists and their readiness both sit under this prefix.
      void client.invalidateQueries({ queryKey: qk.triggers.all() });
    },
    onError: (error, write) => {
      if (!current(write)) return;
      // A stale review is explained in the dialog, beside the refreshed one.
      if (!isStaleReview(error)) toast.error(getErrorMessage(error, t));
      void client.invalidateQueries({ queryKey: write.key });
    },
  });
  const save = {
    isPending: mutation.isPending,
    error: mutation.error,
    mutateAsync: async (update: RoutineAccessUpdate) => {
      const write = { update, key, ownerId, orgId, generation: scope.current.generation };
      const saved = await mutation.mutateAsync(write);
      // The dialog may enable a routine next: never continue in a newer context.
      if (!current(write)) throw new Error(t("sessionExpired"));
      return saved;
    },
  };
  return { ...query, save };
}

/**
 * Whether a routine's stored review no longer admits its next run - after an edit
 * to its prompt, who it runs as or where it delivers. Asked only of its creator,
 * the one caller the review answers.
 *
 * A failed check answers false: the edit itself is saved, and the routine's
 * readiness blockers say the same thing on its row.
 */
export function useRoutineAccessCheck() {
  const client = useQueryClient();
  return async (agentId: string, triggerId: string): Promise<boolean> => {
    try {
      const review = await client.fetchQuery({
        queryKey: qk.triggers.access(
          sessionOwner(),
          useOrgStore.getState().activeOrgId,
          agentId,
          triggerId,
        ),
        queryFn: () => routineAccessApi.get(agentId, triggerId),
        staleTime: 0,
      });
      return !review.current;
    } catch {
      return false;
    }
  };
}
