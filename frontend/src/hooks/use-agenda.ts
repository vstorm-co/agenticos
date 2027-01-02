"use client";

import { useQuery } from "@tanstack/react-query";

import { useTenantId } from "@/hooks/use-organizations";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { CalendarLayerRead } from "@/types/tables";

/** The person's open tasks and the agent work scheduled for them, each read with their own access. */
interface Agenda {
  tasks: CalendarLayerRead;
  runs: CalendarLayerRead;
}

const DAY_MS = 86_400_000;
/** The longest range one read answers. */
const DAYS = 7;

/** From the start of the reader's own today; null until their clock is known. */
export function useAgenda(now: Date | null, enabled: boolean) {
  const tenant = useTenantId();
  const from = now && new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return useQuery({
    queryKey: qk.agenda(tenant, from?.toISOString() ?? null),
    queryFn: ({ signal }) =>
      apiClient.get<Agenda>("/me/agenda", {
        signal,
        params: {
          from: from!.toISOString(),
          to: new Date(from!.getTime() + DAYS * DAY_MS).toISOString(),
        },
      }),
    enabled: enabled && !!tenant && from !== null,
    staleTime: 60_000,
  });
}
