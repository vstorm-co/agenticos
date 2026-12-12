"use client";

import { useLocale, useTranslations } from "next-intl";
import { CheckCheck, ExternalLink } from "lucide-react";

import {
  Button,
  ListCardEmpty,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import { useCellsToReview, useFillControls } from "@/hooks/use-column-fill";
import { getErrorMessage } from "@/lib/api-error";
import { recordCellText } from "@/lib/format-cell-value";
import type { ColumnDef } from "@/types/tables";

import { CellFillBadge } from "./cell-fill-badge";

/**
 * The cells of one agent column that wait on a person, opened from the review
 * notification's link or the fill's line (#3959 review): each record's answer
 * with why the agent was unsure and where it looked, to keep as it is or open
 * and correct; the cells it could not fill, to fill again.
 */
export function CellReviewSheet({
  tableId,
  column,
  columns,
  canEdit,
  onOpenChange,
  onOpenRecord,
}: {
  tableId: string;
  /** The agent column under review; `null` keeps the sheet closed. */
  column: ColumnDef | null;
  columns: ColumnDef[];
  canEdit: boolean;
  onOpenChange: (open: boolean) => void;
  onOpenRecord: (recordId: string) => void;
}) {
  const t = useTranslations("tables.agentFill.review");
  const tCells = useTranslations("tables.cells");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { records, hasMore, loadMore, isLoading, error, refetch, accept } = useCellsToReview(
    tableId,
    column?.id ?? null,
  );
  const { start } = useFillControls(tableId, column?.id ?? "");
  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  const first = columns.find((candidate) => !candidate.archived && candidate.id !== column?.id);
  const failed = column
    ? records.some((record) => record.cell_meta?.[column.id]?.state === "failed")
    : false;

  return (
    <Sheet open={column !== null} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full sm:w-[36rem]">
        <SheetHeader>
          <SheetTitle className="truncate">
            {t("title", { column: column?.label ?? "" })}
          </SheetTitle>
          <SheetClose onClick={() => onOpenChange(false)} />
        </SheetHeader>
        {column && (
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain p-5 sm:p-6">
            {error ? (
              <ListCardEmpty error={error} onRetry={() => void refetch()} />
            ) : !isLoading && records.length === 0 ? (
              <ListCardEmpty icon={CheckCheck} title={t("none")} />
            ) : (
              <ul
                className="divide-border divide-y"
                aria-label={t("title", { column: column.label })}
              >
                {records.map((record) => {
                  const meta = record.cell_meta?.[column.id];
                  const value = recordCellText(column, record, boolLabel, locale);
                  return (
                    <li
                      key={record.id}
                      className="space-y-1.5 py-3 text-sm"
                      data-review-record={record.id}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="min-w-0 flex-1 truncate font-medium">
                          {(first && recordCellText(first, record, boolLabel, locale)) ||
                            t("untitled")}
                        </span>
                        {meta && <CellFillBadge meta={meta} />}
                      </div>
                      <p className={value ? "text-foreground" : "text-muted-foreground italic"}>
                        {value || t("empty")}
                      </p>
                      {meta?.note && <p className="text-muted-foreground text-xs">{meta.note}</p>}
                      {meta && meta.sources.length > 0 && (
                        <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
                          {meta.sources.map((source) => (
                            <li key={source.url} className="min-w-0">
                              <a
                                href={source.url}
                                target="_blank"
                                rel="noopener noreferrer nofollow"
                                className="inline-flex max-w-56 items-center gap-1 underline-offset-2 hover:underline"
                              >
                                <span className="truncate">{source.title || source.url}</span>
                                <ExternalLink className="size-3 shrink-0" aria-hidden />
                              </a>
                            </li>
                          ))}
                        </ul>
                      )}
                      <div className="flex gap-3">
                        {canEdit && meta?.state === "needs_review" && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={accept.isPending}
                            onClick={() => accept.mutate(record.id)}
                          >
                            {t("keep")}
                          </Button>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => onOpenRecord(record.id)}>
                          {t(canEdit ? "correct" : "open")}
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
            {hasMore && (
              <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={loadMore}>
                {t("more")}
              </Button>
            )}
            {(accept.error ?? start.error) != null && (
              <p role="alert" className="text-destructive text-xs">
                {getErrorMessage(accept.error ?? start.error, tErrors)}
              </p>
            )}
          </div>
        )}
        {column && canEdit && failed && (
          <div className="border-border mt-auto border-t px-4 py-3">
            <Button
              size="sm"
              variant="outline"
              disabled={start.isPending}
              onClick={() => start.mutate({ refill: false, rest: false })}
            >
              {t("fillAgain")}
            </Button>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
