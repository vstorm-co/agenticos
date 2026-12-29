"use client";

import Link from "next/link";
import { Circle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAgenda } from "@/hooks/use-agenda";
import { useLocalClock } from "@/hooks/use-local-clock";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import type { CalendarLayerItem } from "@/types/tables";
import { Perm } from "@/types/permissions";

const SHOWN = 6;

/** A day without a time is the reader's own day, not midnight in UTC. */
const dayOf = (start: string) =>
  new Date(/^\d{4}-\d{2}-\d{2}$/.test(start) ? `${start}T00:00` : start);

const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();

/** What is scheduled for today and what is theirs to do this week. Nothing in either leaves no panel. */
export function DayPanel() {
  const t = useTranslations("dashboard.myDay");
  const { can } = usePermissions();
  const now = useLocalClock();
  const { data } = useAgenda(now, can(Perm.tablesView) || can(Perm.agentsView));
  const today = now
    ? (data?.runs.items ?? []).filter((run) => sameDay(dayOf(run.start), now)).slice(0, SHOWN)
    : [];
  const tasks = data?.tasks.items.slice(0, SHOWN) ?? [];
  if (!now || (today.length === 0 && tasks.length === 0)) return null;
  return (
    <aside
      aria-label={t("day")}
      className="flex min-w-0 flex-col gap-6 xl:w-72 xl:border-s xl:ps-6"
    >
      {today.length > 0 && (
        <section aria-label={t("today")} className="space-y-3">
          <h2 className="flex min-h-8 items-center text-sm font-semibold">{t("today")}</h2>
          <ol className="space-y-2">
            {today.map((run) => (
              <li key={run.id}>
                <Scheduled run={run} past={dayOf(run.start) < now} />
              </li>
            ))}
          </ol>
        </section>
      )}
      {tasks.length > 0 && (
        <section aria-label={t("tasks")} className="space-y-1">
          <h2 className="flex min-h-8 items-center text-sm font-semibold">{t("tasks")}</h2>
          <ul>
            {tasks.map((task) => (
              <li key={task.id} className="border-b last:border-b-0">
                <Task task={task} now={now} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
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
      className="focus-visible:ring-ring group flex items-start gap-3 rounded-xl outline-none focus-visible:ring-2"
    >
      <time
        dateTime={run.start}
        className="text-muted-foreground w-11 shrink-0 pt-3 text-xs tabular-nums"
      >
        {time.format(dayOf(run.start))}
      </time>
      <span
        data-past={past || undefined}
        className="bg-card group-hover:border-foreground/25 flex min-w-0 flex-1 items-center gap-3 rounded-xl border p-3 transition-colors data-past:opacity-60"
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
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium">{run.title}</span>
          {agent && (
            <span className="text-muted-foreground block truncate text-xs">{agent.agent_name}</span>
          )}
        </span>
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
      className="hover:bg-accent/50 focus-visible:ring-ring -mx-2 flex items-start gap-3 rounded-lg px-2 py-3 outline-none focus-visible:ring-2"
    >
      <Circle className="text-muted-foreground mt-0.5 size-4 shrink-0" aria-hidden />
      <span className="min-w-0">
        <span className="block text-sm font-medium wrap-anywhere">{task.title}</span>
        <span className="text-muted-foreground block text-xs">{when}</span>
      </span>
    </Link>
  );
}
