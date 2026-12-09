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
import { formatDate } from "@/lib/utils";
import type { SprintRead } from "@/types/tables";

const BACKLOG = "__backlog__";
const WIDTH = 120;
const HEIGHT = 32;

/** Remaining work per day against a steady pace, as two lines. */
function Burndown({ read }: { read: SprintRead }) {
  const t = useTranslations("tables.kanban.sprint");
  const days = read.days ?? 1;
  const top = Math.max(read.total, ...read.burndown.map((point) => point.remaining), 1);
  const x = (index: number) => (days > 1 ? (index / (days - 1)) * WIDTH : 0);
  const y = (value: number) => HEIGHT - (value / top) * HEIGHT;
  const last = read.burndown.at(-1);
  return (
    <svg
      role="img"
      aria-label={t("burndown", { remaining: last?.remaining ?? read.total })}
      viewBox={`-2 -2 ${WIDTH + 4} ${HEIGHT + 4}`}
      className="h-9 w-32 shrink-0"
      data-sprint-burndown
    >
      <line
        x1={0}
        y1={y(read.total)}
        x2={WIDTH}
        y2={HEIGHT}
        className="stroke-muted-foreground/50"
        strokeDasharray="3 3"
        strokeWidth={1}
      />
      <polyline
        points={read.burndown.map((point, index) => `${x(index)},${y(point.remaining)}`).join(" ")}
        fill="none"
        className="stroke-brand"
        strokeWidth={2}
        strokeLinejoin="round"
      />
    </svg>
  );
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
  canEdit,
}: {
  tableId: string;
  viewId: string;
  read: SprintRead | undefined;
  failed: boolean;
  canEdit: boolean;
}) {
  const t = useTranslations("tables.kanban.sprint");
  const tErrors = useTranslations("errors");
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
      <p data-sprint-header className="text-muted-foreground border-b px-4 py-3 text-sm">
        {t("loadFailed")}
      </p>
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
  const finish = async () => {
    try {
      const result = await complete.mutateAsync({
        sprint_id: sprint.record_id,
        move_to: moveTo === BACKLOG ? null : moveTo,
        records: read.open_records.map((item) => ({
          record_id: item.record_id,
          expected_revision: item.revision,
        })),
      });
      if (result.moved.length > 0) toast.success(t("completed", { count: result.moved.length }));
      if (result.failed.length > 0) toast.warning(t("someStayed", { count: result.failed.length }));
      setCompleting(false);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  return (
    <section
      aria-label={t("title")}
      data-sprint-header
      className="flex flex-wrap items-center gap-x-6 gap-y-3 border-b px-4 py-3"
    >
      <div className="min-w-0">
        <p className="truncate font-semibold">{sprint.name}</p>
        <p className="text-muted-foreground text-xs">
          {t("dayOf", { day: read.day ?? 1, days: read.days ?? 1 })} ·{" "}
          {t("dates", { start: day(sprint.start), end: day(sprint.end) })}
        </p>
      </div>
      <div className="w-48">
        <p className="mb-1 text-xs">
          {t(read.unit === "points" ? "pointsDone" : "recordsDone", {
            done: read.done,
            total: read.total,
          })}
        </p>
        <Progress
          value={read.done}
          max={read.total || 1}
          aria-label={t(read.unit === "points" ? "pointsDone" : "recordsDone", {
            done: read.done,
            total: read.total,
          })}
        />
      </div>
      <Burndown read={read} />
      {read.assignees.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs" aria-label={t("people")}>
          {read.assignees.map((share) => (
            <li key={share.user_id ?? "none"}>
              <span className="font-medium">{nameOf(share.user_id)}</span>{" "}
              <span className="text-muted-foreground tabular-nums">
                {share.done}/{share.total}
              </span>
            </li>
          ))}
        </ul>
      )}
      {read.capped && <p className="text-muted-foreground text-xs">{t("capped")}</p>}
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
