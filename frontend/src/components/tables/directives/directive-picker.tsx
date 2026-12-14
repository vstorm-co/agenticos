"use client";

import { useId, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  NativeSelect,
} from "@/components/ui";
import { useAllTables, useTable } from "@/hooks/use-tables";
import { useTableViews } from "@/hooks/use-table-views";
import { recordCellText } from "@/lib/format-cell-value";
import { qk } from "@/lib/query-keys";
import {
  CHART_TYPES,
  DEFAULT_VIEW_ROWS,
  VIEW_LAYOUTS,
  directiveBlock,
  recordMention,
  type ChartType,
  type ViewLayout,
} from "@/lib/table-directives";
import { queryRecords } from "@/lib/tables-api";
import type { ColumnTypeName } from "@/types/tables";

export type PickedBlock = "view" | "chart" | "mention";

/** Columns a chart can group by: one readable value, or a few options, per record. */
const GROUPABLE: ReadonlySet<ColumnTypeName> = new Set([
  "text",
  "single_select",
  "multi_select",
  "boolean",
  "date",
  "user",
  "agent",
  "rating",
]);
const SUMMABLE: ReadonlySet<ColumnTypeName> = new Set(["number", "integer", "rating"]);

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  );
}

/** The Markdown a picked record is mentioned by, from a search of one table. */
function MentionStep({ tableId, onInsert }: { tableId: string; onInsert: (text: string) => void }) {
  const t = useTranslations("tables.directives.picker");
  const tCells = useTranslations("tables.cells");
  const locale = useLocale();
  const id = useId();
  const [search, setSearch] = useState("");
  const { table } = useTable(tableId);
  const query = { search: search.trim() || null, limit: 10 };
  const found = useQuery({
    queryKey: qk.tables.records(tableId, { mention: query }),
    queryFn: () => queryRecords(tableId, query),
  });
  const first = table?.columns.find((column) => !column.archived);
  const boolLabel = (value: boolean) => (value ? tCells("true") : tCells("false"));
  return (
    <Field id={id} label={t("record")}>
      <Input
        id={id}
        value={search}
        placeholder={t("searchRecords")}
        onChange={(event) => setSearch(event.target.value)}
      />
      <ul className="max-h-60 overflow-y-auto">
        {(found.data?.items ?? []).map((record) => {
          const title = (first && recordCellText(first, record, boolLabel, locale)) || record.id;
          return (
            <li key={record.id}>
              <button
                type="button"
                className="hover:bg-muted w-full truncate rounded px-2 py-1.5 text-left text-sm"
                onClick={() => onInsert(recordMention(title, tableId, record.id))}
              >
                {title}
              </button>
            </li>
          );
        })}
        {found.data && found.data.items.length === 0 && (
          <li className="text-muted-foreground px-2 py-1.5 text-sm">{t("noRecords")}</li>
        )}
      </ul>
    </Field>
  );
}

/**
 * Choose what a `/` block shows - a table and its view, a chart, a record to
 * mention - and hand back the Markdown that writes it. `hostTableId` is the
 * table of the record being written, whose link columns elsewhere can narrow a
 * view to the records linking here.
 */
export function DirectivePicker({
  kind,
  hostTableId,
  onInsert,
  onClose,
  editorId,
}: {
  kind: PickedBlock;
  hostTableId?: string;
  onInsert: (text: string) => void;
  onClose: () => void;
  /** The editor that opened it: focus moving here stays within its edit. */
  editorId?: string;
}) {
  const t = useTranslations("tables.directives.picker");
  const tc = useTranslations("common");
  const base = useId();
  const ids = Object.fromEntries(
    ["table", "view", "layout", "links", "type", "group", "value", "title"].map((key) => [
      key,
      `${base}-${key}`,
    ]),
  ) as Record<"table" | "view" | "layout" | "links" | "type" | "group" | "value" | "title", string>;
  const { tables } = useAllTables();
  const [tableId, setTableId] = useState("");
  const [viewId, setViewId] = useState("");
  const [layout, setLayout] = useState<ViewLayout>("table");
  const [linksHere, setLinksHere] = useState(false);
  const [type, setType] = useState<ChartType>("bar");
  const [group, setGroup] = useState("");
  const [value, setValue] = useState("");
  const [title, setTitle] = useState("");
  const { table } = useTable(tableId || null);
  const { views } = useTableViews(tableId || null);
  const live = (table?.columns ?? []).filter((column) => !column.archived);
  const backLink = live.find(
    (column) => column.type === "link" && hostTableId && column.link_table_id === hostTableId,
  );
  const groupable = live.filter((column) => GROUPABLE.has(column.type));
  const summable = live.filter((column) => SUMMABLE.has(column.type));
  const chosenGroup = groupable.some((column) => column.id === group) ? group : groupable[0]?.id;

  const pick = (next: string) => {
    setTableId(next);
    setViewId("");
    setGroup("");
    setValue("");
    setLinksHere(false);
  };
  // Insert stays disabled until a table is chosen, and for a chart a column to group by.
  const insert = () => {
    if (kind === "view")
      onInsert(
        directiveBlock({
          kind: "view",
          table: tableId,
          view: viewId || null,
          layout,
          linksHere: linksHere && backLink ? backLink.id : null,
          limit: DEFAULT_VIEW_ROWS,
        }),
      );
    else if (kind === "chart" && chosenGroup)
      onInsert(
        directiveBlock({
          kind: "chart",
          table: tableId,
          type,
          group: chosenGroup,
          value: value || null,
          title: title.trim() || null,
        }),
      );
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md" data-editor-for={editorId}>
        <DialogHeader>
          <DialogTitle>{t(`title.${kind}`)}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <Field id={ids.table} label={t("table")}>
            <NativeSelect
              id={ids.table}
              value={tableId}
              onChange={(event) => pick(event.target.value)}
            >
              <option value="">{t("chooseTable")}</option>
              {tables.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </NativeSelect>
          </Field>
          {kind === "mention" && tableId && <MentionStep tableId={tableId} onInsert={onInsert} />}
          {kind === "view" && tableId && (
            <>
              <Field id={ids.view} label={t("view")}>
                <NativeSelect
                  id={ids.view}
                  value={viewId}
                  onChange={(event) => setViewId(event.target.value)}
                >
                  <option value="">{t("allRecords")}</option>
                  {views.map((view) => (
                    <option key={view.id} value={view.id}>
                      {view.name}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field id={ids.layout} label={t("layout")}>
                <NativeSelect
                  id={ids.layout}
                  value={layout}
                  onChange={(event) => setLayout(event.target.value as ViewLayout)}
                >
                  {VIEW_LAYOUTS.map((option) => (
                    <option key={option} value={option}>
                      {t(`layouts.${option}`)}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              {backLink && (
                <div className="flex items-center gap-2">
                  <Checkbox
                    id={ids.links}
                    checked={linksHere}
                    onCheckedChange={(checked) => setLinksHere(checked === true)}
                  />
                  <Label htmlFor={ids.links}>{t("linksHere", { column: backLink.label })}</Label>
                </div>
              )}
            </>
          )}
          {kind === "chart" && tableId && (
            <>
              <Field id={ids.type} label={t("chartType")}>
                <NativeSelect
                  id={ids.type}
                  value={type}
                  onChange={(event) => setType(event.target.value as ChartType)}
                >
                  {CHART_TYPES.map((option) => (
                    <option key={option} value={option}>
                      {t(`chartTypes.${option}`)}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field id={ids.group} label={t("groupBy")}>
                <NativeSelect
                  id={ids.group}
                  value={chosenGroup ?? ""}
                  onChange={(event) => setGroup(event.target.value)}
                >
                  {groupable.map((column) => (
                    <option key={column.id} value={column.id}>
                      {column.label}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field id={ids.value} label={t("measure")}>
                <NativeSelect
                  id={ids.value}
                  value={value}
                  onChange={(event) => setValue(event.target.value)}
                >
                  <option value="">{t("countRecords")}</option>
                  {summable.map((column) => (
                    <option key={column.id} value={column.id}>
                      {t("sumOf", { column: column.label })}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field id={ids.title} label={t("chartTitle")}>
                <Input
                  id={ids.title}
                  value={title}
                  maxLength={120}
                  onChange={(event) => setTitle(event.target.value)}
                />
              </Field>
            </>
          )}
        </div>
        {kind !== "mention" && (
          <DialogFooter>
            <Button variant="ghost" onClick={onClose}>
              {tc("cancel")}
            </Button>
            <Button disabled={!tableId || (kind === "chart" && !chosenGroup)} onClick={insert}>
              {t("insert")}
            </Button>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}
