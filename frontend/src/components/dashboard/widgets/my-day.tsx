"use client";

import Link from "next/link";
import { CalendarCheck, Circle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAgenda } from "@/hooks/use-agenda";
import { useLocalClock } from "@/hooks/use-local-clock";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import type { CalendarLayerItem } from "@/types/tables";
import { Perm } from "@/types/permissions";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 6;

/** A day without a time is the reader's own day, not midnight in UTC. */
const dayOf = (start: string) =>
  new Date(/^\d{4}-\d{2}-\d{2}$/.test(start) ? `${start}T00:00` : start);

const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();

/** What is scheduled for today, then what is the person's own to do this week. */
export function MyDayWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.myDay");
  const { can } = usePermissions();
  const now = useLocalClock();
  const { data, isLoading, error, refetch } = useAgenda(
    now,
    can(Perm.tablesView) || can(Perm.agentsView),
  );
  const today = now
    ? (data?.runs.items ?? []).filter((run) => sameDay(dayOf(run.start), now)).slice(0, SHOWN)
    : [];
  const tasks = data?.tasks.items.slice(0, SHOWN) ?? [];
  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : !now || isLoading ? (
        <WidgetSkeleton />
      ) : today.length === 0 && tasks.length === 0 ? (
        <WidgetEmptyBody icon={CalendarCheck} title={t("dayClear")} />
      ) : (
        <div className="space-y-5">
          {today.length > 0 && (
            <section aria-label={t("today")}>
              <ol className="-my-1">
                {today.map((run) => (
                  <li key={run.id}>
                    <Scheduled run={run} past={dayOf(run.start) < now} />
                  </li>
                ))}
              </ol>
            </section>
          )}
          {tasks.length > 0 && (
            <section aria-label={t("tasks")}>
              <h4 className="text-muted-foreground mb-1 text-xs font-medium">{t("tasks")}</h4>
              <ul>
                {tasks.map((task) => (
                  <li key={task.id}>
                    <Task task={task} now={now} />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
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
      className="hover:bg-accent/50 focus-visible:ring-ring touch:min-h-11 -mx-2 flex items-center gap-3 rounded-lg px-2 py-2 outline-none focus-visible:ring-2 data-past:opacity-60"
    >
      <time
        dateTime={run.start}
        className="text-muted-foreground w-9 shrink-0 text-xs tabular-nums"
      >
        {time.format(dayOf(run.start))}
      </time>
      {agent && (
        <AgentAvatar
          agentId={agent.agent_id}
          slug={agent.agent_slug ?? agent.agent_id}
          hasAvatar={agent.agent_has_avatar}
          colorSlot={agent.agent_avatar_color}
          size="sm"
        />
      )}
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{run.title}</span>
        {agent && (
          <span className="text-muted-foreground block truncate text-xs">{agent.agent_name}</span>
        )}
      </span>
    </Link>
  );
}

function Task({ task, now }: { task: CalendarLayerItem; now: Date }) {
  const t = useTranslations("dashboard.myDay");
  const locale = useLocale();
  const due = dayOf(task.start);
  const when = sameDay(due, now)
    ? t("dueToday")
    : new Intl.DateTimeFormat(locale, { weekday: "long", day: "numeric", month: "short" }).format(
        due,
      );
  return (
    <Link
      href={
        task.table_id && task.record_id
          ? ROUTES.TABLE_RECORD(task.table_id, task.record_id)
          : ROUTES.TABLES
      }
      className="hover:bg-accent/50 focus-visible:ring-ring -mx-2 flex items-start gap-3 rounded-lg px-2 py-2 outline-none focus-visible:ring-2"
    >
      <Circle className="text-muted-foreground mt-0.5 size-4 shrink-0" aria-hidden />
      <span className="min-w-0">
        <span className="block text-sm font-medium wrap-anywhere">{task.title}</span>
        <span className="text-muted-foreground block text-xs">{when}</span>
      </span>
    </Link>
  );
}
