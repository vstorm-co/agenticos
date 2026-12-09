"use client";

import { useLocale, useNow, useTranslations } from "next-intl";
import { Sparkles } from "lucide-react";

import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui";
import { useColumnFill, useFillControls } from "@/hooks/use-column-fill";
import { getErrorMessage } from "@/lib/api-error";
import type { ColumnDef } from "@/types/tables";

/** A finished fill's line stays a day: long enough to be seen, not a standing banner. */
const SHOWN_FOR_MS = 24 * 60 * 60 * 1000;

/**
 * One agent column's fill as it goes: how many cells are written of how many,
 * what it has cost, and Stop. A fill that stopped by itself - the budget, the
 * cap, the member it runs as losing access - says why, for a day.
 */
export function ColumnFillStrip({
  tableId,
  column,
  canEdit,
}: {
  tableId: string;
  column: ColumnDef;
  canEdit: boolean;
}) {
  const t = useTranslations("tables.agentFill.strip");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const money = useMoney();
  // A minute's precision is plenty for a line that stays a day.
  const now = useNow({ updateInterval: 60_000 });
  const { data } = useColumnFill(tableId, column.id);
  const { stop } = useFillControls(tableId, column.id);
  const fill = data?.fill;
  if (!fill) return null;
  const running = fill.state === "running";
  const recent =
    fill.finished_at !== null && now.getTime() - Date.parse(fill.finished_at) < SHOWN_FOR_MS;
  const stoppedBy =
    fill.state === "stopped" && fill.stop_reason !== "asked" ? fill.stop_reason : null;
  if (!running && !(recent && (stoppedBy !== null || fill.review > 0))) return null;
  const written = fill.filled + fill.review + fill.failed + fill.skipped;

  return (
    <div
      role="status"
      className="bg-muted/50 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border px-3 py-2 text-sm"
    >
      <Sparkles className="text-muted-foreground size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">
        {running
          ? t("running", { column: column.label, written, total: fill.total })
          : stoppedBy !== null
            ? t(`stopped.${stoppedBy}`, { column: column.label })
            : t("done", { column: column.label })}
        {fill.review > 0 && (
          <span className="text-amber-600 dark:text-amber-400">
            {" · "}
            {t("review", { count: fill.review })}
          </span>
        )}
        {fill.failed > 0 && (
          <span className="text-destructive">
            {" · "}
            {t("failed", { count: fill.failed })}
          </span>
        )}
        <span className="text-muted-foreground">
          {" · "}
          {money.cost(fill.cost_usd, locale)}
        </span>
      </span>
      {stop.error != null && (
        <span className="text-destructive text-xs">{getErrorMessage(stop.error, tErrors)}</span>
      )}
      {running && canEdit && (
        <Button size="sm" variant="outline" disabled={stop.isPending} onClick={() => stop.mutate()}>
          {t("stop")}
        </Button>
      )}
    </div>
  );
}
