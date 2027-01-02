"use client";

import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { useTenantGuard, useTenantId } from "@/hooks/use-organizations";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  createDurableTask,
  ensureTaskBoard,
  getDurableTask,
  listDurableTasks,
  listTaskBoards,
  updateDurableTask,
  type DurableTask,
  type TaskScope,
  type TaskStatus,
} from "@/lib/tasks-api";
import { useAuthStore } from "@/stores/auth-store";

const TASK_POLL_MS = 15_000;

export function useDurableTasks(tableId?: string, skip = 0) {
  const tenant = useTenantId();
  const guard = useTenantGuard();
  const user = useAuthStore((state) => state.user?.id);
  const scope = `${user ?? "-"}:${tenant ?? "-"}`;
  const client = useQueryClient();
  const errors = useTranslations("errors");
  const boards = useQuery({
    queryKey: qk.durableTasks.boards(scope),
    queryFn: ({ signal }) => listTaskBoards(signal),
    enabled: !!tenant && !!user,
  });
  const records = useQuery({
    queryKey: qk.durableTasks.records(scope, tableId, skip),
    queryFn: ({ signal }) => listDurableTasks(tableId ?? "", skip, signal),
    enabled: !!tenant && !!user && !!tableId,
    refetchInterval: TASK_POLL_MS,
  });
  const current = () => guard(tenant) && useAuthStore.getState().user?.id === user;
  const invalidate = () => {
    if (current()) {
      void client.invalidateQueries({ queryKey: qk.durableTasks.all(scope) });
      void client.invalidateQueries({ queryKey: qk.tables.all() });
      void client.invalidateQueries({ queryKey: qk.agendas(tenant) });
      void client.invalidateQueries({ queryKey: qk.outcomes.all() });
      void client.invalidateQueries({ queryKey: qk.suggestions.mine() });
      void client.invalidateQueries({ queryKey: qk.notifications.all() });
    }
  };
  const failure = (error: Error) => {
    if (current()) toast.error(getErrorMessage(error, errors));
  };
  const ensure = useMutation({
    mutationFn: ({ kind, id }: { kind: TaskScope; id?: string }) => ensureTaskBoard(kind, id),
    onSuccess: invalidate,
    onError: failure,
  });
  const create = useMutation({ mutationFn: createDurableTask, onSuccess: invalidate });
  const update = useMutation({
    mutationFn: ({ task, status }: { task: DurableTask; status: TaskStatus }) =>
      updateDurableTask(task, status),
    onSuccess: invalidate,
    onError: failure,
  });
  return { boards, records, ensure, create, update };
}

/**
 * Some of a board's tasks as they are now, by id.
 *
 * The board's own page answers for most of them; one past that page is read by
 * itself, so a task on a long board is as live as one on a short board.
 */
export function useLiveTasks(tableId: string, ids: readonly string[]): Map<string, DurableTask> {
  const tenant = useTenantId();
  const user = useAuthStore((state) => state.user?.id);
  const scope = `${user ?? "-"}:${tenant ?? "-"}`;
  const { data: page } = useDurableTasks(tableId).records;
  const live = new Map(page?.items.map((task) => [task.id, task]));
  const single = useQueries({
    queries: ids
      .filter((id) => page !== undefined && !live.has(id))
      .map((id) => ({
        queryKey: qk.durableTasks.task(scope, id),
        queryFn: ({ signal }: { signal: AbortSignal }) => getDurableTask(id, signal),
        enabled: !!tenant && !!user,
        refetchInterval: TASK_POLL_MS,
      })),
  });
  for (const { data, isError } of single) if (data && !isError) live.set(data.id, data);
  return live;
}
