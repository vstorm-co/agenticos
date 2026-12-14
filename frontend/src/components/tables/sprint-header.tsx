"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  ConfirmDialog,
  Label,
  Progress,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useCompleteSprint } from "@/hooks/use-table-sprint";
import { useTablePrincipals } from "@/hooks/use-table-principals";
import { getErrorMessage } from "@/lib/api-error";
import { fromDayKey } from "@/lib/calendar-dates";
import { cn, formatDate } from "@/lib/utils";
import type { SprintCompleteResult, SprintRead } from "@/types/tables";

const BACKLOG = "__backlog__";
/** The most records one completion call moves, as the server takes them. */
const COMPLETE_BATCH = 500;
const WIDTH = 140;
const HEIGHT = 44;

/**
 * Remaining work per day: the plan as a dashed line across the whole sprint,
 * the real line up to today, and a dot where it stands.
 */
function Burndown({ read }: { read: SprintRead }) {
  const t = useTranslations("tables.kanban.sprint");
  const days = Math.max(read.days ?? 1, 1);
  const top = Math.max(read.total, ...read.burndown.map((point) => point.remaining), 1);
  const x = (index: number) => (days > 1 ? (index / (days - 1)) * WIDTH : 0);
  const y = (value: number) => HEIGHT - (value / top) * HEIGHT;
  const last = read.burndown.at(-1);
  const line = read.burndown.map((point, index) => `${x(index)},${y(point.remaining)}`);
  return (
    <svg
      role="img"
      aria-label={t("burndown", { remaining: last?.remaining ?? read.total })}
      viewBox={`-4 -4 ${WIDTH + 8} ${HEIGHT + 8}`}
      className="h-12 w-36 shrink-0 overflow-visible"
      data-sprint-burndown
    >
      <line x1={0} y1={HEIGHT} x2={WIDTH} y2={HEIGHT} className="stroke-border" strokeWidth={1} />
      <line
        x1={0}
        y1={y(read.total)}
        x2={WIDTH}
        y2={HEIGHT}
        className="stroke-muted-foreground/60"
        strokeDasharray="4 4"
        strokeWidth={1.25}
      />
      <polyline
        points={line.join(" ")}
        fill="none"
        className="stroke-foreground"
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      {last && (
        <circle
          cx={x(read.burndown.length - 1)}
          cy={y(last.remaining)}
          r={3.5}
          className="fill-foreground stroke-background"
          strokeWidth={2}
        />
      )}
    </svg>
  );
}

/** How far the real line is from the plan today, in the sprint's unit. */
function planGap(read: SprintRead): number {
  const last = read.burndown.at(-1);
  return last ? Math.round(last.remaining - last.ideal) : 0;
}

/**
 * Where a sprint board's running sprint stands: its day, its points done, a
 * burndown and each person's share, and for an editor a way to complete it.
 */
export function SprintHeader({
  tableId,
  viewId,
  read,
  failed,
  onRetry,
  canEdit,
}: {
  tableId: string;
  viewId: string;
  read: SprintRead | undefined;
  failed: boolean;
  onRetry: () => void;
  canEdit: boolean;
}) {
  const t = useTranslations("tables.kanban.sprint");
  const tErrors = useTranslations("errors");
  const tCommon = useTranslations("common");
  const locale = useLocale();
  const [completing, setCompleting] = useState(false);
  const [destination, setDestination] = useState<string | null>(null);
  const complete = useCompleteSprint(tableId, viewId);
  const people = useTablePrincipals("user", (read?.assignees.length ?? 0) > 0);
  const nameOf = (id: string | null) =>
    id === null
      ? t("unassigned")
      : (people.items.find((person) => person.id === id)?.name ?? t("someone"));
  const day = (key: string) => formatDate(fromDayKey(key), locale);

  if (failed) {
    return (
      <div
        data-sprint-header
        className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-3 text-sm"
      >
        <p role="alert" className="text-muted-foreground">
          {t("loadFailed")}
        </p>
        <Button size="sm" variant="outline" onClick={onRetry}>
          {tCommon("retry")}
        </Button>
      </div>
    );
  }
  if (read === undefined) {
    return <div data-sprint-header aria-busy className="h-16 border-b" />;
  }
  const sprint = read.sprint;
  const next = read.next_sprint;
  if (sprint === null) {
    return (
      <section
        aria-label={t("title")}
        data-sprint-header
        className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b px-4 py-3 text-sm"
      >
        <p className="font-medium">{t("noneRunning")}</p>
        {next && (
          <p className="text-muted-foreground">
            {t("nextStarts", { name: next.name, date: day(next.start) })}
          </p>
        )}
      </section>
    );
  }
  const moveTo = destination ?? next?.record_id ?? BACKLOG;
  // Each record that stayed is told by why: only a record changed since is worth
  // completing again for (#3959 review).
  const report = (moved: number, failed: SprintCompleteResult["failed"]) => {
    if (moved > 0) toast.success(t("completed", { count: moved }));
    const by = (code: SprintCompleteResult["failed"][number]["code"]) =>
      failed.filter((item) => item.code === code);
    const changed = by("revision_conflict").length;
    const out = by("not_in_sprint").length;
    const gone = by("not_found").length;
    const refused = by("refused");
    if (changed > 0) toast.warning(t("someStayed", { count: changed }));
    if (out > 0) toast.info(t("alreadyOut", { count: out }));
    if (gone > 0) toast.warning(t("gone", { count: gone }));
    if (refused.length > 0)
      toast.error(t("refusedMoves", { count: refused.length, reason: refused[0]!.message }));
  };
  const finish = async () => {
    let moved = 0;
    const failed: SprintCompleteResult["failed"] = [];
    try {
      for (let start = 0; start < read.open_records.length; start += COMPLETE_BATCH) {
        const result = await complete.mutateAsync({
          sprint_id: sprint.record_id,
          move_to: moveTo === BACKLOG ? null : moveTo,
          records: read.open_records.slice(start, start + COMPLETE_BATCH).map((item) => ({
            record_id: item.record_id,
            expected_revision: item.revision,
          })),
        });
        moved += result.moved.length;
        failed.push(...result.failed);
      }
      setCompleting(false);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      report(moved, failed);
    }
  };
  const doneLabel = t(read.unit === "points" ? "pointsDone" : "recordsDone", {
    done: read.done,
    total: read.total,
  });
  const percent = read.total > 0 ? Math.round((read.done / read.total) * 100) : 0;
  const days = read.days ?? 1;
  const today = read.day ?? 1;
  const gap = planGap(read);
  const remaining = read.burndown.at(-1)?.remaining ?? read.total - read.done;
  return (
    <section
      aria-label={t("title")}
      data-sprint-header
      className="flex flex-wrap items-center gap-x-7 gap-y-3 border-b px-4 py-3"
    >
      <div className="min-w-40">
        <p className="truncate font-semibold">{sprint.name}</p>
        <p className="text-muted-foreground mt-0.5 text-xs">
          {t("dayOf", { day: today, days })} ·{" "}
          {t("dates", { start: day(sprint.start), end: day(sprint.end) })}
        </p>
        {/* The sprint's days as ticks: the passed ones filled, so how much
            time is left reads next to how much work is. */}
        <div aria-hidden className="mt-2 flex gap-0.5">
          {Array.from({ length: Math.min(days, 31) }, (_, index) => (
            <span
              key={index}
              className={cn(
                "h-1 flex-1 rounded-full",
                index < today ? "bg-foreground/70" : "bg-muted",
              )}
            />
          ))}
        </div>
      </div>
      <div className="min-w-36">
        <p className="sr-only">{doneLabel}</p>
        <p aria-hidden className="flex items-baseline gap-1.5">
          <span className="text-2xl font-semibold tabular-nums">{read.done}</span>
          <span className="text-muted-foreground text-sm tabular-nums">
            / {read.total} {t(read.unit === "points" ? "unitPoints" : "unitRecords")}
          </span>
          <span className="text-muted-foreground ml-auto pl-3 text-xs tabular-nums">
            {percent}%
          </span>
        </p>
        <Progress
          value={read.done}
          max={read.total || 1}
          aria-label={doneLabel}
          className="bg-muted mt-1.5 h-1.5 [&>div]:bg-emerald-500"
        />
      </div>
      <div className="flex items-center gap-3">
        <Burndown read={read} />
        <div className="text-xs">
          <p className="font-medium tabular-nums">{t("left", { count: remaining })}</p>
          <p
            className={cn(
              "tabular-nums",
              gap > 0
                ? "text-amber-600 dark:text-amber-400"
                : "text-emerald-600 dark:text-emerald-400",
            )}
          >
            {gap > 0
              ? t("behindPlan", { count: gap })
              : gap < 0
                ? t("aheadOfPlan", { count: -gap })
                : t("onPlan")}
          </p>
        </div>
      </div>
      {read.assignees.length > 0 && (
        <ul className="flex flex-wrap gap-x-5 gap-y-2 text-xs" aria-label={t("people")}>
          {read.assignees.map((share) => (
            <li key={share.user_id ?? "none"} className="min-w-20">
              <p className="flex items-baseline justify-between gap-2">
                <span className="max-w-32 truncate font-medium">{nameOf(share.user_id)}</span>
                <span className="text-muted-foreground tabular-nums">
                  {share.done}/{share.total}
                </span>
              </p>
              <span aria-hidden className="bg-muted mt-1 block h-1 overflow-hidden rounded-full">
                <span
                  className="bg-foreground/70 block h-full rounded-full"
                  style={{ width: `${share.total > 0 ? (share.done / share.total) * 100 : 0}%` }}
                />
              </span>
            </li>
          ))}
        </ul>
      )}
      {read.capped && <p className="text-muted-foreground text-xs">{t("capped")}</p>}
      {read.open_capped && <p className="text-muted-foreground text-xs">{t("openCapped")}</p>}
      {canEdit && read.open_records.length > 0 && (
        <Button size="sm" variant="outline" className="ml-auto" onClick={() => setCompleting(true)}>
          {t("complete")}
        </Button>
      )}
      <ConfirmDialog
        open={completing}
        onOpenChange={setCompleting}
        title={t("completeTitle", { name: sprint.name })}
        description={t("completeDescription", { count: read.open_records.length })}
        confirmLabel={t("complete")}
        loading={complete.isPending}
        onConfirm={finish}
      >
        <div className="flex items-center justify-between gap-3 text-sm">
          <Label htmlFor="sprint-destination">{t("moveTo")}</Label>
          <Select value={moveTo} onValueChange={setDestination}>
            <SelectTrigger id="sprint-destination" className="w-48">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {next && <SelectItem value={next.record_id}>{next.name}</SelectItem>}
              <SelectItem value={BACKLOG}>{t("backlog")}</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </ConfirmDialog>
    </section>
  );
}
