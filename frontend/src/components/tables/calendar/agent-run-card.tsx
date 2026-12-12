"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Clock } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { toast } from "sonner";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button, Input } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { localIso } from "@/lib/calendar-dates";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { getDurableTask, moveDurableTask } from "@/lib/tasks-api";
import { formatDateTime } from "@/lib/utils";
import type { CalendarAgentRun } from "@/types/tables";

/** A `datetime-local` input's value for an instant, in the viewer's zone. */
function inputValue(at: string): string {
  return localIso(new Date(at)).slice(0, 16);
}

/**
 * What an agent-run chip opens: which agent, when, about how long, and what may
 * be done about it. *Run now* and *Move* show only for whoever the routine and
 * the task allow; the server refuses them for anyone else regardless.
 */
export function AgentRunCard({
  run,
  at,
  title,
  tableId,
}: {
  run: CalendarAgentRun;
  at: string;
  title: string;
  tableId: string;
}) {
  const t = useTranslations("tables.calendar.run");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const queryClient = useQueryClient();
  const [moving, setMoving] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) });
  const runNow = useMutation({
    mutationFn: () =>
      apiClient.post<unknown>(`/agents/${run.agent_id}/triggers/${run.trigger_id}/run`, {}),
    onSuccess: () => toast.success(t("started")),
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
  const move = useMutation({
    mutationFn: async (startAt: string) =>
      moveDurableTask(await getDurableTask(run.task_id as string), startAt),
    onSuccess: async () => {
      setMoving(null);
      toast.success(t("moved"));
      await refresh();
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
  const minutes =
    run.expected_seconds === null ? null : Math.max(1, Math.round(run.expected_seconds / 60));
  return (
    <div className="flex w-72 flex-col gap-3 text-sm" data-agent-run-card={run.trigger_id}>
      <div className="flex items-center gap-2">
        <AgentAvatar
          agentId={run.agent_id}
          slug={run.agent_slug ?? run.agent_id}
          hasAvatar={run.agent_has_avatar}
          colorSlot={run.agent_avatar_color ?? undefined}
          size="sm"
        />
        <div className="min-w-0">
          <p className="truncate font-medium">{title}</p>
          <p className="text-muted-foreground truncate text-xs">{run.agent_name}</p>
        </div>
      </div>
      <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
        <Clock className="size-3.5" aria-hidden />
        {formatDateTime(at, locale)}
        {minutes !== null && <span>· {t("about", { minutes })}</span>}
      </p>
      <p className="text-muted-foreground text-xs">
        {run.task_id ? t("forTask") : run.one_shot ? t("once") : t("routine")}
      </p>
      {moving !== null && (
        <div className="flex items-center gap-2">
          <Input
            type="datetime-local"
            aria-label={t("moveTo")}
            value={moving}
            onChange={(event) => setMoving(event.target.value)}
            className="h-8 text-xs"
          />
          <Button
            size="sm"
            disabled={move.isPending || moving === ""}
            onClick={() => move.mutate(new Date(moving).toISOString())}
          >
            {t("save")}
          </Button>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {run.task_id && run.task_table_id && (
          <Button asChild variant="outline" size="sm">
            <Link href={`${ROUTES.TABLE_DETAIL(run.task_table_id)}?record=${run.task_id}`}>
              {t("openTask")}
            </Link>
          </Button>
        )}
        {!run.task_id && (
          <Button asChild variant="outline" size="sm">
            <Link href={ROUTES.ROUTINES}>{t("openRoutine")}</Link>
          </Button>
        )}
        {run.can_move && moving === null && (
          <Button variant="outline" size="sm" onClick={() => setMoving(inputValue(at))}>
            {t("move")}
          </Button>
        )}
        {run.can_run && (
          <Button size="sm" disabled={runNow.isPending} onClick={() => runNow.mutate()}>
            {t("runNow")}
          </Button>
        )}
      </div>
    </div>
  );
}
