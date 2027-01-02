"use client";

import { useTranslations } from "next-intl";
import { useId } from "react";

import { firstWords } from "@/components/workflows/canvas/run-overlay";
import type { WorkflowNodeRunRead } from "@/lib/workflows/types";
import { cn, formatElapsed } from "@/lib/utils";

/** How finely the slider divides the run. */
const STOPS = 200;
/** The narrowest a bar is drawn, in percent: a step of a few milliseconds still shows. */
const MIN_WIDTH = 0.8;

interface TimedRow {
  row: WorkflowNodeRunRead;
  from: number;
  to: number;
}

/** The rows that took time in this run, and the span they cover together. */
function timed(rows: WorkflowNodeRunRead[]): { rows: TimedRow[]; start: number; end: number } {
  const known = rows.filter((row) => row.started_at !== null && !row.stand_in);
  const ends = known.flatMap((row) => (row.ended_at === null ? [] : [Date.parse(row.ended_at)]));
  const starts = known.map((row) => Date.parse(row.started_at as string));
  // A step still going reaches as far as anything else has.
  const end = Math.max(...ends, ...starts);
  return {
    rows: known.map((row) => ({
      row,
      from: Date.parse(row.started_at as string),
      to: row.ended_at === null ? end : Date.parse(row.ended_at),
    })),
    start: Math.min(...starts),
    end,
  };
}

/** What a bar is drawn as: time spent waiting is hatched, a retried step amber, a failed one dark. */
function look(
  row: WorkflowNodeRunRead,
  waits: boolean,
): { className: string; note: string | null } {
  if (row.status === "failed" || row.status === "needs_attention") {
    return { className: "bg-destructive", note: null };
  }
  if (waits || row.status === "waiting" || row.approval) {
    return { className: "run-timeline-wait", note: "timelineWaited" };
  }
  if (row.attempts > 1) return { className: "bg-warning", note: "timelineRetried" };
  return { className: "bg-foreground/65", note: null };
}

/**
 * A run on its clock: each step a bar where it really ran, so what took the time
 * is seen rather than read, and a slider that takes the diagram back to any
 * moment of it.
 *
 * `moment` is what the diagram shows, in epoch milliseconds, or null for how the
 * run stands; the slider's far end is that present.
 */
export function RunTimeline({
  rows,
  nameOf,
  waits,
  moment,
  onMoment,
}: {
  rows: WorkflowNodeRunRead[];
  nameOf: (nodeId: string) => string;
  /** Whether a step's work is to wait - for a person, or a time: its row says so only until it ends. */
  waits: (nodeId: string) => boolean;
  moment: number | null;
  onMoment: (moment: number | null) => void;
}) {
  const t = useTranslations("pages.workflows");
  const label = useId();
  const { rows: bars, start, end } = timed(rows);
  const span = end - start;
  // One step, or none that took any time, has no order to show.
  if (bars.length < 2 || span <= 0) return null;

  const at = moment ?? end;
  const percent = (time: number) => ((time - start) / span) * 100;
  const current = bars.findLast(({ from }) => from <= at) as TimedRow;
  const finished = current.to <= at && current.row.ended_at !== null;
  const handed = finished ? firstWords(current.row.output) : null;
  const elapsed = formatElapsed(at - start);
  const name = nameOf(current.row.node_instance_id);

  return (
    <section
      aria-labelledby={label}
      data-tour="workflow-run-timeline"
      className="bg-card shrink-0 rounded-xl border px-4 pt-3 pb-2"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 id={label} className="text-sm font-semibold">
          {t("timeline")}
        </h2>
        <span className="text-muted-foreground text-xs tabular-nums">{elapsed}</span>
      </div>
      <ol className="mt-2 max-h-44 space-y-1 overflow-y-auto">
        {bars.map(({ row, from, to }) => {
          const { className, note } = look(row, waits(row.node_instance_id));
          const took = formatElapsed(to - from);
          const title = note === null ? took : `${took}, ${t(note)}`;
          return (
            <li
              key={row.id}
              data-reached={from <= at}
              className="flex h-6 items-center gap-3 transition-opacity data-[reached=false]:opacity-30"
            >
              <span className="w-28 shrink-0 truncate text-xs sm:w-40">
                {nameOf(row.node_instance_id)}
              </span>
              <span className="relative h-3 min-w-0 flex-1">
                <span
                  title={title}
                  className={cn("absolute inset-y-0 rounded-full", className)}
                  style={{
                    // Kept inside the track where a last, instant step would start at its end.
                    left: `${Math.min(percent(from), 100 - MIN_WIDTH)}%`,
                    width: `${Math.max(percent(to) - percent(from), MIN_WIDTH)}%`,
                  }}
                />
                <span className="sr-only">{title}</span>
              </span>
            </li>
          );
        })}
      </ol>
      <div className="flex items-center gap-3">
        <span className="w-28 shrink-0 sm:w-40" />
        <input
          type="range"
          min={0}
          max={STOPS}
          value={Math.round((percent(at) / 100) * STOPS)}
          aria-label={t("timelineMoment")}
          aria-valuetext={`${elapsed}, ${name}`}
          onChange={(event) => {
            const stop = Number(event.target.value);
            onMoment(stop === STOPS ? null : start + (stop / STOPS) * span);
          }}
          className="accent-foreground h-9 min-w-0 flex-1 cursor-pointer"
        />
      </div>
      <p aria-live="polite" className="truncate pb-1 text-sm">
        <span className="font-medium">{name}</span>
        <span className="text-muted-foreground">
          {" "}
          {handed ?? (finished ? t("timelineDone") : t("timelineWorking"))}
        </span>
      </p>
    </section>
  );
}
