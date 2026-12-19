"use client";

import { useQueries, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { fetchMyPresence, type PersonPresence } from "@/lib/presence-api";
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
    queryFn: () => (userId === subjectId ? fetchMyPresence() : loadPresence(userId)),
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

/** Several people's presence, with whether it is still being asked for or could not be. */
export interface PeoplePresenceRead {
  presence: Map<string, PersonPresence>;
  pending: boolean;
  failed: boolean;
  /** Ask again for whoever could not be read. */
  retry: () => void;
}

/** `usePeoplePresence` for a view that draws its own loading and failure, such as a card. */
export function usePeoplePresenceRead(userIds: string[]): PeoplePresenceRead {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return useQueries({
    queries: userIds.map((userId) => presenceQuery(organizationId, subjectId, userId)),
    combine: (results) => ({
      presence: byPerson(results),
      pending: results.some((result) => result.isPending),
      failed: results.some((result) => result.isError),
      retry: () => {
        for (const result of results) if (result.isError) void result.refetch();
      },
    }),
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
