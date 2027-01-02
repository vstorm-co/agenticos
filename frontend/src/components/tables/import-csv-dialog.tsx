"use client";

import { useId, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Upload } from "lucide-react";

import { type CellProblem, type CsvRead, readCell, readCsvFile } from "./csv-cells";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Progress,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { qk } from "@/lib/query-keys";
import {
  batchRefusal,
  createRecords,
  listImports,
  startImport,
  stopImport,
} from "@/lib/tables-api";
import { formatBytes } from "@/lib/utils";
import { sendParts, unfinished, useTableImports } from "@/hooks/use-table-imports";
import { ImportOutcome } from "./table-imports-strip";
import { useAuthStore } from "@/stores/auth-store";
import type { CellValue, ColumnDef, RecordCreate, TableImport, TableImports } from "@/types/tables";

/** Records sent in one request: the service's batch limit. */
const BATCH = 200;
const SKIP = "__skip__";
const EXTERNAL_ID = "__external_id__";
/** Failures listed on screen; the count says how many more there were. */
const SHOWN_FAILURES = 50;

interface Failure {
  /** The row's line in the file, the header being line 1. */
  line: number;
  reason: string;
}

type Step =
  | { name: "pick"; error: string | null }
  | ({ name: "map"; fileName: string; file: File } & CsvRead)
  | { name: "importing"; done: number; total: number }
  | { name: "done"; created: number; updated: number; failures: Failure[] }
  // A large file: its parts going to the server, then the server importing it.
  | { name: "uploading"; sent: number; total: number }
  | { name: "background"; importId: string };

/** A file read before the dialog opened, and where each of its columns goes. */
export interface CsvPreset extends CsvRead {
  fileName: string;
  file: File;
  /** The column id each header goes to, in header order; null for one not imported. */
  mapping: (string | null)[];
}

/** The table column a file's header goes to by default: the one of the same name, if any. */
function guess(header: string, columns: ColumnDef[]): string {
  const name = header.trim().toLowerCase();
  if (name === "external_id" || name === "external id") return EXTERNAL_ID;
  return columns.find((column) => column.label.trim().toLowerCase() === name)?.id ?? SKIP;
}

/**
 * Which file an unfinished upload was sent from, kept in this browser: the server
 * knows only the name and the size, and an edited file of the same length would
 * otherwise go on from the old one's parts, joining two versions of it.
 */
const sentFrom = (importId: string) => `table-import:${importId}`;
const fileIdentity = (file: File) => `${file.name}\u0000${file.size}\u0000${file.lastModified}`;

function rememberFile(importId: string, file: File | null) {
  try {
    if (file) localStorage.setItem(sentFrom(importId), fileIdentity(file));
    else localStorage.removeItem(sentFrom(importId));
  } catch {
    // Storage refused: the upload still runs, it just cannot be resumed.
  }
}

function sentFromThisFile(importId: string, file: File): boolean {
  try {
    return localStorage.getItem(sentFrom(importId)) === fileIdentity(file);
  } catch {
    return false;
  }
}

/**
 * Records from a CSV file: pick it, say which column each of its columns goes
 * to, and import - a batch at a time, so a file of thousands never holds one
 * request open, with the progress in view and every row that did not make it
 * listed with its line and the reason.
 *
 * A cell that cannot be read as its column's type fails its row before anything
 * is sent; the service then refuses what it refuses (a taken external id, a
 * table that is full), one row at a time rather than the whole file. Each record
 * created is the member's own write, so a table trigger starts for it.
 *
 * A file over `BACKGROUND_FROM_BYTES` is not read here past its first rows: it
 * is sent to the server in parts, retried when a part fails, and imported there
 * a batch at a time, so its progress shows on the table after this closes. An
 * upload of the same file the member left unfinished picks up where it stopped.
 */
export function ImportCsvDialog({
  tableId,
  columns,
  open,
  onOpenChange,
  preset,
}: {
  tableId: string;
  /** The table's live columns - where a file's columns can go. */
  columns: ColumnDef[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** A file already read and mapped, to open on: the table was just made from it. */
  preset?: CsvPreset;
}) {
  const t = useTranslations("tables.import");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const meId = useAuthStore((state) => state.user?.id ?? null);
  const imports = useTableImports(tableId, open);
  const capacity = imports.data;
  const [step, setStep] = useState<Step>(
    preset ? { name: "map", ...preset } : { name: "pick", error: null },
  );
  const [mapping, setMapping] = useState<string[]>(
    preset?.mapping.map((target) => target ?? SKIP) ?? [],
  );
  // A file imported again: a row whose external id the table holds updates that
  // record rather than being refused as taken. Meaningful only with that column.
  const [updateExisting, setUpdateExisting] = useState(false);
  const mappingErrorId = useId();
  const assigned = new Set<string>();
  const duplicates = new Set<string>();
  for (const target of mapping) {
    if (target === SKIP) continue;
    if (assigned.has(target)) duplicates.add(target);
    assigned.add(target);
  }
  const byExternalId = mapping.includes(EXTERNAL_ID);

  // An upload goes on with the dialog closed, while the tab stays open; its
  // progress is the table's. Only rows sent from here hold it open.
  const close = (next: boolean) => {
    if (step.name === "importing") return;
    if (!next) setStep({ name: "pick", error: null });
    onOpenChange(next);
  };

  /** Send a large file's parts, from where an earlier upload of it stopped if one did. */
  const upload = async (started: TableImport, file: File) => {
    setStep({ name: "uploading", sent: started.received_bytes, total: file.size });
    try {
      const sent = await sendParts(tableId, started, file, (received) =>
        setStep({ name: "uploading", sent: received, total: file.size }),
      );
      rememberFile(sent.id, null);
      setStep({ name: "background", importId: sent.id });
    } catch (error) {
      setStep({ name: "pick", error: getErrorMessage(error, tErrors) });
    }
    await queryClient.invalidateQueries({ queryKey: qk.tables.imports(tableId) });
  };

  const pick = async (file: File) => {
    const read = await readCsvFile(file);
    if (read === null) {
      setStep({ name: "pick", error: t("empty") });
      return;
    }
    if (!read.whole) {
      // Read now if the dialog has not yet: what it says decides the next step.
      let known: TableImports;
      try {
        known = await queryClient.ensureQueryData({
          queryKey: qk.tables.imports(tableId),
          queryFn: () => listImports(tableId),
        });
      } catch (error) {
        setStep({ name: "pick", error: getErrorMessage(error, tErrors) });
        return;
      }
      if (file.size > known.max_bytes) {
        setStep({ name: "pick", error: t("tooLarge", { max: formatBytes(known.max_bytes) }) });
        return;
      }
      const left = known.imports.find(
        (item) =>
          item.state === "uploading" &&
          item.created_by === meId &&
          item.file_name === file.name &&
          item.size_bytes === file.size,
      );
      if (left && sentFromThisFile(left.id, file)) {
        void upload(left, file);
        return;
      }
      if (left) {
        // Not provably the same file: its parts would join another version's, so
        // the old upload stops and this one starts again from its mapping.
        try {
          await stopImport(tableId, left.id);
        } catch (error) {
          setStep({ name: "pick", error: getErrorMessage(error, tErrors) });
          return;
        }
        rememberFile(left.id, null);
        await queryClient.invalidateQueries({ queryKey: qk.tables.imports(tableId) });
      }
    }
    setMapping(read.headers.map((header) => guess(header, columns)));
    setStep({ name: "map", fileName: file.name, file, ...read });
  };

  /** Hand a large file to the server: where its columns go, then its parts. */
  const runInBackground = async (file: File, delimiter: CsvRead["delimiter"]) => {
    let started: TableImport;
    try {
      started = await startImport(tableId, {
        file_name: file.name,
        size_bytes: file.size,
        delimiter,
        mapping: mapping.map((target) =>
          target === SKIP ? null : target === EXTERNAL_ID ? "external_id" : target,
        ),
        update_existing: updateExisting && byExternalId,
        time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      });
    } catch (error) {
      setStep({ name: "pick", error: getErrorMessage(error, tErrors) });
      return;
    }
    rememberFile(started.id, file);
    await upload(started, file);
  };

  const byId = new Map(columns.map((column) => [column.id, column]));
  const problemText = (column: ColumnDef, problem: CellProblem) =>
    t("cellProblem", { column: column.label, problem: t(`problem.${problem}`) });

  /** One row as a record, or why it cannot be one. */
  const toRecord = (row: string[]): { record: RecordCreate } | { reason: string } => {
    const values: Record<string, CellValue> = {};
    let externalId: string | null = null;
    for (const [at, target] of mapping.entries()) {
      const raw = row[at] ?? "";
      if (target === SKIP) continue;
      if (target === EXTERNAL_ID) {
        externalId = raw.trim() || null;
        continue;
      }
      const column = byId.get(target) as ColumnDef;
      const read = readCell(column, raw);
      if ("problem" in read) return { reason: problemText(column, read.problem) };
      if (read.value !== null) values[column.id] = read.value;
    }
    return { record: { external_id: externalId, values } };
  };

  const run = async (rows: string[][]) => {
    if (duplicates.size === 0) {
      const failures: Failure[] = [];
      const ready: { line: number; record: RecordCreate }[] = [];
      // Batches cannot see each other's rows, so a repeated id is caught across the file here.
      const firstLine = new Map<string, number>();
      rows.forEach((row, index) => {
        const line = index + 2;
        const read = toRecord(row);
        if ("reason" in read) {
          failures.push({ line, reason: read.reason });
          return;
        }
        const id = read.record.external_id;
        const earlier = id ? firstLine.get(id) : undefined;
        if (earlier !== undefined) {
          failures.push({ line, reason: t("repeatedExternalId", { line: earlier }) });
          return;
        }
        if (id) firstLine.set(id, line);
        ready.push({ line, record: read.record });
      });
      let created = 0;
      let updated = 0;
      let asOf: string | undefined;
      setStep({ name: "importing", done: 0, total: ready.length });
      for (let start = 0; start < ready.length; start += BATCH) {
        const batch = ready.slice(start, start + BATCH);
        try {
          const result = await createRecords(
            tableId,
            batch.map((entry) => entry.record),
            updateExisting && byExternalId,
            asOf,
          );
          asOf ??= result.as_of;
          created += result.created;
          updated += result.updated ?? 0;
          for (const failure of result.failed) {
            failures.push({
              line: (batch[failure.index] as (typeof batch)[number]).line,
              reason: getErrorMessage(batchRefusal(failure), tErrors),
            });
          }
        } catch (error) {
          // A refusal of the whole batch - a rate limit, the table archived - stops
          // the import there: every row not yet sent is listed, not guessed at.
          const reason = getErrorMessage(error, tErrors);
          for (const entry of ready.slice(start)) failures.push({ line: entry.line, reason });
          break;
        }
        setStep({
          name: "importing",
          done: Math.min(start + BATCH, ready.length),
          total: ready.length,
        });
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) }),
        // Imported records can start an agent column's fill.
        queryClient.invalidateQueries({ queryKey: qk.tables.fills(tableId) }),
      ]);
      failures.sort((a, b) => a.line - b.line);
      setStep({ name: "done", created, updated, failures });
    }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className={`${DIALOG_COLUMN} ${DIALOG_FORM}`}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>

        <div className={`${DIALOG_BODY} space-y-4`}>
          {step.name === "pick" && (
            <div className="space-y-2">
              <label className="border-border hover:bg-accent/40 flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed px-4 py-10 text-center text-sm">
                <Upload aria-hidden="true" className="text-muted-foreground size-5" />
                <span>{t("choose")}</span>
                <span className="text-muted-foreground text-xs">{t("chooseHint")}</span>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  className="sr-only"
                  aria-label={t("choose")}
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    if (file) void pick(file);
                  }}
                />
              </label>
              {step.error !== null && <p className="text-destructive-ink text-sm">{step.error}</p>}
            </div>
          )}

          {step.name === "map" && (
            <div className="space-y-3">
              <p className="text-muted-foreground text-sm">
                {step.whole
                  ? t("found", { file: step.fileName, count: step.rows.length })
                  : t("foundLarge", { file: step.fileName, size: formatBytes(step.file.size) })}
              </p>
              {!step.whole && capacity && (
                <p className="text-muted-foreground text-sm">
                  {t("capacity", {
                    free: Math.max(capacity.record_limit - capacity.records, 0),
                    limit: capacity.record_limit,
                  })}
                </p>
              )}
              <div className="border-border divide-border divide-y rounded-lg border">
                {step.headers.map((header, at) => (
                  <div
                    key={at}
                    className="flex flex-col items-stretch gap-2 px-3 py-3 sm:flex-row sm:items-center sm:gap-3"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium">{header || t("unnamed")}</p>
                      <p className="text-muted-foreground truncate text-xs">
                        {step.rows
                          .slice(0, 3)
                          .map((row) => row[at] ?? "")
                          .join(" · ")}
                      </p>
                    </div>
                    <Select
                      value={mapping[at] ?? SKIP}
                      onValueChange={(next) =>
                        setMapping(mapping.map((target, index) => (index === at ? next : target)))
                      }
                    >
                      <SelectTrigger
                        className="w-full sm:w-48"
                        aria-label={t("mapTo", { header })}
                        aria-invalid={duplicates.has(mapping[at] ?? SKIP)}
                        aria-describedby={
                          duplicates.has(mapping[at] ?? SKIP) ? mappingErrorId : undefined
                        }
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={SKIP}>{t("skip")}</SelectItem>
                        <SelectItem value={EXTERNAL_ID}>{t("externalId")}</SelectItem>
                        {columns.map((column) => (
                          <SelectItem key={column.id} value={column.id}>
                            {column.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                ))}
              </div>
            </div>
          )}

          {step.name === "map" && duplicates.size > 0 && (
            <p id={mappingErrorId} role="alert" className="text-destructive-ink text-sm">
              {t("duplicateMapping")}
            </p>
          )}

          {step.name === "map" && byExternalId && (
            <label className="flex items-start gap-2 text-sm">
              <Checkbox
                checked={updateExisting}
                onCheckedChange={(on) => setUpdateExisting(on === true)}
                className="mt-0.5"
              />
              <span>
                {t("updateExisting")}
                <span className="text-muted-foreground block text-xs">
                  {t("updateExistingHint")}
                </span>
              </span>
            </label>
          )}

          {step.name === "importing" && (
            <div className="space-y-2 py-4">
              <Progress value={step.total === 0 ? 100 : (step.done / step.total) * 100} />
              <p className="text-muted-foreground text-center text-sm tabular-nums">
                {t("progress", { done: step.done, total: step.total })}
              </p>
            </div>
          )}

          {step.name === "uploading" && (
            <div className="space-y-2 py-4">
              <Progress value={(step.sent / step.total) * 100} />
              <p className="text-muted-foreground text-center text-sm tabular-nums">
                {t("uploading", { sent: formatBytes(step.sent), total: formatBytes(step.total) })}
              </p>
              <p className="text-muted-foreground text-center text-xs">{t("uploadingHint")}</p>
            </div>
          )}

          {step.name === "background" && (
            <BackgroundProgress
              item={capacity?.imports.find((item) => item.id === step.importId)}
            />
          )}

          {step.name === "done" && (
            <div className="space-y-3">
              <p className="text-sm">{t("created", { count: step.created })}</p>
              {step.updated > 0 && (
                <p className="text-sm">{t("updated", { count: step.updated })}</p>
              )}
              {step.failures.length > 0 && (
                <div className="space-y-2">
                  <p className="text-destructive-ink text-sm">
                    {t("failed", { count: step.failures.length })}
                  </p>
                  <ul className="border-border max-h-60 space-y-1 overflow-y-auto rounded-lg border p-2 text-xs">
                    {step.failures.slice(0, SHOWN_FAILURES).map((failure) => (
                      <li key={failure.line}>
                        <span className="text-muted-foreground tabular-nums">
                          {t("line", { line: failure.line })}
                        </span>{" "}
                        {failure.reason}
                      </li>
                    ))}
                  </ul>
                  {step.failures.length > SHOWN_FAILURES && (
                    <p className="text-muted-foreground text-xs">
                      {t("more", { count: step.failures.length - SHOWN_FAILURES })}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
        <DialogFooter>
          {step.name === "map" && (
            <>
              <Button variant="outline" onClick={() => setStep({ name: "pick", error: null })}>
                {t("back")}
              </Button>
              <Button
                disabled={duplicates.size > 0 || mapping.every((target) => target === SKIP)}
                onClick={() =>
                  void (step.whole ? run(step.rows) : runInBackground(step.file, step.delimiter))
                }
              >
                {step.whole ? t("import", { count: step.rows.length }) : t("importLarge")}
              </Button>
            </>
          )}
          {step.name !== "map" && step.name !== "importing" && (
            <Button variant="outline" onClick={() => close(false)}>
              {t("close")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** What the server has made of a large file so far; the table shows the same once this closes. */
function BackgroundProgress({ item }: { item: TableImport | undefined }) {
  const t = useTranslations("tables.import");
  if (item && !unfinished(item)) return <ImportOutcome item={item} />;
  return (
    <div className="space-y-2 py-4">
      <Progress value={item ? (item.offset / item.size_bytes) * 100 : 0} />
      <p className="text-muted-foreground text-center text-sm tabular-nums">
        {item
          ? t("backgroundProgress", { rows: item.rows, created: item.created })
          : t("backgroundQueued")}
      </p>
      <p className="text-muted-foreground text-center text-xs">{t("backgroundHint")}</p>
    </div>
  );
}
