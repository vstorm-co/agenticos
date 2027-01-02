"use client";

import { useState, type CSSProperties, type ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { useAgenda } from "@/hooks/use-agenda";
import { useLocalClock } from "@/hooks/use-local-clock";
import { ROUTES } from "@/lib/constants";
import { seedPastel } from "@/lib/avatar-blob";

const DAYS = [0, 1, 2, 3, 4, 5, 6];

/**
 * The next seven days across the top of the phone's routines. A day opens what
 * runs on it; the same day again, or none, leaves the list.
 */
export function RoutineDays({ children }: { children: ReactNode }) {
  const t = useTranslations("triggers");
  const locale = useLocale();
  const now = useLocalClock();
  const agenda = useAgenda(now, true);
  const [open, setOpen] = useState<string | null>(null);
  const runs = agenda.data?.runs.items ?? [];
  if (!now || runs.length === 0) return children;
  const weekday = new Intl.DateTimeFormat(locale, { weekday: "short" });
  const whole = new Intl.DateTimeFormat(locale, { dateStyle: "full" });
  const time = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const shown = runs.filter((run) => new Date(run.start).toDateString() === open);
  return (
    <div className="space-y-4">
      <div role="group" aria-label={t("nextDays")} className="grid grid-cols-7 gap-1.5">
        {DAYS.map((offset) => {
          const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
          const key = day.toDateString();
          return (
            <button
              key={key}
              type="button"
              aria-pressed={open === key}
              aria-label={whole.format(day)}
              onClick={() => setOpen(open === key ? null : key)}
              className="bg-card aria-pressed:bg-action aria-pressed:text-action-foreground focus-visible:ring-ring flex h-15 min-w-0 flex-col items-center justify-center gap-0.5 rounded-xl outline-none focus-visible:ring-2"
            >
              <span className="text-xs opacity-70">{weekday.format(day)}</span>
              <span className="font-semibold tabular-nums">{day.getDate()}</span>
            </button>
          );
        })}
      </div>
      {open === null ? (
        children
      ) : shown.length === 0 ? (
        <p role="status" className="text-muted-foreground py-8 text-center text-sm">
          {t("nothingThatDay")}
        </p>
      ) : (
        <ol className="space-y-2">
          {shown.map((run) => (
            <li key={run.id}>
              <Link
                href={
                  run.run ? `${ROUTES.ROUTINES}?routine=${run.run.trigger_id}` : ROUTES.ROUTINES
                }
                style={{ "--tint": seedPastel(run.run?.agent_id ?? run.id) } as CSSProperties}
                className="focus-visible:ring-ring flex min-h-16 items-center gap-3 rounded-2xl bg-[color-mix(in_oklab,var(--tint)_50%,var(--color-card))] px-4 py-3 outline-none focus-visible:ring-2 dark:bg-[color-mix(in_oklab,var(--tint)_26%,var(--color-card))]"
              >
                {run.run && <AgentFace agentId={run.run.agent_id} className="size-9 shrink-0" />}
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 font-semibold break-words">{run.title}</span>
                  {run.run && (
                    <span className="block truncate text-sm opacity-75">{run.run.agent_name}</span>
                  )}
                </span>
                <time dateTime={run.start} className="font-semibold tabular-nums">
                  {time.format(new Date(run.start))}
                </time>
              </Link>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
