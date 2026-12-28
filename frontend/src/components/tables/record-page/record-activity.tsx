"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ArrowRight, History } from "lucide-react";
import { Button, ConfirmDialog, ListCard, ListCardEmpty } from "@/components/ui";
import { useRecordRevisions } from "@/hooks/use-record-page";
import { formatCellValue } from "@/lib/format-cell-value";
import { timeAgo } from "@/lib/utils";
import type {
  CellValue,
  ColumnDef,
  ColumnTypeName,
  RecordRead,
  RecordRevision,
} from "@/types/tables";
import { selectChips } from "../option-chip";
import { RecordSourceBadge } from "../record-source-badge";

/** Columns whose before and after are too long, or only ids, to quote in a line. */
const UNQUOTED: ReadonlySet<ColumnTypeName> = new Set(["long_text", "rich_text", "link"]);

/**
 * The record's changes, newest first: who or what made each, which cells it
 * changed and from what, with a way back to any earlier revision. A restore is
 * an ordinary edit, so it needs edit access and names the revision on screen.
 */
export function RecordActivity({
  tableId,
  record,
  columns,
  canEdit,
}: {
  tableId: string;
  record: RecordRead;
  columns: ColumnDef[];
  canEdit: boolean;
}) {
  const t = useTranslations("pages.tables.record.activity");
  const tTime = useTranslations("time");
  const tCells = useTranslations("tables.cells");
  const locale = useLocale();
  const { revisions, hasMore, loadOlder, isLoadingOlder, isLoading, error, refetch, restore } =
    useRecordRevisions(tableId, record.id);
  const [restoring, setRestoring] = useState<RecordRevision | null>(null);
  const byId = new Map(columns.map((column) => [column.id, column]));
  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  // A select's value in its option's colour and a person or agent as their
  // badge, as the grid draws them; anything else as the grid's text.
  const quote = (column: ColumnDef, value: CellValue | undefined) => {
    const empty =
      value === undefined ||
      value === null ||
      value === "" ||
      (Array.isArray(value) && value.length === 0);
    if (empty) return <span className="italic">{t("empty")}</span>;
    return (
      selectChips(column, value) ?? (
        <span className="text-foreground">
          {formatCellValue(column, value, boolLabel, locale) || t("empty")}
        </span>
      )
    );
  };

  return (
    <ListCard
      bare
      title={t("title")}
      counted={isLoading ? null : t("count", { count: revisions.length })}
      empty={!!error || (!isLoading && revisions.length === 0)}
    >
      {error ? (
        <ListCardEmpty error={error} onRetry={() => void refetch()} />
      ) : !isLoading && revisions.length === 0 ? (
        <ListCardEmpty icon={History} title={t("none")} />
      ) : (
        <ol className="divide-border divide-y">
          {revisions.map((revision) => {
            const changed = Object.keys({ ...revision.before, ...revision.after })
              .map((key) => byId.get(key))
              .filter((column): column is ColumnDef => column !== undefined);
            return (
              <li key={revision.revision} className="space-y-2 px-(--card-pad) py-3 text-sm">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <RecordSourceBadge source={revision.actor} fallback={t("unknown")} />
                  {revision.actor?.drafted_by_name && (
                    <span className="text-muted-foreground text-xs">
                      {t("draftedBy", { agent: revision.actor.drafted_by_name })}
                    </span>
                  )}
                  <span className="text-muted-foreground text-xs">
                    {revision.operation === "create"
                      ? t("created")
                      : revision.operation === "retype"
                        ? t("retyped")
                        : t("changed")}{" "}
                    · {timeAgo(revision.at, tTime, locale)}
                  </span>
                  <span className="text-muted-foreground ml-auto text-xs tabular-nums">
                    {t("revision", { revision: revision.revision })}
                  </span>
                </div>
                {revision.operation !== "create" && changed.length > 0 && (
                  <ul className="text-muted-foreground space-y-0.5 text-xs">
                    {changed.map((column) => (
                      <li key={column.id} className="flex min-w-0 flex-wrap items-center gap-2">
                        <span className="text-foreground font-medium">{column.label}</span>
                        {!UNQUOTED.has(column.type) && (
                          <>
                            <span className="min-w-0 line-through opacity-60">
                              {/* A type change's old value is of the old type: the
                                  column as it is now would show it as empty or an id. */}
                              {revision.before_text?.[column.id] !== undefined ? (
                                <span className="text-foreground">
                                  {revision.before_text[column.id]}
                                </span>
                              ) : (
                                quote(column, revision.before[column.id])
                              )}
                            </span>
                            <ArrowRight aria-label={t("to")} className="size-3 shrink-0" />
                            <span className="min-w-0">
                              {quote(column, revision.after[column.id])}
                            </span>
                          </>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                {canEdit && revision.revision < record.revision && (
                  <Button
                    variant="link"
                    size="sm"
                    className="h-auto p-0 text-xs"
                    onClick={() => setRestoring(revision)}
                  >
                    {t("restore")}
                  </Button>
                )}
              </li>
            );
          })}
          {hasMore && (
            <li className="px-(--card-pad) py-3">
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0 text-xs"
                disabled={isLoadingOlder}
                onClick={loadOlder}
              >
                {t("older")}
              </Button>
            </li>
          )}
        </ol>
      )}
      <ConfirmDialog
        open={restoring !== null}
        onOpenChange={(open) => !open && setRestoring(null)}
        title={t("restoreTitle", { revision: restoring?.revision ?? 0 })}
        description={t("restoreDescription")}
        confirmLabel={t("restore")}
        onConfirm={() => {
          if (restoring)
            restore.mutate({ revision: restoring.revision, expected: record.revision });
          setRestoring(null);
        }}
      />
    </ListCard>
  );
}
