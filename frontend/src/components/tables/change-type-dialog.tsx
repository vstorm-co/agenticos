"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useSchemaPreview } from "@/hooks/use-schema-preview";
import { getErrorMessage } from "@/lib/api-error";
import { readerTimeZone } from "@/lib/calendar-dates";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import { COLUMN_CONVERSIONS, COLUMN_TYPES } from "@/types/tables";
import type { ColumnDef, ColumnTypeName, SchemaUpdate, TableRead } from "@/types/tables";

import { ColumnTypeIcon } from "./column-type-icon";
import { retypedColumns } from "./column-inputs";
import { TypeChangeSummary, blockedBy } from "./type-change-summary";

/**
 * A new type for one column, offered only where its values can read as one, with
 * what the change does to them before anything is written: how many are rewritten,
 * a few examples, and the values that do not convert, which the person empties
 * or keeps by not changing the type.
 */
export function ChangeTypeDialog({
  table,
  column,
  onOpenChange,
  onChange,
  isSaving,
  error,
}: {
  table: TableRead;
  /** The column being retyped; `null` keeps the dialog closed. */
  column: ColumnDef | null;
  onOpenChange: (open: boolean) => void;
  onChange: (change: SchemaUpdate) => void;
  isSaving: boolean;
  error: unknown;
}) {
  const t = useTranslations("tables.typeChange");
  const tTypes = useTranslations("tables.schema.types");
  const tErrors = useTranslations("errors");
  const [type, setType] = useState<ColumnTypeName | null>(null);
  const [cleared, setCleared] = useState(false);
  const [seen, setSeen] = useState(column);
  if (column !== seen) {
    setSeen(column);
    setType(null);
    setCleared(false);
  }

  const reachable = column
    ? COLUMN_TYPES.filter((name) => COLUMN_CONVERSIONS[column.type].includes(name))
    : [];
  const change = useMemo<SchemaUpdate | null>(
    () =>
      column && type
        ? {
            expected_version: table.schema_version,
            columns: retypedColumns(table.columns, new Map([[column.id, type]])),
            time_zone: readerTimeZone(),
          }
        : null,
    [column, type, table.columns, table.schema_version],
  );
  const preview = useSchemaPreview(table.id, change);
  const summary = preview.data?.columns.find((item) => item.column_id === column?.id) ?? null;
  const blocked =
    summary === null || blockedBy([summary], cleared ? new Set([summary.column_id]) : new Set());

  return (
    <Dialog open={column !== null} onOpenChange={onOpenChange}>
      <DialogContent className={DIALOG_FORM}>
        <DialogHeader>
          <DialogTitle>{t("title", { column: column?.label ?? "" })}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (change === null || blocked || column === null) return;
            onChange({ ...change, clear_unconvertible: cleared ? [column.id] : [] });
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="change-column-type">{t("newType")}</Label>
            <Select
              value={type ?? ""}
              onValueChange={(next) => {
                setType(next as ColumnTypeName);
                setCleared(false);
              }}
            >
              <SelectTrigger id="change-column-type">
                <SelectValue placeholder={t("pick")} />
              </SelectTrigger>
              <SelectContent>
                {reachable.map((name) => (
                  <SelectItem key={name} value={name}>
                    <span className="inline-flex items-center gap-2">
                      <ColumnTypeIcon type={name} />
                      {tTypes(name)}
                    </span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {preview.isLoading && <p className="text-muted-foreground text-xs">{t("reading")}</p>}
          {preview.error != null && (
            <p className="text-destructive text-xs">{getErrorMessage(preview.error, tErrors)}</p>
          )}
          {summary && (
            <TypeChangeSummary preview={summary} cleared={cleared} onClearedChange={setCleared} />
          )}
          {error != null && (
            <p className="text-destructive text-xs">{getErrorMessage(error, tErrors)}</p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={isSaving || blocked}>
              {t("confirm")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
