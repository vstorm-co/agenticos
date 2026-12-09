"use client";

import { useLocale } from "next-intl";

import { dayKey, fromDayKey } from "@/lib/calendar-dates";
import { cn } from "@/lib/utils";
import type { CalendarMode } from "@/types/tables";

import { CalendarDay, type DayActions } from "./calendar-day";
import type { CalendarEntryModel } from "./calendar-entry";

/**
 * The days on screen: a month as six weeks of small days, a week as seven tall
 * columns, a day as one. Days outside the month being read are dimmed.
 */
export function CalendarGrid({
  mode,
  days,
  month,
  entriesByDay,
  actions,
}: {
  mode: CalendarMode;
  days: string[];
  /** The month the anchor is in, `0`-based, to dim the days around it. */
  month: number;
  entriesByDay: ReadonlyMap<string, CalendarEntryModel[]>;
  actions: DayActions;
}) {
  const locale = useLocale();
  const today = dayKey(new Date());
  const weekday = (day: string, style: "short" | "long") =>
    fromDayKey(day).toLocaleDateString(locale, { weekday: style });
  const columns = mode === "day" ? "grid-cols-1" : "grid-cols-7";
  return (
    <div data-calendar-grid={mode} className="flex min-h-0 flex-1 flex-col overflow-auto">
      <div className={cn("grid shrink-0 border-b", columns)}>
        {days.slice(0, mode === "day" ? 1 : 7).map((day) => (
          <div key={day} className="text-muted-foreground px-2 py-1.5 text-xs font-medium">
            {mode === "month"
              ? weekday(day, "short")
              : fromDayKey(day).toLocaleDateString(locale, {
                  weekday: mode === "day" ? "long" : "short",
                  day: "numeric",
                  month: mode === "day" ? "long" : undefined,
                })}
          </div>
        ))}
      </div>
      <div
        className={cn(
          "grid min-h-0 flex-1 divide-x divide-y border-l-0",
          columns,
          mode === "month" ? "auto-rows-[minmax(6.5rem,1fr)]" : "auto-rows-[minmax(24rem,1fr)]",
        )}
      >
        {days.map((day) => (
          <CalendarDay
            key={day}
            day={day}
            heading={mode === "month" ? fromDayKey(day).getDate() : null}
            entries={entriesByDay.get(day) ?? []}
            limit={mode === "month" ? 3 : 40}
            muted={mode === "month" && fromDayKey(day).getMonth() !== month}
            today={day === today}
            actions={actions}
          />
        ))}
      </div>
    </div>
  );
}
