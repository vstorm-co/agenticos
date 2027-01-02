"use client";

import { useTranslations } from "next-intl";

import {
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { filterable } from "@/components/tables/record-filters";
import { useWorkflowTable } from "@/hooks";
import { UNSORTABLE_TYPES, type ColumnDef } from "@/types/tables";

/**
 * A record filter's column, chosen by name from the step's own table rather than
 * typed as an id. Only live columns a filter can test are offered; until a table
 * is chosen there is nothing to choose from. `onPick` hands back the whole column,
 * so the caller can start the row afresh for it.
 */
export function FilterColumnField({
  id,
  tableId,
  value,
  error,
  disabled,
  onPick,
}: {
  id: string;
  tableId: string | null;
  value: unknown;
  error?: string;
  disabled?: boolean;
  onPick: (column: ColumnDef) => void;
}) {
  const t = useTranslations("workflows");
  const { table } = useWorkflowTable(tableId);
  const columns = table?.columns.filter((column) => !column.archived && filterable(column)) ?? [];
  const savedId = typeof value === "string" && value !== "" ? value : null;
  const unavailable = savedId !== null && !columns.some((column) => column.id === savedId);
  const savedColumn = table?.columns.find((column) => column.id === savedId);
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{t("nodeFormFilterColumn")}</Label>
      <Select
        value={typeof value === "string" ? value : ""}
        onValueChange={(columnId) => {
          const column = columns.find((entry) => entry.id === columnId);
          if (column !== undefined) onPick(column);
        }}
        disabled={disabled || tableId === null || table === null}
      >
        <SelectTrigger
          id={id}
          aria-invalid={error !== undefined}
          aria-describedby={error === undefined ? undefined : `${id}-error`}
        >
          <SelectValue
            placeholder={
              tableId === null
                ? t("nodeFormFilterColumnNoTable")
                : t("nodeFormFilterColumnPlaceholder")
            }
          />
        </SelectTrigger>
        <SelectContent>
          {unavailable && (
            <SelectItem value={savedId} disabled>
              {savedColumn?.label ?? savedId}
            </SelectItem>
          )}
          {columns.map((column) => (
            <SelectItem key={column.id} value={column.id}>
              {column.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {error !== undefined && (
        <p id={`${id}-error`} className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
    </div>
  );
}

/** Save the stable column id even when the draft started with a label. */
export function SortColumnField({
  tableId,
  value,
  disabled,
  error,
  onChange,
}: {
  tableId: string | null;
  value: unknown;
  disabled?: boolean;
  error?: string;
  onChange: (value: string) => void;
}) {
  const t = useTranslations("workflows");
  const { table } = useWorkflowTable(tableId);
  const columns =
    table?.columns.filter((column) => !column.archived && !UNSORTABLE_TYPES.has(column.type)) ?? [];
  const saved = (typeof value === "string" && value.trim()) || "created_at";
  const timestamp = saved === "created_at" || saved === "updated_at";
  const column = timestamp
    ? undefined
    : (columns.find((item) => item.id === saved) ??
      columns.find((item) => item.label.toLowerCase() === saved.toLowerCase()));
  return (
    <div className="space-y-2">
      <Label htmlFor="cfg-sort-by">{t("nodeSortBy")}</Label>
      <Select value={column?.id ?? saved} onValueChange={onChange} disabled={disabled}>
        <SelectTrigger
          id="cfg-sort-by"
          aria-invalid={error !== undefined}
          aria-describedby={error === undefined ? undefined : "cfg-sort-by-error"}
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="created_at">{t("nodeSortCreated")}</SelectItem>
          <SelectItem value="updated_at">{t("nodeSortUpdated")}</SelectItem>
          {!timestamp && !column && (
            <SelectItem value={saved} disabled>
              {saved}
            </SelectItem>
          )}
          {columns.map((item) => (
            <SelectItem key={item.id} value={item.id}>
              {item.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {error !== undefined && (
        <p id="cfg-sort-by-error" className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
    </div>
  );
}
