"use client";

import type { DragEvent, HTMLAttributes, PointerEvent } from "react";
import { useLocale } from "next-intl";

import { dayKey, fromDayKey } from "@/lib/calendar-dates";
import type { CalendarMode } from "@/types/tables";

import { CalendarDay, LANE_PX, type DayActions } from "./calendar-day";
import { CalendarDayAgenda } from "./calendar-day-agenda";
import { CalendarEntry, type CalendarEntryModel } from "./calendar-entry";

/** The most bars a month's week stacks before the rest go behind "N more". */
const MONTH_LANES = 3;

/** An entry's key without the day its copy was placed on. */
function baseKey(key: string): string {
  const cut = key.lastIndexOf(":");
  return cut === -1 ? key : key.slice(0, cut);
}

interface Bar {
  entry: CalendarEntryModel;
  first: number;
  last: number;
  lane: number;
}

/**
 * A week's entries as bars: one per entry from its first day in the week to
 * its last, stacked in the first lane free on all of those days - the way a
 * calendar app draws a trip across the days it takes.
 */
export function weekBars(
  week: string[],
  entriesByDay: ReadonlyMap<string, CalendarEntryModel[]>,
  nextDay: string | undefined,
): Bar[] {
  const spans = new Map<string, Omit<Bar, "lane">>();
  week.forEach((day, index) => {
    for (const entry of entriesByDay.get(day) ?? []) {
      const key = baseKey(entry.key);
      const span = spans.get(key);
      if (span) span.last = index;
      else spans.set(key, { entry, first: index, last: index });
    }
  });
  const after = new Set(
    (nextDay ? entriesByDay.get(nextDay) : undefined)?.map((e) => baseKey(e.key)),
  );
  const ordered = [...spans.entries()].sort(
    ([, a], [, b]) => a.first - b.first || b.last - b.first - (a.last - a.first),
  );
  const laneEnds: number[] = [];
  return ordered.map(([key, span]) => {
    let lane = laneEnds.findIndex((end) => end < span.first);
    if (lane === -1) lane = laneEnds.length;
    laneEnds[lane] = span.last;
    return {
      ...span,
      entry: { ...span.entry, key, continues: span.last === week.length - 1 && after.has(key) },
      lane,
    };
  });
}

/**
 * A month bar's drag, held from the day under the pointer: the bar draws one
 * copy of the entry, but a move counts from the copy of the day held, so a
 * three-day bar grabbed on its last day and dropped on the next moves one day.
 */
function barDragProps(
  bar: Bar,
  week: string[],
  entriesByDay: ReadonlyMap<string, CalendarEntryModel[]>,
  dragProps: DayActions["dragProps"],
): HTMLAttributes<HTMLDivElement> | undefined {
  const own = dragProps(bar.entry);
  if (!own || bar.first === bar.last) return own;
  const copies = week
    .slice(bar.first, bar.last + 1)
    .map((day) => entriesByDay.get(day)?.find((entry) => baseKey(entry.key) === bar.entry.key));
  const held = (event: { clientX: number; currentTarget: HTMLElement }) => {
    // The bar's cell spans exactly its days; the chip inside it is inset.
    const span = (event.currentTarget.parentElement ?? event.currentTarget).getBoundingClientRect();
    const index = Math.floor(((event.clientX - span.left) / span.width) * copies.length);
    const copy = copies[Math.min(copies.length - 1, Math.max(0, index))];
    return (copy && dragProps(copy)) || own;
  };
  const props = copies.map((copy) => copy && dragProps(copy));
  return {
    ...own,
    style: props.find((each) => each?.style?.opacity !== undefined)?.style ?? own.style,
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => held(event).onPointerDown?.(event),
    onDragStart: (event: DragEvent<HTMLDivElement>) => held(event).onDragStart?.(event),
  };
}

/**
 * The days on screen: a month as six weeks of small days, a week as seven tall
 * columns, a day as a list of what is on it. Days outside the month being read are dimmed.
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
  if (mode === "day") {
    const day = days[0] as string;
    return (
      <div data-calendar-grid={mode} className="flex min-h-0 flex-1 flex-col">
        <CalendarDayAgenda day={day} entries={entriesByDay.get(day) ?? []} actions={actions} />
      </div>
    );
  }
  return (
    <div data-calendar-grid={mode} className="flex min-h-0 flex-1 flex-col overflow-auto">
      <div className="grid shrink-0 grid-cols-7 border-b">
        {days.slice(0, 7).map((day) => (
          <div key={day} className="text-muted-foreground px-2 py-1.5 text-xs font-medium">
            {mode === "month"
              ? weekday(day, "short")
              : fromDayKey(day).toLocaleDateString(locale, { weekday: "short", day: "numeric" })}
          </div>
        ))}
      </div>
      {mode === "month" ? (
        <div className="flex min-h-0 flex-1 flex-col divide-y">
          {Array.from({ length: Math.ceil(days.length / 7) }, (_, row) => {
            const week = days.slice(row * 7, row * 7 + 7);
            const bars = weekBars(week, entriesByDay, days[row * 7 + 7]);
            const shown = bars.filter((bar) => bar.lane < MONTH_LANES);
            return (
              <div
                key={week[0]}
                className="relative grid min-h-[6.5rem] flex-1 grid-cols-7 divide-x"
              >
                {week.map((day, index) => {
                  const here = bars.filter((bar) => bar.first <= index && index <= bar.last);
                  const drawn = here.filter((bar) => bar.lane < MONTH_LANES);
                  return (
                    <CalendarDay
                      key={day}
                      day={day}
                      heading={fromDayKey(day).getDate()}
                      entries={entriesByDay.get(day) ?? []}
                      limit={MONTH_LANES}
                      muted={fromDayKey(day).getMonth() !== month}
                      today={day === today}
                      actions={actions}
                      overlay={{
                        lanes:
                          drawn.length === 0 ? 0 : Math.max(...drawn.map((bar) => bar.lane)) + 1,
                        hidden: here.length - drawn.length,
                      }}
                    />
                  );
                })}
                {/* The bars, over the days and under their own pointer only, so a
                    click between them still lands on the day beneath. */}
                <div
                  className="pointer-events-none absolute inset-x-0 top-9 grid grid-cols-7"
                  style={{ gridAutoRows: `${LANE_PX}px` }}
                  data-calendar-week={week[0]}
                >
                  {shown.map((bar) => (
                    <div
                      key={bar.entry.key}
                      data-calendar-span={week.slice(bar.first, bar.last + 1).join(" ")}
                      className="pointer-events-auto min-w-0 px-1.5 pb-1"
                      style={{
                        gridColumn: `${bar.first + 1} / ${bar.last + 2}`,
                        gridRow: bar.lane + 1,
                      }}
                    >
                      <CalendarEntry
                        entry={bar.entry}
                        untitled={actions.untitled}
                        onOpen={() => actions.onOpen(bar.entry)}
                        dragProps={barDragProps(bar, week, entriesByDay, actions.dragProps)}
                      />
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 auto-rows-[minmax(24rem,1fr)] grid-cols-7 divide-x divide-y border-l-0">
          {days.map((day) => (
            <CalendarDay
              key={day}
              day={day}
              heading={null}
              entries={entriesByDay.get(day) ?? []}
              limit={40}
              today={day === today}
              actions={actions}
            />
          ))}
        </div>
      )}
    </div>
  );
}
