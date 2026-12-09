"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Input, Label } from "@/components/ui";
import { MAX_COLUMN_LIMIT, type ColumnDef, type KanbanConfig } from "@/types/tables";

import { ColumnPick } from "./calendar/calendar-settings";

const ROW_TYPES = new Set(["single_select", "user", "agent"]);
const SUM_TYPES = new Set(["number", "integer", "rating"]);

/** One lane's limit, typed as a whole number and saved when the field is left. */
function LimitField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: number | undefined;
  onChange: (value: number | undefined) => void;
}) {
  const [draft, setDraft] = useState(value === undefined ? "" : String(value));
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    setSeen(value);
    setDraft(value === undefined ? "" : String(value));
  }
  const commit = () => {
    const parsed = Number.parseInt(draft, 10);
    const next =
      draft.trim() === "" || !Number.isFinite(parsed)
        ? undefined
        : Math.min(Math.max(parsed, 1), MAX_COLUMN_LIMIT);
    setDraft(next === undefined ? "" : String(next));
    if (next !== value) onChange(next);
  };
  return (
    <div className="flex items-center justify-between gap-3 text-xs">
      <Label className="text-muted-foreground min-w-0 truncate text-xs">{label}</Label>
      <Input
        type="number"
        inputMode="numeric"
        min={1}
        max={MAX_COLUMN_LIMIT}
        aria-label={label}
        className="h-8 w-20"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
        }}
      />
    </div>
  );
}

/**
 * What a board adds to its lanes: rows by a second column, a number column
 * summed per lane and row, and how many cards each lane should hold.
 */
export function KanbanSettings({
  columns,
  groupColumn,
  config,
  onChange,
}: {
  columns: ColumnDef[];
  groupColumn: ColumnDef;
  config: KanbanConfig;
  onChange: (next: KanbanConfig) => void;
}) {
  const t = useTranslations("tables.kanban.settings");
  const live = columns.filter((column) => !column.archived);
  const limits = config.column_limits ?? {};
  return (
    <div className="flex flex-col gap-2" data-kanban-settings>
      <ColumnPick
        label={t("rows")}
        value={config.swimlane_by ?? null}
        optional
        columns={live.filter(
          (column) => ROW_TYPES.has(column.type) && column.id !== groupColumn.id,
        )}
        onChange={(value) => onChange({ ...config, swimlane_by: value })}
      />
      <ColumnPick
        label={t("sum")}
        value={config.card_sum_field ?? null}
        optional
        columns={live.filter((column) => SUM_TYPES.has(column.type))}
        onChange={(value) => onChange({ ...config, card_sum_field: value })}
      />
      <p className="text-muted-foreground pt-1 text-xs font-medium">{t("limits")}</p>
      {groupColumn.options
        .filter((option) => !option.archived)
        .map((option) => (
          <LimitField
            key={option.id}
            label={option.label}
            value={limits[option.id]}
            onChange={(limit) => {
              const next = { ...limits };
              if (limit === undefined) delete next[option.id];
              else next[option.id] = limit;
              onChange({ ...config, column_limits: next });
            }}
          />
        ))}
    </div>
  );
}
