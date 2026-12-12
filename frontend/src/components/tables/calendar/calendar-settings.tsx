"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import { useAllTables, useTableViews } from "@/hooks";
import type { CalendarConfig, CalendarLayer, ColumnDef } from "@/types/tables";

const NONE = "__none__";

export function ColumnPick({
  label,
  value,
  columns,
  optional,
  onChange,
}: {
  label: string;
  value: string | null;
  columns: ColumnDef[];
  optional?: boolean;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslations("tables.calendar.settings");
  return (
    <div className="flex items-center justify-between gap-3 text-xs">
      <Label className="text-muted-foreground text-xs">{label}</Label>
      <Select value={value ?? NONE} onValueChange={(next) => onChange(next === NONE ? null : next)}>
        <SelectTrigger className="h-8 w-40" aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {optional && <SelectItem value={NONE}>{t("none")}</SelectItem>}
          {columns.map((column) => (
            <SelectItem key={column.id} value={column.id}>
              {column.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

/** Another table's shared calendar view, to draw under this one. */
function ViewLayerPick({
  tableId,
  taken,
  onAdd,
}: {
  tableId: string;
  taken: ReadonlySet<string>;
  onAdd: (viewId: string) => void;
}) {
  const t = useTranslations("tables.calendar.settings");
  const { tables } = useAllTables();
  const [other, setOther] = useState<string | null>(null);
  const { views } = useTableViews(other, "calendar");
  const offered = views.filter((view) => !taken.has(view.id));
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select value={other ?? ""} onValueChange={setOther}>
        <SelectTrigger className="h-8 w-36 text-xs" aria-label={t("layerTable")}>
          <SelectValue placeholder={t("layerTable")} />
        </SelectTrigger>
        <SelectContent>
          {tables
            .filter((table) => table.id !== tableId)
            .map((table) => (
              <SelectItem key={table.id} value={table.id}>
                {table.name}
              </SelectItem>
            ))}
        </SelectContent>
      </Select>
      {other !== null && (
        <Select value="" onValueChange={onAdd} disabled={offered.length === 0}>
          <SelectTrigger className="h-8 w-36 text-xs" aria-label={t("layerView")}>
            <SelectValue placeholder={offered.length ? t("layerView") : t("noCalendars")} />
          </SelectTrigger>
          <SelectContent>
            {offered.map((view) => (
              <SelectItem key={view.id} value={view.id}>
                {view.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
    </div>
  );
}

/** Which columns place a calendar's records, and what is drawn under them. */
export function CalendarSettings({
  tableId,
  columns,
  config,
  layerNames,
  onChange,
}: {
  tableId: string;
  columns: ColumnDef[];
  config: CalendarConfig;
  /** What each view layer is called now, by its key, from the last read. */
  layerNames: ReadonlyMap<string, string>;
  onChange: (next: CalendarConfig) => void;
}) {
  const t = useTranslations("tables.calendar.settings");
  const tMode = useTranslations("tables.calendar.mode");
  const live = columns.filter((column) => !column.archived);
  const start = live.find((column) => column.id === config.date_field);
  const dated = live.filter((column) => column.type === "date" || column.type === "datetime");
  const has = (kind: CalendarLayer["kind"]) => config.layers.some((layer) => layer.kind === kind);
  const toggle = (kind: "my_tasks" | "agent_runs", on: boolean) =>
    onChange({
      ...config,
      layers: on
        ? [...config.layers, { kind }]
        : config.layers.filter((layer) => layer.kind !== kind),
    });
  const viewLayers = config.layers.flatMap((layer) => (layer.kind === "view" ? [layer] : []));
  return (
    <div className="flex flex-col gap-2" data-calendar-settings>
      <ColumnPick
        label={t("start")}
        value={config.date_field}
        columns={dated}
        onChange={(value) => value && onChange({ ...config, date_field: value, end_field: null })}
      />
      <ColumnPick
        label={t("end")}
        value={config.end_field}
        optional
        columns={dated.filter((column) => column.type === start?.type && column.id !== start.id)}
        onChange={(value) => onChange({ ...config, end_field: value })}
      />
      <ColumnPick
        label={t("title")}
        value={config.title_field}
        optional
        columns={live}
        onChange={(value) => onChange({ ...config, title_field: value })}
      />
      <ColumnPick
        label={t("colour")}
        value={config.color_by}
        optional
        columns={live.filter((column) => column.type === "single_select")}
        onChange={(value) => onChange({ ...config, color_by: value })}
      />
      <div className="flex items-center justify-between gap-3 text-xs">
        <Label className="text-muted-foreground text-xs">{t("opensIn")}</Label>
        <Select
          value={config.mode}
          onValueChange={(mode) => onChange({ ...config, mode: mode as CalendarConfig["mode"] })}
        >
          <SelectTrigger className="h-8 w-40" aria-label={t("opensIn")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(["month", "week", "day"] as const).map((mode) => (
              <SelectItem key={mode} value={mode}>
                {tMode(mode)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="text-muted-foreground mt-2 text-xs font-medium">{t("layers")}</p>
      {(["my_tasks", "agent_runs"] as const).map((kind) => (
        <label key={kind} className="flex items-center justify-between gap-3 text-xs">
          {t(kind === "my_tasks" ? "layerMyTasks" : "layerAgentRuns")}
          <Switch checked={has(kind)} onCheckedChange={(on) => toggle(kind, on)} />
        </label>
      ))}
      {viewLayers.map((layer) => (
        <div key={layer.view_id} className="flex items-center justify-between gap-2 text-xs">
          <span className="truncate">
            {layerNames.get(`view:${layer.view_id}`) || t("layerHidden")}
          </span>
          <Button
            variant="ghost"
            size="icon"
            className="size-6"
            aria-label={t("removeLayer")}
            onClick={() =>
              onChange({
                ...config,
                layers: config.layers.filter(
                  (item) => item.kind !== "view" || item.view_id !== layer.view_id,
                ),
              })
            }
          >
            <X className="size-3.5" aria-hidden />
          </Button>
        </div>
      ))}
      <ViewLayerPick
        tableId={tableId}
        taken={new Set(viewLayers.map((layer) => layer.view_id))}
        onAdd={(viewId) =>
          onChange({ ...config, layers: [...config.layers, { kind: "view", view_id: viewId }] })
        }
      />
    </div>
  );
}
