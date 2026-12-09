"use client";

import { useQueries, useQuery, type UseQueryResult } from "@tanstack/react-query";

import type { PersonPresence } from "@/lib/presence-api";
import { loadPresence } from "@/lib/presence-batch";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

/**
 * How often a face on screen asks again. An arrival or a status change comes on
 * the console's socket at once, but going offline sends nothing - it is a
 * lifetime running out on the server - so only asking again notices it.
 */
export const PRESENCE_REFRESH_MS = 60_000;

function presenceQuery(organizationId: string | null, subjectId: string | null, userId: string) {
  return {
    queryKey: qk.presence.person(organizationId, userId, subjectId),
    queryFn: () => loadPresence(userId),
    enabled: organizationId !== null,
    refetchInterval: PRESENCE_REFRESH_MS,
  };
}

/**
 * One person's presence in the active organization, or null until it is known
 * and for somebody outside it. Faces asking in the same render share a request.
 */
export function usePresence(userId: string): PersonPresence | null {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return useQuery(presenceQuery(organizationId, subjectId, userId)).data ?? null;
}

function byPerson(results: UseQueryResult<PersonPresence | null>[]): Map<string, PersonPresence> {
  const known = new Map<string, PersonPresence>();
  for (const { data } of results) if (data) known.set(data.user_id, data);
  return known;
}

/** Several people's presence by id, for a list that orders them by it. */
export function usePeoplePresence(userIds: string[]): Map<string, PersonPresence> {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return useQueries({
    queries: userIds.map((userId) => presenceQuery(organizationId, subjectId, userId)),
    combine: byPerson,
  });
}

/**
 * The available people first, everybody else after them in the order they came:
 * whoever names somebody with `@` usually wants an answer now.
 */
export function reachableFirst<T>(
  items: T[],
  idOf: (item: T) => string,
  presence: Map<string, PersonPresence>,
): T[] {
  const available = (item: T) => presence.get(idOf(item))?.state === "available";
  return [...items.filter(available), ...items.filter((item) => !available(item))];
}
