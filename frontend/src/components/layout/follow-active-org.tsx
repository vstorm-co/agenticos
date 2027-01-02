"use client";

import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { resetTenantState, useOrgStore } from "@/stores";

/**
 * Keeps a small window of the desktop app in the organization its console is in.
 *
 * The console chooses one, and these windows are built before it has: without this
 * they ask for everything as nobody in particular, and quick ask never connects. They
 * have no switcher of their own either, so a switch in the console is theirs too.
 */
export function FollowActiveOrg() {
  const queryClient = useQueryClient();
  useEffect(() => {
    const { name } = useOrgStore.persist.getOptions();
    const follow = async (event: StorageEvent) => {
      if (event.key !== name) return;
      const before = useOrgStore.getState().activeOrgId;
      await useOrgStore.persist.rehydrate();
      if (useOrgStore.getState().activeOrgId === before) return;
      if (before) resetTenantState();
      await queryClient.resetQueries();
    };
    const onStorage = (event: StorageEvent) => void follow(event);
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [queryClient]);
  return null;
}
