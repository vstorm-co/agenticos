"use client";

import { useTableDisplay } from "./table-display-context";

import { RecordSourceBadge } from "./record-source-badge";
import { markdownDocument } from "@/lib/markdown-document";

import {
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import { useLocale, useTranslations } from "next-intl";
import { Check, PanelRightOpen, Plus, Trash2, FileText } from "lucide-react";

import { AggregateFooterCell } from "./aggregate-footer-cell";
import { type ColumnActions, ColumnHeaderMenu } from "./column-header-menu";
import { CellSumBar } from "./cell-sum-bar";
import { ColumnTypeIcon, isNumeric } from "./column-type-icon";
import { CellFillBadge } from "./cell-fill-badge";
import { InlineCell } from "./inline-cell";
import { NewRecordRow } from "./new-record-row";
import { selectChips } from "./option-chip";
import { SelectionBar } from "./selection-bar";
import { useCellRange } from "./use-cell-range";
import { useAggregateChoices } from "./use-aggregate-choices";
import {
  Button,
  Checkbox,
  Column,
  ConfirmDialog,
  DataTable,
  type TableSort,
} from "@/components/ui";
import { EmptyState } from "@/components/states";
import { useDeferredDelete } from "@/hooks/use-deferred-delete";
import { cellProblem, isRevisionConflict, useRecordMutation } from "@/hooks/use-record-mutation";
import { recordCellText } from "@/lib/format-cell-value";
import { FillCursor } from "./fill-cursor";
import { useFillCursors } from "@/hooks/use-fill-cursors";
import { cn } from "@/lib/utils";
import { useTableViewStore } from "@/stores";
import {
  READ_ONLY_TYPES,
  UNSORTABLE_TYPES,
  type CellValue,
  type ColumnDef,
  type RecordRead,
  type RecordSort,
  type SystemColumnKey,
} from "@/types/tables";

/** A cell's fixed 36px (`h-9`) and the row's bottom border. */
const ROW_HEIGHT = 37;

/**
 * A selected row's tint, painted by a pinned cell itself: the row's own
 * `bg-primary/5` is translucent, and a pinned cell has to be opaque or the
 * columns scrolling under it show through.
 */
const PINNED_SELECTED =
  "group-data-[selected]/row:bg-[color-mix(in_oklab,var(--color-primary)_5%,var(--color-card))]";

/** A system column's heading, under `tables.markdown`. */
const SYSTEM_HEADING: Record<SystemColumnKey, string> = {
  created_at: "createdAt",
  updated_at: "updatedAt",
  created_by: "createdBy",
  updated_by: "updatedBy",
};

interface EditingCell {
  recordId: string;
  columnId: string;
  /** A value the server refused, kept in the reopened cell with its reason. */
  refused?: { value: CellValue; problem: string };
}

type CellAt = { recordId: string; columnId: string };

/**
 * Says while a cell's editor is on screen. The compact grid draws only the rows
 * near the viewport, so an edit scrolled away loses its editor while the edit
 * itself stays open, and comes back with it: colleagues are told of the editor,
 * not of the state. A move to another cell withdraws the old one first: React
 * runs every effect cleanup of a commit before its new effects.
 */
function OnScreen({
  recordId,
  columnId,
  onShown,
  children,
}: CellAt & { onShown: (cell: CellAt | null) => void; children: ReactNode }) {
  useEffect(() => {
    onShown({ recordId, columnId });
    return () => onShown(null);
  }, [recordId, columnId, onShown]);
  return children;
}

/** A yes/no as a checkbox reads in a sheet: ticked or empty, its word for a screen reader. */
function BoolMark({ on, label }: { on: boolean; label: string }) {
  return (
    <span
      className={cn(
        "inline-flex size-4 items-center justify-center rounded border align-middle",
        on ? "border-foreground bg-foreground text-background" : "border-input",
      )}
    >
      {on && <Check aria-hidden="true" className="size-3" />}
      <span className="sr-only">{label}</span>
    </span>
  );
}

/**
 * A row's number in the gutter, which turns into its checkbox under the
 * pointer, on keyboard focus, on a touch screen, and on every row once any is
 * ticked - the way a spreadsheet's gutter reads. The number is what a reader
 * counts and refers to by; a column of forty empty boxes at rest was forty
 * controls to read past before the first value.
 */
function RowMarker({
  number,
  select,
}: {
  number: number;
  select?: { checked: boolean; selecting: boolean; label: string; onChange: (on: boolean) => void };
}) {
  const digits = <span className="text-muted-foreground text-xs">{number}</span>;
  if (!select) return digits;
  return (
    // Both in one grid cell, so swapping them never moves the row's first value.
    <span className="inline-grid min-w-5 place-items-center *:[grid-area:1/1]">
      <span
        aria-hidden="true"
        className={cn(
          "text-muted-foreground text-xs",
          select.selecting
            ? "invisible"
            : "touch:invisible group-focus-within/row:invisible group-hover/row:invisible",
        )}
      >
        {number}
      </span>
      <Checkbox
        aria-label={select.label}
        checked={select.checked}
        onCheckedChange={(on) => select.onChange(on === true)}
        className={cn(
          !select.selecting &&
            "touch:opacity-100 opacity-0 group-focus-within/row:opacity-100 group-hover/row:opacity-100",
        )}
      />
    </span>
  );
}

/**
 * The table view: `DataTable` over the active view's live, visible columns.
 *
 * Sorting is server-side (`onSort`, not `defaultSort`): a `multi_select`
 * column is not sortable per the service, so its `Column` simply omits
 * `sortable`.
 *
 * Read-only, a row click opens `record-detail-sheet.tsx`. Editable, a cell
 * click edits that cell in place and the row's expand button opens the sheet;
 * the numbered gutter turns into checkboxes that select rows for deleting
 * together. A cell write that loses to a newer revision opens the sheet on that
 * record, where the refused value waits beside a retry - the same banner a sheet
 * field raises - rather than being dropped with the closed cell.
 *
 * Under the rows, a footer offers each column an aggregate - a count, a sum -
 * worked out over the records loaded so far and remembered per view in this
 * browser (`useAggregateChoices`).
 */
export function TableGridView({
  cards = false,
  tableId,
  viewId,
  columns,
  recordColumns = columns,
  records,
  allRecordsLoaded,
  isLoading,
  sort,
  onSort,
  onOpenRecord,
  canEdit,
  onAddRecord,
  columnActions,
  onAddColumn,
  onEndReached,
  onEditingChange,
  onMoveColumn,
}: {
  cards?: boolean;
  tableId: string;
  /** The view on screen, or the unsaved all-records one: what footer choices are kept under. */
  viewId: string;
  columns: ColumnDef[];
  /** Full schema for validating quick creation, including hidden required fields. */
  recordColumns?: ColumnDef[];
  records: RecordRead[];
  /** Whether `records` is every matching record, or only the pages scrolled through so far. */
  allRecordsLoaded: boolean;
  isLoading: boolean;
  sort: RecordSort;
  onSort: (sort: RecordSort) => void;
  onOpenRecord: (record: RecordRead) => void;
  canEdit: boolean;
  /**
   * Offered from the empty state when records may be added, and from the
   * new-record line under the grid with what was typed there.
   */
  onAddRecord?: (initial?: Record<string, CellValue>) => void;
  /**
   * A menu on each header - sort, rename, hide, archive - for whoever may
   * change the table. The menu sorts, so the header is not a sort button too.
   */
  columnActions?: ColumnActions;
  /** A "+" after the last column, to add one. */
  onAddColumn?: () => void;
  /** Called as the scroll nears the last record, to load the next page. */
  onEndReached?: () => void;
  /** The cell being edited in place, or none, so the page can say so to others (#3902). */
  onEditingChange?: (cell: { recordId: string; columnId: string } | null) => void;
  /**
   * Put the column `key` where `toKey` is, by dragging a header onto another
   * or from its menu. Like sorting, it changes this screen until the view is saved.
   */
  onMoveColumn?: (key: string, toKey: string) => void;
}) {
  const t = useTranslations("tables.cells");
  const locale = useLocale();
  const preferences = useTableDisplay();
  const tGrid = useTranslations("tables.grid");
  const tMetadata = useTranslations("tables.markdown");
  const tEmpty = useTranslations("pages.tables.detail.emptyRecords");
  const boolLabel = (value: boolean) => (value ? t("true") : t("false"));
  const { commit } = useRecordMutation(tableId);
  const deleteLater = useDeferredDelete(tableId);
  const setConflict = useTableViewStore((state) => state.setConflict);
  const aggregates = useAggregateChoices(tableId, viewId);

  const cursors = useFillCursors(tableId, columns);

  const [editing, setEditing] = useState<EditingCell | null>(null);
  const [shown, setShown] = useState<CellAt | null>(null);
  const editingRecord = shown?.recordId;
  const editingColumn = shown?.columnId;
  useEffect(() => {
    if (!onEditingChange) return;
    onEditingChange(
      editingRecord && editingColumn ? { recordId: editingRecord, columnId: editingColumn } : null,
    );
  }, [editingRecord, editingColumn, onEditingChange]);
  // A grid that goes mid-edit - an error state replacing it - edits nothing.
  useEffect(() => () => onEditingChange?.(null), [onEditingChange]);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [dragged, setDragged] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<string | null>(null);

  // Only the rows in view count: a selection made on another page, or of a
  // record since deleted, is not what the bar offers to delete.
  const chosen = records.filter((record) => selected.has(record.id));
  const allChosen = records.length > 0 && chosen.length === records.length;
  // Looked up per drawn row, so a scroll through thousands never scans the list.
  const rowNumber = useMemo(
    () => new Map(records.map((record, index) => [record.id, index + 1])),
    [records],
  );

  const clearSelection = useCallback(() => setSelected(new Set()), []);

  const toggle = (recordId: string, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(recordId);
    else next.delete(recordId);
    setSelected(next);
  };

  const writeCell = (record: RecordRead, columnId: string, value: CellValue) => {
    commit(record, { [columnId]: value }, { inline: true }).catch((error: unknown) => {
      // A value the column refused opens the cell again with what was typed and
      // why, instead of a toast naming the column by its id.
      const problem = cellProblem(error, columnId);
      if (problem !== null) {
        setEditing({ recordId: record.id, columnId, refused: { value, problem } });
        return;
      }
      // Anything else but a conflict was already toasted by `useRecordMutation`.
      if (!isRevisionConflict(error)) return;
      setConflict({ recordId: record.id, pendingValues: { [columnId]: value }, fieldId: columnId });
      onOpenRecord(record);
    });
  };

  const deleteChosen = () => {
    deleteLater(chosen);
    const next = new Set(selected);
    for (const record of chosen) next.delete(record.id);
    setSelected(next);
    setConfirming(false);
  };

  const display = (column: ColumnDef, record: RecordRead) => {
    if (column.system === "created_by" || column.system === "updated_by") {
      return (
        <RecordSourceBadge
          card
          principalId={record[column.system]}
          source={column.system === "created_by" ? record.created_source : record.updated_source}
        />
      );
    }
    if (column.type === "rich_text") {
      const source = record.values[column.id];
      const title =
        typeof source === "string"
          ? markdownDocument(source)
              .body.split("\n")
              .find((line) => line.trim())
              ?.replace(/^#{1,6}\s+/, "")
          : null;
      return title ? (
        <span className="flex max-w-72 items-center gap-2">
          <FileText className="text-muted-foreground size-3.5 shrink-0" />
          <span className={preferences.wrap_text ? "break-words whitespace-pre-wrap" : "truncate"}>
            {title}
          </span>
        </span>
      ) : (
        <span className="text-muted-foreground">—</span>
      );
    }
    const value = record.values[column.id] ?? null;
    if (column.type === "boolean" && typeof value === "boolean") {
      return <BoolMark on={value} label={boolLabel(value)} />;
    }
    const chips = selectChips(column, value);
    if (chips)
      return (
        <span
          className={cn(
            "flex max-w-60",
            !preferences.wrap_text &&
              "max-h-7 overflow-hidden whitespace-nowrap [&>span]:flex-nowrap",
          )}
        >
          {chips}
        </span>
      );
    const text = recordCellText(column, record, boolLabel, locale, preferences);
    return (
      <span
        className={cn(
          "block max-w-60 min-w-32",
          preferences.wrap_text ? "break-words whitespace-pre-wrap" : "truncate",
        )}
        title={text}
      >
        {text || "—"}
      </span>
    );
  };

  const cellRange = useCellRange(records);

  /**
   * Arrow keys move between cells the way a spreadsheet's do: to the cell beside,
   * above or below, found by its place in the grid. A row outside what the
   * scroll has drawn yet is not there to move to, so the key does nothing.
   */
  const moveFrom = (event: KeyboardEvent<HTMLButtonElement>, row: number, col: number) => {
    const step: Record<string, [number, number]> = {
      ArrowUp: [-1, 0],
      ArrowDown: [1, 0],
      ArrowLeft: [0, -1],
      ArrowRight: [0, 1],
    };
    const move = step[event.key];
    if (move === undefined) return;
    const grid = event.currentTarget.closest("table");
    const target = grid?.querySelector<HTMLButtonElement>(
      `[data-cell="${row + move[0]}:${col + move[1]}"]`,
    );
    if (target) {
      event.preventDefault();
      target.focus();
      const column = columns[col];
      const [here, next] = [records[row], records[row + move[0]]];
      if (event.shiftKey && move[1] === 0 && column && here && next)
        cellRange.extend(column, here, next);
      else cellRange.clear();
    }
  };

  const renderValueCell = (column: ColumnDef, record: RecordRead) => {
    // A worked-out column is read, never edited: what it shows comes from its link.
    if (!canEdit || column.system || READ_ONLY_TYPES.has(column.type))
      return display(column, record);
    const value = record.values[column.id] ?? null;
    if (editing?.recordId === record.id && editing.columnId === column.id) {
      return (
        <OnScreen recordId={record.id} columnId={column.id} onShown={setShown}>
          {/* Keep the value in the auto-layout width calculation during editing. */}
          <div aria-hidden="true" className="invisible h-0 overflow-hidden">
            {display(column, record)}
          </div>
          <InlineCell
            column={column}
            value={editing.refused ? editing.refused.value : value}
            error={editing.refused?.problem}
            links={record.links?.[column.id]}
            onCommit={(next) => writeCell(record, column.id, next)}
            onDone={() => setEditing(null)}
          />
        </OnScreen>
      );
    }
    return (
      <button
        type="button"
        data-cell={`${records.indexOf(record)}:${columns.indexOf(column)}`}
        onKeyDown={(event) => moveFrom(event, records.indexOf(record), columns.indexOf(column))}
        aria-label={tGrid("editCell", { column: column.label })}
        className={cn(
          "hover:bg-accent/60 focus-visible:ring-ring -mx-3 -my-1.5 block min-h-9 w-[calc(100%+1.5rem)] px-3 py-1.5 focus-visible:ring-1 focus-visible:outline-none focus-visible:ring-inset",
          isNumeric(column.type) ? "text-right" : "text-left",
        )}
        onClick={(event) => {
          event.stopPropagation();
          // A yes/no that cannot be empty has one edit to make: the other one.
          if (column.type === "boolean" && !column.nullable) {
            writeCell(record, column.id, value !== true);
            return;
          }
          if (column.type === "rich_text") {
            onOpenRecord(record);
            return;
          }
          setEditing({ recordId: record.id, columnId: column.id });
        }}
      >
        {display(column, record)}
      </button>
    );
  };

  /** A cell, with the mark of the agent that filled it beside it, if one did. */
  const renderCell = (column: ColumnDef, record: RecordRead) => {
    const cell = renderMarkedCell(column, record);
    // Only numbers add up to something, so only their cells can be run over.
    return isNumeric(column.type) && !column.system ? (
      <div {...cellRange.cell(column, record)}>{cell}</div>
    ) : (
      cell
    );
  };

  const renderMarkedCell = (column: ColumnDef, record: RecordRead) => {
    const cursor = cursors[column.id];
    const value = renderValueCell(column, record);
    const cell =
      cursor?.recordId === record.id ? (
        <div className="relative">
          {value}
          <FillCursor columnId={column.id} cursor={cursor} />
        </div>
      ) : (
        value
      );
    const meta = record.cell_meta?.[column.id];
    if (meta === undefined) return cell;
    return (
      <div className="flex items-center gap-1">
        <div className="min-w-0 flex-1">{cell}</div>
        <CellFillBadge meta={meta} className="shrink-0" />
      </div>
    );
  };

  const columnName = (column: ColumnDef) =>
    column.system ? tMetadata(SYSTEM_HEADING[column.system]) : column.label;

  /** The column beside this one on screen, for the menu's Move left and Move right. */
  const neighbour = (column: ColumnDef, step: -1 | 1) => columns[columns.indexOf(column) + step];
  const moveActions =
    columnActions && onMoveColumn
      ? {
          ...columnActions,
          onMove: (column: ColumnDef, step: -1 | 1) => {
            const next = neighbour(column, step);
            if (next) onMoveColumn(column.system ?? column.id, next.system ?? next.id);
          },
          canMove: (column: ColumnDef, step: -1 | 1) => neighbour(column, step) !== undefined,
        }
      : columnActions;

  /** A header that can be dragged onto another to take its place. */
  const draggableHeader = (key: string, name: string, header: ReactNode) =>
    onMoveColumn ? (
      // The menu's Move left and Move right are the keyboard's way to do this.
      <div
        role="presentation"
        draggable
        data-column-drag={key}
        title={tGrid("dragColumn", { column: name })}
        className={cn(
          "-mx-1.5 cursor-grab rounded-md px-1.5 py-0.5 active:cursor-grabbing",
          dropTarget === key && dragged !== key && "bg-accent ring-ring ring-1",
          dragged === key && "opacity-50",
        )}
        onDragStart={(event) => {
          setDragged(key);
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", key);
        }}
        onDragOver={(event) => {
          if (dragged === null) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = "move";
          setDropTarget(key);
        }}
        onDragLeave={() => setDropTarget((current) => (current === key ? null : current))}
        onDrop={(event) => {
          event.preventDefault();
          if (dragged !== null && dragged !== key) onMoveColumn(dragged, key);
          setDragged(null);
          setDropTarget(null);
        }}
        onDragEnd={() => {
          setDragged(null);
          setDropTarget(null);
        }}
      >
        {header}
      </div>
    ) : (
      header
    );

  const tableColumns: Column<RecordRead>[] = columns.map((column) => ({
    key: column.system ?? column.id,
    header: draggableHeader(
      column.system ?? column.id,
      columnName(column),
      moveActions && !column.system ? (
        <ColumnHeaderMenu column={column} sort={sort} actions={moveActions} />
      ) : (
        <span className="inline-flex items-center gap-2">
          {/* A system column by what it holds - a time, or who - like any other
              heading; that it is read-only shows where its cells take no edit. */}
          <ColumnTypeIcon
            type={
              column.system ? (column.system.endsWith("_by") ? "user" : "datetime") : column.type
            }
          />
          {columnName(column)}
        </span>
      ),
    ),
    // Numbers read right-aligned, so their digits line up down the column.
    align: isNumeric(column.type) ? ("right" as const) : undefined,
    className: cn(
      isNumeric(column.type) && "has-data-[picked]:bg-foreground/[0.07] tabular-nums",
      column.id === columns[0]?.id && "font-medium text-foreground",
    ),
    cell: (record) => renderCell(column, record),
    footer: (
      <AggregateFooterCell
        column={column}
        name={columnName(column)}
        records={records}
        kind={aggregates.choices[column.system ?? column.id]}
        partial={!allRecordsLoaded}
        onChoose={(kind) => aggregates.choose(column.system ?? column.id, kind)}
      />
    ),
    sortable: column.system
      ? column.system.endsWith("_at")
      : !columnActions && !UNSORTABLE_TYPES.has(column.type),
  }));

  const selectAll = (
    <Checkbox
      className={cards ? "size-11" : undefined}
      aria-label={tGrid("selectAll")}
      checked={allChosen ? true : chosen.length > 0 ? "indeterminate" : false}
      disabled={records.length === 0}
      onCheckedChange={(on) =>
        setSelected(on === true ? new Set(records.map((record) => record.id)) : new Set())
      }
    />
  );
  if (canEdit) {
    tableColumns.unshift({
      key: "__select",
      // On a phone the gutter holds only the open button: a number and a
      // checkbox beside it left the record's own name a third of the screen.
      className: cn(
        "bg-card sticky left-0 z-20 w-10 min-w-10 px-1 sm:w-16 sm:min-w-16 sm:px-2",
        PINNED_SELECTED,
      ),
      header: (
        <span className="inline-grid min-w-5 place-items-center max-sm:hidden">{selectAll}</span>
      ),
      cell: (record) => (
        <div className="flex items-center gap-1">
          <span className="max-sm:hidden">
            <RowMarker
              number={rowNumber.get(record.id) ?? 0}
              select={{
                checked: selected.has(record.id),
                selecting: chosen.length > 0,
                label: tGrid("selectRow"),
                onChange: (on) => toggle(record.id, on),
              }}
            />
          </span>
          {/* Shown with the row's pointer or focus, like the checkbox: one open
              button per row at rest was a second column of identical icons. */}
          <Button
            variant="ghost"
            size="icon"
            className="text-muted-foreground touch:opacity-100 size-6 opacity-0 group-focus-within/row:opacity-100 group-hover/row:opacity-100 max-sm:opacity-100"
            aria-label={tGrid("openRecord")}
            title={tGrid("openRecord")}
            onClick={() => onOpenRecord(record)}
          >
            <PanelRightOpen className="size-3.5" />
          </Button>
        </div>
      ),
    });
    if (onAddColumn)
      tableColumns.push({
        key: "__add",
        className: "w-12 px-2",
        header: (
          <Button
            variant="ghost"
            size="icon"
            className="text-muted-foreground size-7"
            aria-label={tGrid("addColumn")}
            title={tGrid("addColumn")}
            onClick={onAddColumn}
          >
            <Plus className="size-3.5" />
          </Button>
        ),
        cell: () => null,
      });
  } else {
    tableColumns.unshift({
      key: "__number",
      // Pinned, so it paints the row's hover itself rather than sitting in a
      // white notch at the start of a tinted row.
      className:
        "bg-card group-hover/row:bg-accent group-focus-visible/row:bg-accent sticky left-0 z-20 w-12 min-w-12 px-2 text-center max-sm:hidden",
      header: <span className="sr-only">{tGrid("rowNumber")}</span>,
      cell: (record) => <RowMarker number={rowNumber.get(record.id) ?? 0} />,
    });
  }

  // Use only visible columns, with the grid's normal formatting and identity badges.
  const [title, ...otherFields] = columns;
  const badge = otherFields.find(
    (column) => column.type === "single_select" || column.type === "multi_select",
  );
  const metadata = otherFields.filter((column) => column !== badge).slice(0, 2);
  const cardColumn: Column<RecordRead> = {
    key: "__card",
    header: canEdit ? (
      <span className="flex items-center">
        {selectAll}
        {tGrid("selectAll")}
      </span>
    ) : (
      tGrid("cards")
    ),
    cell: (record) => {
      const checked = canEdit && selected.has(record.id);
      return (
        <div
          className={cn(
            "bg-background flex h-[80px] items-center rounded-2xl border pr-3",
            checked ? "border-primary/45 bg-primary/5" : "border-border",
          )}
        >
          {canEdit && (
            <Checkbox
              className="size-11"
              aria-label={tGrid("selectRow")}
              checked={checked}
              onCheckedChange={(on) => toggle(record.id, on === true)}
            />
          )}
          <button
            type="button"
            onClick={() => onOpenRecord(record)}
            className={cn(
              "flex h-full min-w-0 flex-1 flex-col justify-center gap-2 rounded-xl text-left active:opacity-70",
              !canEdit && "pl-3",
            )}
          >
            <span className="sr-only">{tGrid("openRecord")}</span>
            <span className="flex w-full items-center gap-2">
              <span className="min-w-0 flex-1 truncate font-semibold [&>*]:max-w-full [&>*]:min-w-0 [&>*]:truncate">
                {title ? display(title, record) : t("unnamedRecord")}
              </span>
              {badge && (
                <span className="max-h-6 max-w-[42%] overflow-hidden">
                  {selectChips(badge, record.values[badge.id])}
                </span>
              )}
            </span>
            {metadata.length > 0 && (
              <span className="text-muted-foreground flex w-full justify-between gap-2 text-xs">
                {metadata.map((field) => (
                  <span
                    key={field.id}
                    className="min-w-0 truncate [&>*]:max-w-full [&>*]:min-w-0 [&>*]:truncate"
                  >
                    <span className="sr-only">{columnName(field)} </span>
                    {display(field, record)}
                  </span>
                ))}
              </span>
            )}
          </button>
        </div>
      );
    },
  };
  return (
    <div
      className={cn(
        "relative flex min-h-0 flex-1 flex-col",
        cards && canEdit && chosen.length > 0 && "pb-16",
      )}
    >
      {canEdit && chosen.length > 0 && (
        <SelectionBar count={chosen.length} onClear={clearSelection}>
          <Button
            variant="destructive-ghost"
            size="sm"
            className="h-7 gap-2 rounded-lg px-3 max-md:h-11 [&_svg]:size-3.5"
            onClick={() => setConfirming(true)}
          >
            <Trash2 /> {tGrid("delete")}
          </Button>
        </SelectionBar>
      )}
      {chosen.length === 0 && cellRange.picked && (
        <CellSumBar {...cellRange.picked} onClear={cellRange.clear} />
      )}
      <DataTable
        key={cards ? "cards" : preferences.wrap_text ? "wrapped" : "compact"}
        columns={cards ? [cardColumn] : tableColumns}
        rows={records}
        getRowKey={(record) => record.id}
        loading={isLoading}
        onRowClick={cards || canEdit ? undefined : onOpenRecord}
        isRowSelected={canEdit ? (record) => selected.has(record.id) : undefined}
        fillHeight
        sheet
        afterRows={
          !cards && onAddRecord && records.length > 0 ? (
            <NewRecordRow
              tableId={tableId}
              columns={columns}
              allColumns={recordColumns}
              onNeedsMore={onAddRecord}
            />
          ) : undefined
        }
        // Every row is one height, so only the rows in view are drawn. A sheet's
        // faint rules between columns as well as rows: a value is read by its
        // column here, across a row too wide to hold in the eye.
        className={
          cards
            ? "[&_table]:table-fixed [&_tbody_td]:py-[4px] [&_tbody_tr]:border-0 [&_tbody_tr]:bg-transparent [&_thead_th]:py-0 [&_thead_th]:whitespace-normal"
            : cn(
                "[&_tbody_tr]:border-border/50 [&_td+td]:border-border/40 [&_th+th]:border-border/40 [&_tbody_td]:h-9 [&_tbody_td]:py-1.5 [&_td+td]:border-l [&_th+th]:border-l",
                preferences.wrap_text && "[&_tbody_td]:whitespace-normal",
              )
        }
        rowHeight={cards ? 88 : preferences.wrap_text ? undefined : ROW_HEIGHT}
        onEndReached={onEndReached}
        sort={{ by: sort.by, dir: sort.direction }}
        onSort={(next: TableSort) => onSort({ by: next.by, direction: next.dir })}
        empty={
          <EmptyState
            title={tEmpty("title")}
            description={tEmpty("description")}
            cta={onAddRecord ? { label: tEmpty("add"), onClick: () => onAddRecord() } : undefined}
          />
        }
      />
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={tGrid("deleteTitle", { count: chosen.length })}
        description={tGrid("deleteDescription")}
        confirmLabel={tGrid("delete")}
        destructive
        onConfirm={deleteChosen}
      />
    </div>
  );
}
