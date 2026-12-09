"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Checkbox, Input, Label } from "@/components/ui";
import { useTable } from "@/hooks/use-tables";
import {
  MAX_COLUMN_LIMIT,
  type ColumnDef,
  type KanbanConfig,
  type SprintConfig,
} from "@/types/tables";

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

type SprintDraft = Partial<SprintConfig> & { link_field: string };

function complete(draft: SprintDraft): SprintConfig | null {
  const { link_field, start_field, end_field, done_lanes, assignee_field } = draft;
  if (!start_field || !end_field || start_field === end_field || !done_lanes?.length) return null;
  return { link_field, start_field, end_field, done_lanes, assignee_field: assignee_field ?? null };
}

/**
 * Whether the board runs in sprints: the link to its table of sprints, their date
 * columns and the lanes that count as done. Saved once every part is chosen.
 */
function SprintSettings({
  columns,
  groupColumn,
  sprint,
  onChange,
}: {
  columns: ColumnDef[];
  groupColumn: ColumnDef;
  sprint: SprintConfig | null;
  onChange: (next: SprintConfig | null) => void;
}) {
  const t = useTranslations("tables.kanban.sprint.settings");
  const [draft, setDraft] = useState<SprintDraft | null>(sprint);
  const [seen, setSeen] = useState(sprint);
  if (seen !== sprint) {
    setSeen(sprint);
    setDraft(sprint);
  }
  const links = columns.filter((column) => column.type === "link" && column.link_table_id);
  const link = links.find((column) => column.id === draft?.link_field);
  const { table: sprints } = useTable(link?.link_table_id ?? null);
  const dates = (sprints?.columns ?? []).filter(
    (column) => !column.archived && column.type === "date",
  );
  const lanes = groupColumn.options.filter((option) => !option.archived);
  const update = (next: SprintDraft) => {
    setDraft(next);
    const ready = complete(next);
    if (ready) onChange(ready);
  };
  if (links.length === 0) {
    return <p className="text-muted-foreground text-xs">{t("noLink")}</p>;
  }
  return (
    <div className="flex flex-col gap-2" data-sprint-settings>
      <p className="text-muted-foreground pt-1 text-xs font-medium">{t("title")}</p>
      <ColumnPick
        label={t("link")}
        value={draft?.link_field ?? null}
        optional
        columns={links}
        onChange={(value) => {
          if (value === null) {
            setDraft(null);
            if (sprint !== null) onChange(null);
            return;
          }
          // The lane furthest right is usually the one where work ends.
          const last = lanes.at(-1);
          update({ link_field: value, done_lanes: last ? [last.id] : [] });
        }}
      />
      {draft && (
        <>
          <ColumnPick
            label={t("start")}
            value={draft.start_field ?? null}
            columns={dates}
            onChange={(value) => update({ ...draft, start_field: value ?? undefined })}
          />
          <ColumnPick
            label={t("end")}
            value={draft.end_field ?? null}
            columns={dates}
            onChange={(value) => update({ ...draft, end_field: value ?? undefined })}
          />
          <fieldset className="flex flex-col gap-1.5 text-xs">
            <legend className="text-muted-foreground mb-1">{t("done")}</legend>
            {lanes.map((option) => {
              const chosen = draft.done_lanes?.includes(option.id) ?? false;
              return (
                <label key={option.id} className="flex items-center gap-2">
                  <Checkbox
                    checked={chosen}
                    onCheckedChange={(checked) =>
                      update({
                        ...draft,
                        done_lanes:
                          checked === true
                            ? [...(draft.done_lanes ?? []), option.id]
                            : (draft.done_lanes ?? []).filter((lane) => lane !== option.id),
                      })
                    }
                  />
                  {option.label}
                </label>
              );
            })}
          </fieldset>
          <ColumnPick
            label={t("assignee")}
            value={draft.assignee_field ?? null}
            optional
            columns={columns.filter((column) => column.type === "user")}
            onChange={(value) => update({ ...draft, assignee_field: value })}
          />
        </>
      )}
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
      <SprintSettings
        columns={live}
        groupColumn={groupColumn}
        sprint={config.sprint ?? null}
        onChange={(sprint) => onChange({ ...config, sprint })}
      />
    </div>
  );
}
