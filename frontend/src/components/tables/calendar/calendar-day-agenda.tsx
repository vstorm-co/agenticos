"use client";

import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";

import { Button } from "@/components/ui";

import type { DayActions } from "./calendar-day";
import { CalendarEntry, type CalendarEntryModel } from "./calendar-entry";

/**
 * One day on its own: every entry as a row with its time, in the order the
 * day runs, and a way to add one. The toolbar already names the day, so it
 * carries no heading of its own; an empty day says so instead of leaving a
 * blank page.
 */
export function CalendarDayAgenda({
  day,
  entries,
  actions,
}: {
  day: string;
  entries: CalendarEntryModel[];
  actions: DayActions;
}) {
  const t = useTranslations("tables.calendar");
  return (
    <div
      {...actions.laneProps(day)}
      data-calendar-day={day}
      className="data-[drag-over]:bg-accent/60 flex min-h-0 flex-1 flex-col overflow-auto p-4"
    >
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-1.5">
        {entries.length === 0 ? (
          <p className="text-muted-foreground py-10 text-center text-sm">{t("emptyDay")}</p>
        ) : (
          entries.map((entry) => (
            <CalendarEntry
              key={entry.key}
              entry={entry}
              untitled={actions.untitled}
              onOpen={() => actions.onOpen(entry)}
              dragProps={actions.dragProps(entry)}
              roomy
            />
          ))
        )}
        {actions.onCreate && (
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground self-center"
            onClick={() => actions.onCreate?.(day)}
          >
            <Plus className="size-4" aria-hidden />
            {t("addRecord")}
          </Button>
        )}
      </div>
    </div>
  );
}
