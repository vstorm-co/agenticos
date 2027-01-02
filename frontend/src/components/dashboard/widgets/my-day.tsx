"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { usePermissions } from "@/hooks";
import { useAgenda } from "@/hooks/use-agenda";
import { useLocalClock } from "@/hooks/use-local-clock";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import type { CalendarLayerItem } from "@/types/tables";
import { useCardContext } from "../card-context";
import { AddTask, DayTasks, dayOf, sameDay } from "../day-tasks";
import { WidgetFrame } from "../widget-frame";
import { WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { WidgetOutline } from "../widget-outline";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/**
 * The person's tasks and what their agents are set to do today.
 *
 * Tasks come first because they are what the reader does; the routines are what
 * will happen anyway. Adding and ticking both happen on the card.
 */
export function MyDayWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.myDay");
  const { can } = usePermissions();
  const { still } = useCardContext();
  const now = useLocalClock();
  const { data, isLoading, error, refetch } = useAgenda(
    now,
    can(Perm.tablesView) || can(Perm.agentsView),
  );
  const editable = can(Perm.tablesCreate) && can(Perm.tablesEdit) && !still;
  const runs = now
    ? (data?.runs.items ?? []).filter((run) => sameDay(dayOf(run.start), now)).slice(0, SHOWN)
    : [];
  const tasks = [...(data?.tasks.items ?? [])]
    .sort((a, b) => a.start.localeCompare(b.start))
    .slice(0, SHOWN);
  const free = SHOWN - tasks.length - runs.length;

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("allTasks")} options={options}>
      {error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : !now || isLoading ? (
        <WidgetSkeleton />
      ) : (
        <>
          {tasks.length === 0 && runs.length === 0 ? (
            <p className="text-muted-foreground py-2 text-sm">{t("noTasks")}</p>
          ) : null}
          <DayTasks tasks={tasks} now={now} editable={editable} />
          {editable ? <AddTask /> : null}
          {runs.length > 0 ? (
            <ol aria-label={t("today")} className="border-border mt-2 border-t pt-2">
              {runs.map((run) => (
                <li key={run.id}>
                  <Scheduled run={run} past={dayOf(run.start) < now} />
                </li>
              ))}
            </ol>
          ) : free > 0 ? (
            <WidgetOutline shape="list" rows={Math.min(free, 2)} from={1} />
          ) : null}
        </>
      )}
    </WidgetFrame>
  );
}

function Scheduled({ run, past }: { run: CalendarLayerItem; past: boolean }) {
  const locale = useLocale();
  const time = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const agent = run.run;
  return (
    <Link
      href={agent ? `${ROUTES.ROUTINES}?routine=${agent.trigger_id}` : ROUTES.ROUTINES}
      data-past={past || undefined}
      className="hover:bg-foreground/[0.04] focus-visible:ring-ring -mx-2 flex min-h-11 items-center gap-3 rounded-xl px-2 text-sm outline-none focus-visible:ring-2 data-past:opacity-60"
    >
      {agent && (
        <AgentAvatar
          agentId={agent.agent_id}
          slug={agent.agent_slug ?? agent.agent_id}
          hasAvatar={agent.agent_has_avatar}
          colorSlot={agent.agent_avatar_color}
          size="sm"
        />
      )}
      <span className="min-w-0 flex-1 truncate font-medium">{run.title}</span>
      <time dateTime={run.start} className="text-muted-foreground shrink-0 text-xs tabular-nums">
        {time.format(dayOf(run.start))}
      </time>
    </Link>
  );
}
