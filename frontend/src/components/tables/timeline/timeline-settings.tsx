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
import type { ColumnDef, TimelineConfig, TimelineScale } from "@/types/tables";

import { ColumnPick } from "../calendar/calendar-settings";

const OWNER_TYPES = new Set(["user", "multi_user", "agent", "multi_agent"]);
const PROGRESS_TYPES = new Set(["number", "integer", "rollup"]);

/** The date columns that have another of their own type to end at. */
export function timelineStarts(columns: ColumnDef[]): ColumnDef[] {
  const dated = columns.filter(
    (column) => !column.archived && (column.type === "date" || column.type === "datetime"),
  );
  return dated.filter((column) =>
    dated.some((other) => other.id !== column.id && other.type === column.type),
  );
}

/** Which columns draw a timeline's bars, group its rows and link what blocks what. */
export function TimelineSettings({
  tableId,
  columns,
  config,
  onChange,
}: {
  tableId: string;
  columns: ColumnDef[];
  config: TimelineConfig;
  onChange: (next: TimelineConfig) => void;
}) {
  const t = useTranslations("tables.timeline.settings");
  const tScale = useTranslations("tables.timeline.scale");
  const live = columns.filter((column) => !column.archived);
  const starts = timelineStarts(live);
  const ends = (start: ColumnDef | undefined) =>
    starts.filter((column) => column.type === start?.type && column.id !== start.id);
  const start = live.find((column) => column.id === config.start_field);
  const of = (types: ReadonlySet<string>) => live.filter((column) => types.has(column.type));
  const pick = (
    field: keyof Omit<TimelineConfig, "start_field" | "end_field" | "scale">,
    label: string,
    choices: ColumnDef[],
  ) => (
    <ColumnPick
      label={label}
      value={config[field]}
      optional
      columns={choices}
      onChange={(value) => onChange({ ...config, [field]: value })}
    />
  );
  return (
    <div className="flex flex-col gap-2" data-timeline-settings>
      <ColumnPick
        label={t("start")}
        value={config.start_field}
        columns={starts}
        onChange={(value) => {
          const next = starts.find((column) => column.id === value);
          const kept = ends(next).find((column) => column.id === config.end_field);
          // Every start offered has an end of its own type to fall back to.
          onChange({
            ...config,
            start_field: value as string,
            end_field: (kept ?? (ends(next)[0] as ColumnDef)).id,
          });
        }}
      />
      <ColumnPick
        label={t("end")}
        value={config.end_field}
        columns={ends(start)}
        onChange={(value) => onChange({ ...config, end_field: value as string })}
      />
      {pick("title_field", t("title"), live)}
      {pick(
        "group_by",
        t("group"),
        live.filter((column) => column.type === "single_select" || column.type === "link"),
      )}
      {pick("status_field", t("status"), of(new Set(["single_select"])))}
      {pick("owner_field", t("owner"), of(OWNER_TYPES))}
      {pick("progress_field", t("progress"), of(PROGRESS_TYPES))}
      {pick(
        "dependency_field",
        t("dependency"),
        live.filter((column) => column.type === "link" && column.link_table_id === tableId),
      )}
      {pick("line_field", t("line"), of(new Set(["boolean"])))}
      <div className="flex items-center justify-between gap-3 text-xs">
        <Label className="text-muted-foreground text-xs">{t("opensIn")}</Label>
        <Select
          value={config.scale}
          onValueChange={(scale) => onChange({ ...config, scale: scale as TimelineScale })}
        >
          <SelectTrigger className="h-8 w-40" aria-label={t("opensIn")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(["week", "month", "quarter"] as const).map((scale) => (
              <SelectItem key={scale} value={scale}>
                {tScale(scale)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="text-muted-foreground text-xs">{t("atRiskHint")}</p>
    </div>
  );
}
