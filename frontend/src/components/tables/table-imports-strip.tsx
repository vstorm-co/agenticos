"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { FileUp, X } from "lucide-react";

import { Button, Progress } from "@/components/ui";
import { unfinished, useStopImport, useTableImports } from "@/hooks/use-table-imports";
import { getErrorMessage } from "@/lib/api-error";
import { formatBytes } from "@/lib/utils";
import type { TableImport } from "@/types/tables";

/** How long an ended import stays on the table, unless dismissed sooner. */
const ENDED_SHOWN_MS = 24 * 60 * 60 * 1000;
const DISMISSED = "table-import-dismissed:";

const dismissedHere = (id: string) =>
  typeof window !== "undefined" && window.localStorage.getItem(DISMISSED + id) !== null;

/** What an ended import did: rows added, updated and refused, why it stopped, and the refusals. */
export function ImportOutcome({ item }: { item: TableImport }) {
  const t = useTranslations("tables.import");
  return (
    <div className="space-y-1.5 text-sm">
      <p>{t("created", { count: item.created })}</p>
      {item.updated > 0 && <p>{t("updated", { count: item.updated })}</p>}
      {item.stop_reason !== null && (
        <p className="text-destructive">{t(`stopped.${item.stop_reason}`)}</p>
      )}
      {item.refused > 0 && (
        <div className="space-y-1.5">
          <p className="text-destructive">{t("failed", { count: item.refused })}</p>
          <ul className="border-border max-h-60 space-y-1 overflow-y-auto rounded-lg border p-2 text-xs">
            {/* A refused row's reason is the server's account of that line, not a caught error. */}
            {item.failures.map((row) => (
              <li key={row.line}>
                <span className="text-muted-foreground tabular-nums">
                  {t("line", { line: row.line })}
                </span>{" "}
                {row.message}
              </li>
            ))}
          </ul>
          {/* The server keeps the first refusals; the count says how many more there were. */}
          {item.refused > item.failures.length && (
            <p className="text-muted-foreground text-xs">
              {t("more", { count: item.refused - item.failures.length })}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * The table's background imports, above its records: one uploading or running
 * with its progress and **Stop**, and one that ended in the last day with what it
 * did, until dismissed. Read again every two seconds while one is unfinished, so
 * a person who closed the import, or the tab, finds it here.
 */
export function TableImportsStrip({ tableId, canEdit }: { tableId: string; canEdit: boolean }) {
  const t = useTranslations("tables.import");
  const tErrors = useTranslations("errors");
  const tCommon = useTranslations("common");
  const imports = useTableImports(tableId);
  const data = imports.data;
  const stop = useStopImport(tableId);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(new Set());
  const [details, setDetails] = useState<string | null>(null);
  // When the table was opened: an import that ended a day before that is history.
  const [openedAt] = useState(() => Date.now());
  const shown = (data?.imports ?? []).filter(
    (item) =>
      unfinished(item) ||
      (item.finished_at !== null &&
        openedAt - Date.parse(item.finished_at) < ENDED_SHOWN_MS &&
        !dismissed.has(item.id) &&
        !dismissedHere(item.id)),
  );
  // A failed first read is not "no imports": one may be running, and nothing
  // polls until a read succeeds, so say so and offer the read again.
  if (imports.isError && data === undefined) {
    return (
      <div
        className="text-destructive flex flex-wrap items-center gap-x-2 gap-y-1 px-4 pt-2.5 text-xs"
        data-table-imports
        role="alert"
      >
        <span className="min-w-0 flex-1">{getErrorMessage(imports.error, tErrors)}</span>
        <Button
          size="sm"
          variant="ghost"
          className="h-6 px-2 text-xs"
          disabled={imports.isFetching}
          onClick={() => void imports.refetch()}
        >
          {tCommon("retry")}
        </Button>
      </div>
    );
  }
  if (shown.length === 0) return null;

  const dismiss = (id: string) => {
    window.localStorage.setItem(DISMISSED + id, "1");
    setDismissed(new Set([...dismissed, id]));
  };

  return (
    <div className="space-y-2 px-4 pt-2.5" data-table-imports>
      {shown.map((item) => {
        const running = unfinished(item);
        const percent =
          item.state === "uploading"
            ? (item.received_bytes / item.size_bytes) * 100
            : (item.offset / item.size_bytes) * 100;
        return (
          <div key={item.id} className="text-muted-foreground space-y-1.5 text-xs">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <FileUp
                aria-hidden="true"
                className={running ? "size-3.5 shrink-0 animate-pulse" : "size-3.5 shrink-0"}
              />
              <span className="min-w-0 flex-1">
                {item.state === "uploading"
                  ? t("strip.uploading", {
                      file: item.file_name,
                      sent: formatBytes(item.received_bytes),
                      total: formatBytes(item.size_bytes),
                    })
                  : item.state === "running"
                    ? t("strip.running", {
                        file: item.file_name,
                        rows: item.rows,
                        created: item.created,
                        refused: item.refused,
                      })
                    : t(item.state === "done" ? "strip.done" : "strip.stopped", {
                        file: item.file_name,
                        created: item.created + item.updated,
                        refused: item.refused,
                      })}
              </span>
              {running && canEdit && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-6 px-2 text-xs"
                  disabled={stop.isPending}
                  onClick={() => stop.mutate(item.id)}
                >
                  {t("strip.stop")}
                </Button>
              )}
              {!running && (
                <>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-6 px-2 text-xs"
                    aria-expanded={details === item.id}
                    onClick={() => setDetails(details === item.id ? null : item.id)}
                  >
                    {t("strip.details")}
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="size-6"
                    aria-label={t("strip.dismiss")}
                    onClick={() => dismiss(item.id)}
                  >
                    <X aria-hidden="true" className="size-3.5" />
                  </Button>
                </>
              )}
            </div>
            {running && <Progress value={percent} className="h-1" />}
            {details === item.id && <ImportOutcome item={item} />}
          </div>
        );
      })}
      {stop.error && (
        <p className="text-destructive text-xs">{getErrorMessage(stop.error, tErrors)}</p>
      )}
    </div>
  );
}
