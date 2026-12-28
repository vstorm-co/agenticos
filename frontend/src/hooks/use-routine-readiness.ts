"use client";

import { useQueries, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  listedBlockers,
  READINESS_BATCH,
  routineReadinessApi,
  type RoutineBlocker,
  type TriggerReadiness,
} from "@/lib/routine-readiness-api";
import type { Trigger } from "@/types/triggers";

const FRESH_FOR = 30_000;

/** How many seconds a read waits, a second at a time, behind another one of this person's. */
const WAITS = 20;

function waitsItsTurn(failures: number, error: Error): boolean {
  return error instanceof ApiError && error.status === 429 ? failures < WAITS : failures < 1;
}

/** Answers another screen's read gave in the last `FRESH_FOR`, by routine. */
function answeredElsewhere(client: QueryClient): Map<string, RoutineBlocker[]> {
  const found = new Map<string, RoutineBlocker[]>();
  const since = Date.now() - FRESH_FOR;
  for (const query of client.getQueryCache().findAll({ queryKey: qk.triggers.readinessAll() })) {
    const data = query.state.data as { items: TriggerReadiness[] } | undefined;
    if (!data || query.state.isInvalidated || query.state.dataUpdatedAt < since) continue;
    for (const item of data.items) found.set(item.trigger_id, item.blockers);
  }
  return found;
}

/**
 * What would stop each routine's next activation, read once for a whole screen.
 * Beside the listing rather than inside it: the server answers with the checks a
 * fire makes, which cost more than a listing should. Until it answers, or when it
 * cannot, known listing blockers remain beside an explicit unknown state. Writes refresh
 * it through `qk.triggers.all()`; runs, agents and memberships through
 * `qk.triggers.readinessAll()`.
 */
export function useRoutinesReadiness(triggers: Trigger[]): (trigger: Trigger) => RoutineBlocker[] {
  const client = useQueryClient();
  const ids = triggers.map((trigger) => trigger.id).sort();
  const batches: string[][] = [];
  for (let start = 0; start < ids.length; start += READINESS_BATCH) {
    batches.push(ids.slice(start, start + READINESS_BATCH));
  }
  const answers = useQueries({
    queries: batches.map((batch) => ({
      queryKey: qk.triggers.readiness(batch),
      queryFn: () => routineReadinessApi.list(batch),
      staleTime: FRESH_FOR,
      // The server reads one screen per person at a time, so switching views or
      // pages while a read runs is refused until it ends.
      retry: waitsItsTurn,
      retryDelay: 1000,
    })),
  });
  const known = new Map<string, RoutineBlocker[]>();
  const unavailable = new Set<string>();
  const waiting = new Set<string>();
  for (const [index, answer] of answers.entries()) {
    const batch = batches[index] ?? [];
    if (answer.isPending) for (const id of batch) waiting.add(id);
    if (answer.isError) {
      for (const id of batch) unavailable.add(id);
      continue;
    }
    for (const item of answer.data?.items ?? []) known.set(item.trigger_id, item.blockers);
    if (answer.isSuccess) {
      for (const id of batch) if (!known.has(id)) unavailable.add(id);
    }
  }
  // Until its own read answers, a routine another screen read moments ago keeps that answer.
  const elsewhere = waiting.size > 0 ? answeredElsewhere(client) : new Map<string, never>();
  return (trigger: Trigger): RoutineBlocker[] =>
    known.get(trigger.id) ??
    (waiting.has(trigger.id) ? elsewhere.get(trigger.id) : undefined) ?? [
      ...listedBlockers(trigger),
      {
        code: unavailable.has(trigger.id) ? "readiness_unavailable" : "readiness_checking",
        severity: "unknown",
        run_id: null,
        count: null,
      },
    ];
}

export function useRetryRoutineReadiness(): () => Promise<void> {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: qk.triggers.readinessAll() });
}
