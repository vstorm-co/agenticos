"use client";

import { useQueryClient } from "@tanstack/react-query";
import { fromLists } from "@/lib/from-lists";
import { PageLoading } from "@/components/states/page-loading";
import { regroupConfig } from "@/components/tables/kanban-regroup";
import { TABLE_SYSTEM_COLUMNS } from "@/lib/table-system-columns";

import { Fragment, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useAuthStore } from "@/stores/auth-store";
import {
  Archive,
  LayoutList,
  Search,
  Table2,
  Building2,
  Download,
  Lock,
  MoreHorizontal,
  Pencil,
  Plus,
  Save,
  Settings2,
  Share2,
  Upload,
  Users,
  Zap,
} from "lucide-react";

import { TABLE_WORKSPACE, TABLE_TOOLBAR, TABLE_SEARCH } from "./table-layout";
import { ResourceIcon, ResourceIconPicker } from "@/components/ui/resource-icon";
import { PageHeader } from "@/components/dashboard/page-header";
import { InlineRename } from "@/components/ui/inline-rename";
import { getErrorMessage, schemaDependents } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { SharingPanel } from "@/components/sharing/sharing-panel";
import { HasMorePager } from "@/components/tables/has-more-pager";
import { NewRecordDialog } from "@/components/tables/new-record-dialog";
import { TableViewersBar } from "@/components/tables/table-viewers-bar";
import { ImportCsvDialog } from "@/components/tables/import-csv-dialog";
import { exportRecords } from "@/lib/tables-api";
import {
  AddColumnDialog,
  RenameColumnDialog,
  currentColumns,
} from "@/components/tables/column-dialogs";
import type { ColumnActions } from "@/components/tables/column-header-menu";
import { HiddenColumnsPopover } from "@/components/tables/hidden-columns-popover";
import { ViewSettingsPopover } from "@/components/tables/view-settings-popover";
import { TableDisplayContext } from "@/components/tables/table-display-context";
import { DEFAULT_TABLE_DISPLAY, orderedTableColumns, viewColumnKey } from "@/lib/table-display";
import type { TableListItem, TableDisplay } from "@/types/tables";
import { useFormulaProblem } from "@/components/tables/formula-problem";
import { SplitView } from "@/components/ui/side-panel";
import { RecordDetailSheet } from "@/components/tables/record-detail-sheet";
import { filterable, isComplete } from "@/components/tables/record-filters";
import { RecordSortPopover } from "@/components/tables/record-sort-popover";
import { RecordFiltersPopover } from "@/components/tables/record-filters-popover";
import { SchemaDependents } from "@/components/tables/schema-dependents";
import { SchemaEditorDialog } from "@/components/tables/schema-editor-dialog";
import { ChangeTypeDialog } from "@/components/tables/change-type-dialog";
import { ColumnFillDialog } from "@/components/tables/column-fill-dialog";
import { CellReviewSheet } from "@/components/tables/cell-review-sheet";
import { ColumnFillStrip } from "@/components/tables/column-fill-strip";
import { TableImportsStrip } from "@/components/tables/table-imports-strip";
import { ArchiveTableDialog, ArchivedTableNotice } from "@/components/tables/table-archive";
import { TableGridView } from "@/components/tables/table-grid-view";
import { TableKanbanView } from "@/components/tables/table-kanban-view";
import { VIEW_KIND_ICON } from "@/components/tables/view-kind-icon";
import { TableListView } from "@/components/tables/table-list-view";
import { CalendarSettings } from "@/components/tables/calendar/calendar-settings";
import { TableCalendarView } from "@/components/tables/calendar/table-calendar-view";
import { TableTimelineView } from "@/components/tables/timeline/table-timeline-view";
import { TimelineSettings, timelineStarts } from "@/components/tables/timeline/timeline-settings";
import { KanbanSettings } from "@/components/tables/kanban-settings";
import { TableTriggersPanel } from "@/components/tables/triggers/table-triggers-panel";
import { ViewSelect } from "@/components/tables/view-select";
import {
  Alert,
  AlertDescription,
  Button,
  ConfirmDialog,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
  Tabs,
  TabsList,
  TabsTrigger,
  PAGE_SIZE,
  SearchInput,
  useDebounced,
} from "@/components/ui";
import { LoadingState, ErrorState } from "@/components/states";
import {
  useTable,
  useTableRecord,
  useTableRecordCount,
  useTableRecordPages,
  useTableRecords,
  useTableViews,
  useTableDefaultView,
} from "@/hooks";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { crossfade } from "@/lib/page-swap";
import { CreateTaskDialog } from "@/components/tasks/create-task-dialog";
import { useDurableTasks } from "@/hooks/use-durable-tasks";
import { useUrlState } from "@/hooks/use-url-state";
import { useViewing } from "@/hooks/use-table-viewers";
import { READ_ONLY_TYPES, MAX_TABLE_LABEL, emptyViewConfig } from "@/types/tables";
import type {
  CalendarConfig,
  CalendarMode,
  KanbanConfig,
  TimelineConfig,
  TimelineScale,
  CellValue,
  ColumnDef,
  ColumnInput,
  RecordFilter,
  TableRead,
  TableViewRead,
  RecordRead,
  RecordSort,
  ViewKind,
} from "@/types/tables";

const VISIBILITY_ICON = { private: Lock, team: Users, org: Building2 } as const;
const ALL_RECORDS_VIEW_ID = "all";

// Mount only after tapping Search. Keep the table in place as the keyboard opens.
function focusRecordSearch(container: HTMLDivElement | null) {
  container?.querySelector<HTMLInputElement>("[data-search-input]")?.focus({ preventScroll: true });
}
const VIEW_TABS = (["table", "kanban", "list", "calendar", "timeline"] as const).map((kind) => ({
  kind,
  icon: VIEW_KIND_ICON[kind],
}));

function parseTab(value: string | null): ViewKind {
  return value === "kanban" || value === "list" || value === "calendar" || value === "timeline"
    ? value
    : "table";
}

/** What a new calendar view starts from: the first live date column, by month, coloured by the first choice column. */
function defaultCalendar(columns: ColumnDef[], dateField?: string): CalendarConfig | null {
  const dated = columns.find((column) =>
    dateField ? column.id === dateField : column.type === "date" || column.type === "datetime",
  );
  if (!dated) return null;
  // Coloured from the start by the first choice column, as a calendar app
  // colours by calendar: a month of grey entries reads as one.
  const colour = columns.find((column) => column.type === "single_select");
  return {
    date_field: dated.id,
    end_field: null,
    title_field: null,
    color_by: colour?.id ?? null,
    mode: "month",
    layers: [],
  };
}

/** What a new timeline view starts from: `start` and `end`, or the first pair of one type. */
function defaultTimeline(
  columns: ColumnDef[],
  start?: string,
  end?: string,
): TimelineConfig | null {
  const starts = timelineStarts(columns);
  const first = starts.find((column) => (start ? column.id === start : true));
  const last = starts.find((column) =>
    end ? column.id === end : column.id !== first?.id && column.type === first?.type,
  );
  if (!first || !last) return null;
  return {
    start_field: first.id,
    end_field: last.id,
    title_field: null,
    group_by: null,
    status_field: null,
    owner_field: null,
    progress_field: null,
    dependency_field: null,
    line_field: null,
    scale: "month",
  };
}

/**
 * One table: its records in a grid, board or list, its saved views and its
 * actions. The Tables page draws it under the table's own header; a project's
 * Tasks tab draws it `embedded`, where the project is the page and the table's
 * name, breadcrumbs and badges would be a second header inside it.
 */
export function TableDetail({
  id,
  embedded = false,
  actionsSlot = null,
}: {
  id: string;
  embedded?: boolean;
  /** Where an embedded board puts its primary action: the page header that hosts it. */
  actionsSlot?: HTMLElement | null;
}) {
  const queryClient = useQueryClient();
  const t = useTranslations("pages.tables.detail");
  const phone = usePhoneLayout();
  const [searchOpen, setSearchOpen] = useState(false);
  const [showGrid, setShowGrid] = useState(false);
  const tGrid = useTranslations("tables.grid");
  const tViews = useTranslations("pages.tables.views");
  const meId = useAuthStore((state) => state.user?.id ?? null);
  const tp = useTranslations("pages.tables");
  const tTriggers = useTranslations("pages.tables.triggers");
  const tErrors = useTranslations("errors");
  const formulaProblem = useFormulaProblem();
  const tc = useTranslations("common");
  const tTasks = useTranslations("durableTasks");
  const [creatingTask, setCreatingTask] = useState(false);
  const taskBoards = useDurableTasks().boards;
  const taskBoard = taskBoards.data?.find((board) => board.table_id === id);
  const tMenu = useTranslations("tables.columnMenu");

  const [tabParam, setTabParam] = useUrlState("view");
  const setTab = (next: ViewKind) => setTabParam(next);
  const [viewIdParam, setViewIdParam] = useUrlState("viewId");
  // A record opened from elsewhere - a calendar layer, an agent run's task - by link.
  const [recordParam, setRecordParam] = useUrlState("record");
  // An agent column's cells waiting on a person, opened from the review notification.
  const [reviewParam, setReviewParam] = useUrlState("review");
  const linkedRecord = useTableRecord(id, recordParam);
  const [formatSelection, setFormatSelection] = useState<{
    tableId: string;
    views: Partial<Record<ViewKind, string>>;
  }>({ tableId: id, views: {} });
  const formatViews = formatSelection.tableId === id ? formatSelection.views : {};

  const {
    table,
    isLoading,
    error,
    changeSchema,
    update: updateMetadata,
    rename: renameTable,
    archive,
    unarchive,
    invalidate: refreshTable,
  } = useTable(id);
  const {
    views,
    isLoading: viewsLoading,
    error: viewsError,
    refetch: refetchViews,
    create: createView,
    update: updateView,
    remove: removeView,
  } = useTableViews(id);

  const [schemaOpen, setSchemaOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [renamingTable, setRenamingTable] = useState(false);
  const titleField = useRef<HTMLInputElement>(null);
  const [triggersOpen, setTriggersOpen] = useState(false);
  const [archivingTable, setArchivingTable] = useState(false);
  // What the Add record form opens with - null while it is closed. Each opening
  // mounts the form afresh, so what it starts from is read then.
  const [addingRecord, setAddingRecord] = useState<Record<string, CellValue> | null>(null);
  const [addCount, setAddCount] = useState(0);
  const addRecord = (initial: Record<string, CellValue> = {}) => {
    setAddCount(addCount + 1);
    setAddingRecord(initial);
  };
  const [addingColumn, setAddingColumn] = useState(false);
  const [importing, setImporting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [renaming, setRenaming] = useState<ColumnDef | null>(null);
  const [retyping, setRetyping] = useState<ColumnDef | null>(null);
  const [filling, setFilling] = useState<ColumnDef | null>(null);
  const [archiving, setArchiving] = useState<ColumnDef | null>(null);
  const [openRecord, setOpenRecord] = useState<RecordRead | null>(null);
  const [editingCell, setEditingCell] = useState<{ recordId: string; columnId: string } | null>(
    null,
  );
  // Where on this table the reader is, for the others on it: a cell being edited
  // in the grid, else the record open in the sheet, else the table.
  useViewing({
    tableId: id,
    recordId: editingCell?.recordId ?? openRecord?.id ?? null,
    columnId: editingCell?.columnId ?? null,
  });
  const [layerNames, setLayerNames] = useState<ReadonlyMap<string, string>>(new Map());
  // A timeline's scale, switched here without rewriting its view.
  const [scalePick, setScalePick] = useState<{
    viewId: string | undefined;
    scale: TimelineScale;
  } | null>(null);
  // The start column picked on an empty timeline tab, waiting for its end.
  const [timelineStart, setTimelineStart] = useState<string | null>(null);
  // A calendar's month, week or day, switched here without rewriting its view.
  const [modePick, setModePick] = useState<{
    viewId: string | undefined;
    mode: CalendarMode;
  } | null>(null);
  // Opened once, when it has loaded; closing the sheet drops it from the address.
  const [seenLink, setSeenLink] = useState<string | null>(null);
  const closeRecord = () => {
    setOpenRecord(null);
    if (recordParam !== null) setRecordParam(null);
  };
  if (recordParam !== null && linkedRecord.record && seenLink !== recordParam) {
    setSeenLink(recordParam);
    setOpenRecord(linkedRecord.record);
  }
  // Once the link has cleared, the same record linked again opens again.
  if (recordParam === null && seenLink !== null) setSeenLink(null);
  const [page, setPage] = useState(0);
  const DEFAULT_SORT: RecordSort = { by: "created_at", direction: "asc" };
  const defaultView = useTableDefaultView(id);
  const effectiveViewId = viewIdParam ?? table?.default_view_id;
  const requestedView = views.find((view) => view.id === effectiveViewId) ?? null;
  // A project's Tasks tab is a board and nothing else: its other formats were
  // five buttons over one way of working.
  const tab: ViewKind = embedded
    ? "kanban"
    : tabParam === null
      ? (requestedView?.kind ?? "table")
      : parseTab(tabParam);
  const activeView = requestedView?.kind === tab ? requestedView : null;
  // A view's settings as last asked for, until the save that carries them lands:
  // a second change made meanwhile builds on the first instead of on the view as
  // the server last sent it, and the saves go one after another.
  const [savingConfig, setSavingConfig] = useState<{
    viewId: string;
    config: TableViewRead["config"];
  } | null>(null);
  const savingRef = useRef(savingConfig);
  const saves = useRef<Promise<void>>(Promise.resolve());
  const viewConfig =
    activeView && savingConfig?.viewId === activeView.id ? savingConfig.config : activeView?.config;
  const [sort, setSort] = useState<RecordSort>(activeView?.config.sort ?? DEFAULT_SORT);
  const [filters, setFilters] = useState<RecordFilter[]>(activeView?.config.filters ?? []);
  const [searchDraft, setSearchDraft] = useState(activeView?.config.search ?? "");
  const [visible, setVisible] = useState<string[] | null>(
    activeView?.config.visible_columns ?? null,
  );
  const [display, setDisplay] = useState<TableDisplay>(
    activeView?.config.display ?? DEFAULT_TABLE_DISPLAY,
  );
  const search = useDebounced(searchDraft).trim() || null;
  // A board groups by its view's column, or - with no view saying so - by the
  // column picked above it, so a board is one choice away rather than a dead end.
  const [groupPick, setGroupPick] = useState<{
    tableId: string;
    viewId: string | undefined;
    columnId: string;
  } | null>(null);
  const liveColumns = table?.columns.filter((column) => !column.archived) ?? [];
  const groupable = liveColumns.filter((column) => column.type === "single_select");
  const groupBy =
    (groupPick?.tableId === id && groupPick.viewId === activeView?.id
      ? groupPick.columnId
      : null) ??
    // The held config while a change saves, so the board and the settings built
    // on it follow a grouping that has not landed yet.
    viewConfig?.group_by ??
    (groupable.length === 1 ? groupable[0]!.id : null);
  const groupColumn = groupable.find((column) => column.id === groupBy) ?? null;

  // `sort` is the grid's own working sort, seeded from the active view's
  // stored one each time the view changes - re-seeded from render, not a
  // `useEffect`, so switching views never paints one frame of the old sort
  // first. Reading `activeView.config.sort` directly here instead would work
  // for display but not for clicking a header: `onSort` below only knows how
  // to update this local state, and a saved sort a click could never
  // override reads as a sortable column that silently ignores every click.
  // The filters, the search and the hidden columns are seeded the same way,
  // and for the same reason: they change here, and are saved to the view.
  const [seenViewKey, setSeenViewKey] = useState(activeView?.id);
  if (activeView?.id !== seenViewKey) {
    setSeenViewKey(activeView?.id);
    setSort(activeView?.config.sort ?? DEFAULT_SORT);
    setFilters(activeView?.config.filters ?? []);
    setSearchDraft(activeView?.config.search ?? "");
    setVisible(activeView?.config.visible_columns ?? null);
    setDisplay(activeView?.config.display ?? DEFAULT_TABLE_DISPLAY);
  }

  // A condition still being written narrows nothing yet.
  const applied = filters.filter(isComplete);

  // Reset to the first page whenever the active view, tab, filters or sort
  // changes - otherwise a page advanced under one view carries over as the
  // offset for the next query, which can land past the end of a smaller
  // result and render the empty-record state even though matching records
  // exist earlier in it. Re-seeded from render, the same pattern as `sort`
  // above, so switching never paints one frame of the stale page first.
  const recordsKey = JSON.stringify({ tab, viewId: viewIdParam, applied, search, sort });
  const [seenRecordsKey, setSeenRecordsKey] = useState(recordsKey);
  if (recordsKey !== seenRecordsKey) {
    setSeenRecordsKey(recordsKey);
    setPage(0);
  }

  const {
    records,
    error: recordsError,
    refetch: refetchRecords,
    hasMore,
    isLoading: recordsLoading,
    isPlaceholderData: recordsPlaceholder,
  } = useTableRecords(tab === "list" ? id : null, {
    filters: applied,
    search,
    sort,
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  // The grid scrolls rather than pages: its records load as it nears the end.
  const grid = useTableRecordPages(tab === "table" ? id : null, {
    filters: applied,
    search,
    sort,
  });
  const matching = useTableRecordCount(id, { filters: applied, search });

  if (isLoading || (!!effectiveViewId && effectiveViewId !== ALL_RECORDS_VIEW_ID && viewsLoading)) {
    const known = fromLists<TableListItem>(queryClient, ["tables", "list"], id);
    const board = tab === "kanban" || (tabParam === null && known?.view_kinds[0] === "kanban");
    return embedded ? (
      <LoadingState variant="skeleton-board" />
    ) : (
      <PageLoading
        section={{ label: tp("title"), href: ROUTES.TABLES }}
        name={known?.name}
        icon="square"
        summary
        className="flex min-h-0 flex-1 flex-col gap-4"
      >
        <LoadingState variant={board ? "skeleton-board" : "skeleton-table"} className="flex-1" />
      </PageLoading>
    );
  }
  if (error || !table)
    return (
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{ label: tc("retry"), onClick: () => void refreshTable() }}
      />
    );

  if (viewsError && effectiveViewId && effectiveViewId !== ALL_RECORDS_VIEW_ID && !requestedView)
    return (
      <ErrorState
        description={getErrorMessage(viewsError, tErrors)}
        cta={{ label: tc("retry"), onClick: () => void refetchViews() }}
      />
    );

  const canEdit = table.can_edit;
  // On a task board everyone in its audience edits tasks, but only an administrator or
  // the scope's leader changes the board itself.
  const canManage = canEdit && table.can_manage;
  const allColumns = [...liveColumns, ...TABLE_SYSTEM_COLUMNS];
  // Dragging a header onto another, or its menu's Move left/right: the same
  // order View settings keeps, held on screen until the view is saved.
  const moveColumn = (key: string, toKey: string) =>
    setDisplay((current) => {
      const order = orderedTableColumns(allColumns, current.column_order).map(viewColumnKey);
      const from = order.indexOf(key);
      const to = order.indexOf(toKey);
      if (from < 0 || to < 0 || from === to) return current;
      order.splice(from, 1);
      order.splice(to, 0, key);
      return { ...current, column_order: order };
    });
  const columns = orderedTableColumns(allColumns, display.column_order).filter((column) =>
    column.system
      ? !display.hidden_system_columns.includes(column.system)
      : visible === null || visible.includes(column.id),
  );
  const hidden = liveColumns.filter((column) => !columns.includes(column));
  // What this screen shows now, against what the active view keeps.
  const working = {
    display,
    filters: applied,
    search,
    sort,
    visible_columns: visible,
    group_by: tab === "kanban" ? groupBy : (activeView?.config.group_by ?? null),
  };
  // A calendar view is created with where it places records; its settings save
  // themselves, so the calendar is never part of what Save view compares.
  const calendarPart =
    tab === "calendar"
      ? { calendar: viewConfig?.calendar ?? defaultCalendar(liveColumns) }
      : tab === "timeline"
        ? { timeline: viewConfig?.timeline ?? defaultTimeline(liveColumns) }
        : {};
  const groupingPending = createView.isPending || updateView.isPending;
  // Tabs and Select report only a change, so `next` is never the format on screen.
  const changeFormat = (next: ViewKind) => {
    setFormatSelection({
      tableId: id,
      views: { ...formatViews, [tab]: activeView?.id ?? ALL_RECORDS_VIEW_ID },
    });
    // Keep each format's saved selection; a format switch never writes view config.
    setViewIdParam(formatViews[next] ?? null);
    setTab(next);
  };
  const chooseGrouping = async (columnId: string) => {
    // Every Select that calls this offers exactly `groupable`.
    const column = groupable.find((column) => column.id === columnId)!;
    if (!canEdit) {
      setGroupPick({ tableId: id, viewId: activeView?.id, columnId });
      return;
    }
    try {
      if (activeView?.can_manage) {
        // Through the settings' own queue and held config: a WIP limit changed
        // while this saves is built on the new grouping, and cannot land after it
        // with the old one (#3959 review). The queue reports its own failure.
        await saveConfig(activeView, (config) => regroupConfig(config, groupColumn, column));
      } else {
        const base = tViews("groupedName", { column: column.label });
        let name = base;
        for (let suffix = 2; views.some((view) => view.name === name); suffix += 1)
          name = `${base} ${suffix}`;
        const created = await createView.mutateAsync({
          name,
          kind: "kanban",
          visibility: "private",
          config: regroupConfig({ ...emptyViewConfig(), ...working }, groupColumn, column),
        });
        setViewIdParam(created.id);
      }
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const dated = liveColumns.filter(
    (column) => column.type === "date" || column.type === "datetime",
  );
  const calendarConfig = tab === "calendar" ? (viewConfig?.calendar ?? null) : null;
  const calendarMode =
    (modePick?.viewId === activeView?.id ? modePick?.mode : null) ??
    calendarConfig?.mode ??
    "month";
  /** A calendar needs a saved view to read: start one laid out by `columnId`. */
  const chooseCalendarDate = async (columnId: string) => {
    // Every Select that calls this offers exactly `dated`.
    const column = dated.find((column) => column.id === columnId)!;
    const base = tViews("calendarName", { column: column.label });
    let name = base;
    for (let suffix = 2; views.some((view) => view.name === name); suffix += 1)
      name = `${base} ${suffix}`;
    try {
      const created = await createView.mutateAsync({
        name,
        kind: "calendar",
        visibility: "private",
        config: {
          ...emptyViewConfig(),
          ...working,
          group_by: null,
          calendar: defaultCalendar(liveColumns, columnId),
        },
      });
      setViewIdParam(created.id);
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const timelineConfig = tab === "timeline" ? (viewConfig?.timeline ?? null) : null;
  const timelineScale =
    (scalePick?.viewId === activeView?.id ? scalePick?.scale : null) ??
    timelineConfig?.scale ??
    "month";
  const startable = timelineStarts(liveColumns);
  /** A timeline needs a saved view to read: start one from `start` to `end`. */
  const chooseTimelineEnd = async (start: string, end: string) => {
    // The Select offers only partners of `start`, which `startable` holds.
    const column = startable.find((column) => column.id === start)!;
    const base = tViews("timelineName", { column: column.label });
    let name = base;
    for (let suffix = 2; views.some((view) => view.name === name); suffix += 1)
      name = `${base} ${suffix}`;
    try {
      const created = await createView.mutateAsync({
        name,
        kind: "timeline",
        visibility: "private",
        config: {
          ...emptyViewConfig(),
          ...working,
          group_by: null,
          timeline: defaultTimeline(liveColumns, start, end),
        },
      });
      setTimelineStart(null);
      setViewIdParam(created.id);
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const saveConfig = (
    view: TableViewRead,
    change: (config: TableViewRead["config"]) => TableViewRead["config"],
  ) => {
    const held = savingRef.current;
    const mine = {
      viewId: view.id,
      config: change(held?.viewId === view.id ? held.config : view.config),
    };
    savingRef.current = mine;
    setSavingConfig(mine);
    const saved = saves.current
      .then(async () => {
        await updateView.mutateAsync({ viewId: view.id, data: { config: mine.config } });
        return true;
      })
      .catch((error: unknown) => {
        toast.error(getErrorMessage(error, tErrors));
        return false;
      })
      .finally(() => {
        // The last change asked for has landed, or failed: the view as read is the truth.
        if (savingRef.current !== mine) return;
        savingRef.current = null;
        setSavingConfig(null);
      });
    saves.current = saved.then(() => undefined);
    return saved;
  };
  const saveKanban = (view: TableViewRead, next: KanbanConfig) =>
    saveConfig(view, (config) => ({ ...config, kanban: next }));
  const saveTimeline = (view: TableViewRead, next: TimelineConfig) =>
    saveConfig(view, (config) => ({ ...config, timeline: next }));
  const saveCalendar = (view: TableViewRead, next: CalendarConfig) =>
    saveConfig(view, (config) => ({ ...config, calendar: next }));
  const isDefaultView = activeView !== null && activeView.id === table.default_view_id;
  const VisibilityIcon = VISIBILITY_ICON[table.visibility];
  const unsaved =
    activeView !== null &&
    activeView.can_manage &&
    JSON.stringify(working) !==
      JSON.stringify({
        display: activeView.config.display ?? DEFAULT_TABLE_DISPLAY,
        filters: activeView.config.filters,
        search: activeView.config.search ?? null,
        sort: activeView.config.sort,
        visible_columns: activeView.config.visible_columns,
        group_by: activeView.config.group_by ?? null,
      });

  /** Save what the screen shows - its records, in its order, its columns - as a CSV file. */
  const exportShown = () => {
    setExporting(true);
    exportRecords(id, {
      include_metadata: true,
      filters: applied,
      search,
      sort,
      columns: columns.filter((column) => !column.system).map((column) => column.id),
    })
      .catch((failure: unknown) => toast.error(getErrorMessage(failure, tErrors)))
      .finally(() => setExporting(false));
  };

  // Share, import, export and archive: the desktop's "…" menu, and plain rows of
  // the header's own menu on a phone.
  const openColumns = () => {
    // The last save's refusal is not about this editing session.
    changeSchema.reset();
    setSchemaOpen(true);
  };
  const moreActions: {
    key: string;
    icon: typeof Share2;
    label: string;
    onSelect: () => void;
    disabled?: boolean;
  }[] = [
    // Columns is the schema editor: opened now and then, so a row here rather
    // than a button beside Triggers on every visit.
    ...(canManage
      ? [{ key: "columns", icon: Settings2, label: t("columns"), onSelect: openColumns }]
      : []),
    ...(!taskBoard
      ? [{ key: "share", icon: Share2, label: t("share"), onSelect: () => setShareOpen(true) }]
      : []),
    ...(canManage
      ? [
          {
            key: "rename",
            icon: Pencil,
            label: tc("rename"),
            onSelect: () => setRenamingTable(true),
          },
        ]
      : []),
    ...(canEdit
      ? [{ key: "import", icon: Upload, label: t("import"), onSelect: () => setImporting(true) }]
      : []),
    {
      key: "export",
      icon: Download,
      label: t("export"),
      onSelect: exportShown,
      disabled: exporting,
    },
    ...(canManage
      ? [
          {
            key: "archive",
            icon: Archive,
            label: tp("archive.action"),
            onSelect: () => {
              // The last attempt's refusal is not about this one.
              archive.reset();
              setArchivingTable(true);
            },
          },
        ]
      : []),
  ];
  // Embedded there is no title to rename in place; the project's page owns its name.
  const menuActions = embedded
    ? moreActions.filter((action) => action.key !== "rename")
    : moreActions;

  /** Show or hide one column on this screen; showing every live one again is `null`. */
  const setShown = (columnId: string, shown: boolean) => {
    const current = visible ?? liveColumns.map((column) => column.id);
    const next = shown
      ? liveColumns
          .map((column) => column.id)
          .filter((id) => id === columnId || current.includes(id))
      : current.filter((id) => id !== columnId);
    setVisible(next.length === liveColumns.length ? null : next);
  };

  /** Write the whole column list as one schema version, as the Columns dialog does. */
  const saveColumns = (next: ColumnInput[], onSaved: (saved: TableRead) => void) =>
    changeSchema.mutate(
      { expected_version: table.schema_version, columns: next },
      {
        onSuccess: onSaved,
        // Only archiving can be refused for what still uses a column, and the
        // archive dialog lists that in place of a toast that names nothing.
        onError: (failure) => {
          if (schemaDependents(failure) !== null) return;
          toast.error(formulaProblem(failure)?.text ?? getErrorMessage(failure, tErrors));
        },
      },
    );
  const columnActions: ColumnActions = {
    onSort: setSort,
    onHide: (column) => setShown(column.id, false),
    ...(canManage && {
      onRename: setRenaming,
      onChangeType: (column: ColumnDef) => {
        // A refusal from the last change belongs to that column, not this one.
        changeSchema.reset();
        setRetyping(column);
      },
      onFill: (column: ColumnDef) => {
        // A refusal from the last change belongs to that column, not this one.
        changeSchema.reset();
        setFilling(column);
      },
      onArchive: (column: ColumnDef) => {
        // A refusal from the last archive belongs to that column, not this one.
        changeSchema.reset();
        setArchiving(column);
      },
    }),
  };

  const secondaryActions = (
    <>
      <Button
        variant="outline"
        size="sm"
        data-tour="table-triggers"
        onClick={() => setTriggersOpen(true)}
      >
        <Zap className="h-4 w-4" aria-hidden />
        {tTriggers("button")}
      </Button>
      {/* On a phone the header already folds these under its own "…", so
          they are rows of that menu rather than a second menu inside it. */}
      {menuActions.map(({ key, icon: Icon, label, onSelect, disabled }) => (
        <Button
          key={key}
          variant="outline"
          size="sm"
          className="md:hidden"
          disabled={disabled}
          onClick={onSelect}
        >
          <Icon className="h-4 w-4" /> {label}
        </Button>
      ))}
      {!phone && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="outline"
              size="sm"
              className="max-md:hidden"
              aria-label={t("more")}
              title={t("more")}
              data-tour="table-columns"
            >
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            // "Rename" opens the title as a field: focus goes there, not
            // back to this menu's button, which would close it at once.
            onCloseAutoFocus={(event) => {
              if (!titleField.current) return;
              event.preventDefault();
              titleField.current.focus();
            }}
          >
            {menuActions.map(({ key, icon: Icon, label, onSelect, disabled }) => (
              <Fragment key={key}>
                {(key === "archive" || (key === "share" && canManage)) && <DropdownMenuSeparator />}
                <DropdownMenuItem disabled={disabled} onSelect={onSelect}>
                  <Icon className="h-4 w-4" /> {label}
                </DropdownMenuItem>
              </Fragment>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </>
  );
  const phoneWorkspace = phone && !embedded;
  const phoneTable = phoneWorkspace && tab === "table";
  // Empty grid and list views already offer Add record in the centre.
  // A task board's New task opens a different form and stays available.
  const inlineAdd =
    phoneWorkspace &&
    !taskBoard &&
    ((tab === "table" && !grid.error && !grid.isLoading && grid.records.length === 0) ||
      (tab === "list" && !recordsError && !recordsLoading && records.length === 0));
  const primaryAction = canEdit && !inlineAdd && (
    <Button
      size={phoneWorkspace ? "icon" : embedded ? "default" : "sm"}
      data-phone-create={phoneWorkspace || undefined}
      onClick={() => (taskBoard ? setCreatingTask(true) : addRecord())}
    >
      <Plus className="h-4 w-4" />{" "}
      <span className={phoneWorkspace ? "sr-only" : undefined}>
        {taskBoard ? tTasks("newTask") : t("addRecord")}
      </span>
    </Button>
  );
  // Embedded, the board has no header of its own: Triggers and the table's
  // actions are rows of the view's "…", and its New task is the page's button.
  const boardItems = embedded ? (
    <>
      <DropdownMenuItem onSelect={() => setTriggersOpen(true)}>
        <Zap className="h-4 w-4" /> {tTriggers("button")}
      </DropdownMenuItem>
      {menuActions.map(({ key, icon: Icon, label, onSelect, disabled }) => (
        <Fragment key={key}>
          {key === "archive" && <DropdownMenuSeparator />}
          <DropdownMenuItem disabled={disabled} onSelect={onSelect}>
            <Icon className="h-4 w-4" /> {label}
          </DropdownMenuItem>
        </Fragment>
      ))}
    </>
  ) : undefined;

  const content = (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Embedded in a project's Tasks tab the project is the page: the
          table's name and breadcrumbs would be a second header inside it, and
          a row of its own buttons a toolbar over the toolbar. */}
      {embedded ? (
        actionsSlot && primaryAction && createPortal(primaryAction, actionsSlot)
      ) : (
        <PageHeader
          className="mb-4"
          title={
            canManage ? (
              <InlineRename
                value={table.name}
                maxLength={MAX_TABLE_LABEL}
                onRename={(name) => renameTable.mutateAsync(name)}
                editing={renamingTable}
                onEditingChange={setRenamingTable}
                fieldRef={titleField}
              />
            ) : (
              table.name
            )
          }
          compactTitle={table.name}
          icon={
            canManage ? (
              <ResourceIconPicker
                kind="table"
                icon={table.icon}
                disabled={updateMetadata.isPending}
                onChange={(icon) => updateMetadata.mutateAsync({ icon })}
              />
            ) : (
              <ResourceIcon kind="table" icon={table.icon} />
            )
          }
          descriptionMode="summary"
          description={table.description ?? undefined}
          breadcrumbs={[{ label: tp("title"), href: ROUTES.TABLES }, { label: table.name }]}
          access={{
            icon: VisibilityIcon,
            label: taskBoard
              ? tTasks(`scope.${taskBoard.scope_kind}`)
              : t(`visibility.${table.visibility}`),
          }}
          secondaryActions={secondaryActions}
          actions={primaryAction}
        />
      )}

      <TableViewersBar tableId={id} columns={columns} className="mb-3" />
      {creatingTask && taskBoard && canEdit && (
        <CreateTaskDialog open onOpenChange={setCreatingTask} board={taskBoard} />
      )}
      {table.archived_at && (
        <ArchivedTableNotice
          archivedAt={table.archived_at}
          canRestore={table.can_restore}
          restoring={unarchive.isPending}
          onRestore={() => unarchive.mutate()}
        />
      )}

      <SplitView
        panel={
          <RecordDetailSheet
            tableId={id}
            columns={table.columns}
            record={openRecord}
            open={!!openRecord}
            onOpenChange={(open) => !open && closeRecord()}
            canEdit={canEdit}
            // Advances the open record only. A commit that lands after the sheet
            // closed must not reopen it, nor swap in a different record - nor
            // step it back: a reload read before a write landed answers after it.
            onRecordUpdated={(updated) =>
              setOpenRecord((current) =>
                current?.id === updated.id && updated.revision >= current.revision
                  ? updated
                  : current,
              )
            }
          />
        }
      >
        <div data-table-workspace aria-label={table.name} className={TABLE_WORKSPACE}>
          {/* One bar: the format, then search, filter, sort and settings, and the
            saved view at its end - where three stacked bands used to be. */}
          <div className={TABLE_TOOLBAR}>
            <div className="flex w-full min-w-0 items-center gap-2 sm:contents">
              {!embedded && (
                <div className="flex flex-col gap-1" data-tour="table-view-tabs">
                  <span id="table-format-label" className="sr-only">
                    {t("formatLabel")}
                  </span>
                  <div className="sm:hidden">
                    <Select
                      value={tab}
                      onValueChange={(next) =>
                        crossfade(document.getElementById("main"), () =>
                          changeFormat(parseTab(next)),
                        )
                      }
                    >
                      <SelectTrigger
                        aria-label={t("formatLabel")}
                        className="w-[7.75rem] gap-1 px-3 text-sm max-[390px]:w-24 max-[390px]:px-1.5 max-[390px]:[&>span_svg]:hidden"
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {VIEW_TABS.map(({ kind, icon: Icon }) => (
                          <SelectItem key={kind} value={kind}>
                            <span className="flex items-center gap-2">
                              <Icon aria-hidden className="text-muted-foreground size-4 shrink-0" />
                              {t(`tabs.${kind}`)}
                            </span>
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <Tabs
                    value={tab}
                    onValueChange={(next) => changeFormat(parseTab(next))}
                    className="hidden sm:block"
                  >
                    <TabsList
                      aria-labelledby="table-format-label"
                      className="bg-foreground/[0.04] h-9 gap-0.5 rounded-lg p-0.5 shadow-none"
                    >
                      {VIEW_TABS.map(({ kind, icon: Icon }) => (
                        <TabsTrigger
                          key={kind}
                          value={kind}
                          title={t(`tabs.${kind}`)}
                          className="data-[state=active]:bg-card h-8 gap-2 rounded-md border-0 px-3 py-0 text-xs data-[state=active]:border-transparent data-[state=active]:shadow-sm"
                        >
                          <Icon aria-hidden="true" className="size-3.5" />
                          {/* Only the open format is named; the rest are icons with
                          their name on hover and for a screen reader. */}
                          <span className="[[data-state=inactive]_&]:sr-only">
                            {t(`tabs.${kind}`)}
                          </span>
                        </TabsTrigger>
                      ))}
                    </TabsList>
                  </Tabs>
                </div>
              )}
              {/* On a phone the format and the saved view are the first row and
                search sits with its filter, sort and settings on the second -
                where search alone took a row and the icons a third. */}
              <div className="order-last ml-auto max-sm:order-none max-sm:flex max-sm:min-w-0 max-sm:flex-1 max-sm:justify-end">
                <ViewSelect
                  kind={tab}
                  views={embedded ? views.filter((view) => view.kind === "kanban") : views}
                  activeViewId={activeView?.id ?? null}
                  onSelect={(value) => {
                    const next = views.find((view) => view.id === value)?.kind ?? tab;
                    if (next !== tab) {
                      setFormatSelection({
                        tableId: id,
                        views: { ...formatViews, [tab]: activeView?.id ?? ALL_RECORDS_VIEW_ID },
                      });
                    }
                    setViewIdParam(value ?? ALL_RECORDS_VIEW_ID);
                    setTab(next);
                  }}
                  canCreate={canEdit}
                  matching={matching}
                  extraItems={boardItems}
                  onCreate={async (name, visibility) => {
                    const created = await createView.mutateAsync({
                      name,
                      kind: tab,
                      visibility,
                      // A new view keeps what the screen is narrowed by now, and a
                      // board the column it is grouped by.
                      config: {
                        ...emptyViewConfig(),
                        ...working,
                        group_by: tab === "kanban" ? groupBy : null,
                        ...calendarPart,
                      },
                    });
                    setViewIdParam(created.id);
                  }}
                  onRename={(viewId, name) => updateView.mutateAsync({ viewId, data: { name } })}
                  meId={meId}
                  onSetVisibility={(viewId, visibility) =>
                    updateView.mutateAsync({ viewId, data: { visibility } })
                  }
                  onDelete={(viewId) =>
                    // Deselected only once it is gone: a refused delete (toasted by the
                    // hook) leaves the view in place and still selected.
                    removeView.mutateAsync(viewId).then(
                      () => {
                        if (viewId === viewIdParam) setViewIdParam(null);
                      },
                      () => undefined,
                    )
                  }
                />
              </div>
            </div>
            <div data-table-view-toolbar className="contents [&>button]:min-h-9">
              {phoneTable && (
                <Button
                  type="button"
                  size="icon"
                  className="size-9"
                  variant="outline"
                  aria-label={showGrid ? tGrid("cards") : t("tabs.table")}
                  onClick={() => setShowGrid((value) => !value)}
                >
                  {showGrid ? <LayoutList /> : <Table2 />}
                </Button>
              )}
              {phoneWorkspace ? (
                <Button
                  type="button"
                  size="icon"
                  variant={searchDraft ? "secondary" : "outline"}
                  aria-label={t("search")}
                  aria-expanded={searchOpen}
                  onClick={() => setSearchOpen((open) => !open)}
                >
                  <Search className="size-4" aria-hidden />
                </Button>
              ) : (
                <SearchInput
                  value={searchDraft}
                  onChange={setSearchDraft}
                  placeholder={t("search")}
                  className={`${TABLE_SEARCH} max-sm:[&>input]:h-11`}
                />
              )}
              <RecordFiltersPopover
                columns={liveColumns.filter(filterable)}
                filters={filters}
                onChange={setFilters}
              />
              <RecordSortPopover columns={allColumns} sort={sort} onChange={setSort} />
              <ViewSettingsPopover
                controls={
                  tab === "kanban" &&
                  groupBy !== null &&
                  (groupable.length > 1 || (activeView?.can_manage && groupColumn)) ? (
                    <div className="flex flex-col gap-3">
                      {groupable.length > 1 && (
                        <div className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
                          {t("kanbanGroupBy")}
                          <Select
                            value={groupBy ?? ""}
                            disabled={groupingPending}
                            onValueChange={(value) => void chooseGrouping(value)}
                          >
                            <SelectTrigger
                              className="h-(--field-height) w-36"
                              aria-label={t("kanbanGroupBy")}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {groupable.map((column) => (
                                <SelectItem key={column.id} value={column.id}>
                                  {column.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                      )}
                      {activeView?.can_manage && groupColumn && (
                        <KanbanSettings
                          columns={table.columns}
                          groupColumn={groupColumn}
                          config={viewConfig?.kanban ?? {}}
                          onChange={(next) => saveKanban(activeView, next)}
                        />
                      )}
                    </div>
                  ) : calendarConfig && activeView?.can_manage ? (
                    <CalendarSettings
                      tableId={id}
                      columns={table.columns}
                      config={calendarConfig}
                      layerNames={layerNames}
                      onChange={(next) => saveCalendar(activeView, next)}
                    />
                  ) : timelineConfig && activeView?.can_manage ? (
                    <TimelineSettings
                      tableId={id}
                      columns={table.columns}
                      config={timelineConfig}
                      onChange={(next) => saveTimeline(activeView, next)}
                    />
                  ) : null
                }
                actions={
                  canManage && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={groupingPending || defaultView.isPending || isDefaultView}
                      title={tViews("defaultHint")}
                      onClick={() =>
                        defaultView.mutate(
                          {
                            view: activeView,
                            kind: tab,
                            // The whole view as last asked for - its Kanban lanes, limits
                            // and sprint included - with what is on screen over it.
                            config: {
                              ...emptyViewConfig(),
                              ...viewConfig,
                              ...working,
                              ...calendarPart,
                            },
                            names: views.map((view) => view.name),
                          },
                          {
                            onSuccess: (view) => {
                              setViewIdParam(view.id);
                              setTab(view.kind);
                            },
                          },
                        )
                      }
                    >
                      {tViews(isDefaultView ? "isDefault" : "setDefault")}
                    </Button>
                  )
                }
                columns={allColumns}
                visible={visible}
                display={display}
                onChange={setDisplay}
                onToggle={(column, shown) => {
                  if (column.system) {
                    const key = column.system;
                    setDisplay((current) => ({
                      ...current,
                      hidden_system_columns: shown
                        ? current.hidden_system_columns.filter((item) => item !== key)
                        : [...current.hidden_system_columns, key],
                    }));
                  } else setShown(column.id, shown);
                }}
              />
              {hidden.length > 0 && (
                <div className="col-span-full sm:col-auto">
                  <HiddenColumnsPopover
                    hidden={hidden}
                    onShow={(column) => setShown(column.id, true)}
                    onShowAll={() => setVisible(null)}
                  />
                </div>
              )}
              {unsaved && (
                <Button
                  variant="outline"
                  size="sm"
                  className="col-span-full sm:col-auto"
                  onClick={() =>
                    // In the same queue as the settings that save themselves, built on
                    // the config they last asked for, so neither overwrites the other.
                    void saveConfig(activeView, (config) => ({ ...config, ...working })).then(
                      (saved) => saved && toast.success(t("viewSaved")),
                    )
                  }
                >
                  <Save className="h-4 w-4" /> {t("saveView")}
                </Button>
              )}
            </div>
          </div>

          <div data-table-view-content className="bg-card flex min-h-0 flex-1 flex-col gap-3">
            <TableImportsStrip tableId={id} canEdit={canEdit} />
            {liveColumns
              .filter((column) => column.fill)
              .map((column) => (
                <ColumnFillStrip key={column.id} tableId={id} column={column} canEdit={canEdit} />
              ))}
            <CellReviewSheet
              tableId={id}
              column={
                liveColumns.find((column) => column.fill && column.id === reviewParam) ?? null
              }
              columns={liveColumns}
              canEdit={canEdit}
              onOpenChange={(open) => {
                if (!open) setReviewParam(null);
              }}
              onOpenRecord={(recordId) => {
                setReviewParam(null);
                setRecordParam(recordId);
              }}
            />
            {viewsError && (
              <Alert className="flex flex-wrap items-center justify-between gap-3">
                <AlertDescription>{getErrorMessage(viewsError, tErrors)}</AlertDescription>
                <Button size="sm" variant="outline" onClick={() => void refetchViews()}>
                  {tc("retry")}
                </Button>
              </Alert>
            )}
            {(tab === "table" ? grid.error : tab === "list" ? recordsError : null) ? (
              <ErrorState
                cta={{
                  label: tc("retry"),
                  onClick: () => void (tab === "table" ? grid.refetch() : refetchRecords()),
                }}
              />
            ) : (
              <>
                {tab === "table" && (
                  // A bounded height, so the grid scrolls its own rows and draws only those in view.
                  <div className="flex min-h-0 flex-1 flex-col">
                    <TableGridView
                      cards={phoneTable && !showGrid}
                      recordColumns={liveColumns}
                      tableId={id}
                      viewId={activeView?.id ?? ALL_RECORDS_VIEW_ID}
                      canEdit={canEdit}
                      onAddRecord={canEdit ? addRecord : undefined}
                      columnActions={canEdit ? columnActions : undefined}
                      onAddColumn={canManage ? () => setAddingColumn(true) : undefined}
                      columns={columns}
                      records={grid.records}
                      allRecordsLoaded={grid.complete}
                      isLoading={grid.isLoading}
                      onEndReached={grid.loadMore}
                      sort={sort}
                      onSort={setSort}
                      onOpenRecord={setOpenRecord}
                      onEditingChange={setEditingCell}
                      onMoveColumn={moveColumn}
                    />
                    {(grid.isFetchingNextPage || grid.truncated) && (
                      <p className="text-muted-foreground mt-2 text-center text-xs">
                        {grid.isFetchingNextPage ? t("loadingMore") : t("truncated")}
                      </p>
                    )}
                  </div>
                )}

                {tab === "kanban" &&
                  (groupBy ? (
                    <TableKanbanView
                      tableId={id}
                      columns={table.columns}
                      shownColumns={columns}
                      groupByColumnId={groupBy}
                      kanban={viewConfig?.kanban ?? null}
                      viewId={activeView?.id ?? null}
                      baseFilters={applied}
                      search={search}
                      sort={sort}
                      onOpenRecord={setOpenRecord}
                      canEdit={canEdit}
                    />
                  ) : (
                    <div className="flex flex-col items-center gap-3 px-9 py-24 text-center sm:py-32">
                      <p className="text-base font-semibold tracking-tight">
                        {t("kanbanGroupTitle")}
                      </p>
                      {groupable.length > 0 ? (
                        <>
                          <p className="text-muted-foreground max-w-md text-sm">
                            {t("kanbanGroupHint")}
                          </p>
                          <Select
                            value=""
                            disabled={groupingPending}
                            onValueChange={(value) => void chooseGrouping(value)}
                          >
                            <SelectTrigger className="w-56" aria-label={t("kanbanGroupBy")}>
                              <SelectValue placeholder={t("kanbanGroupBy")} />
                            </SelectTrigger>
                            <SelectContent>
                              {groupable.map((column) => (
                                <SelectItem key={column.id} value={column.id}>
                                  {column.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </>
                      ) : (
                        <>
                          <p className="text-muted-foreground max-w-md text-sm">
                            {t("kanbanNoGroupable")}
                          </p>
                          {canManage && (
                            <Button size="sm" onClick={() => setAddingColumn(true)}>
                              <Plus className="h-4 w-4" /> {t("kanbanAddColumn")}
                            </Button>
                          )}
                        </>
                      )}
                    </div>
                  ))}

                {tab === "calendar" &&
                  (activeView && calendarConfig ? (
                    <TableCalendarView
                      key={activeView.id}
                      tableId={id}
                      viewId={activeView.id}
                      columns={liveColumns}
                      config={{ ...calendarConfig, mode: calendarMode }}
                      canEdit={canEdit}
                      onModeChange={(mode) => setModePick({ viewId: activeView.id, mode })}
                      onOpenRecord={setOpenRecord}
                      onAddRecord={canEdit ? addRecord : undefined}
                      onLayerNames={setLayerNames}
                      working={{ filters: applied, search }}
                    />
                  ) : (
                    <div className="flex flex-col items-center gap-3 px-9 py-24 text-center sm:py-32">
                      <p className="text-base font-semibold tracking-tight">
                        {t("calendarDateTitle")}
                      </p>
                      {dated.length > 0 && canEdit ? (
                        <>
                          <p className="text-muted-foreground max-w-md text-sm">
                            {t("calendarDateHint")}
                          </p>
                          <Select
                            value=""
                            disabled={createView.isPending}
                            onValueChange={(value) => void chooseCalendarDate(value)}
                          >
                            <SelectTrigger className="w-56" aria-label={t("calendarDateBy")}>
                              <SelectValue placeholder={t("calendarDateBy")} />
                            </SelectTrigger>
                            <SelectContent>
                              {dated.map((column) => (
                                <SelectItem key={column.id} value={column.id}>
                                  {column.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </>
                      ) : (
                        <>
                          <p className="text-muted-foreground max-w-md text-sm">
                            {dated.length > 0 ? t("calendarAskEditor") : t("calendarNoDates")}
                          </p>
                          {canManage && dated.length === 0 && (
                            <Button size="sm" onClick={() => setAddingColumn(true)}>
                              <Plus className="h-4 w-4" /> {t("kanbanAddColumn")}
                            </Button>
                          )}
                        </>
                      )}
                    </div>
                  ))}

                {tab === "timeline" &&
                  (activeView && timelineConfig ? (
                    <TableTimelineView
                      key={activeView.id}
                      tableId={id}
                      viewId={activeView.id}
                      columns={liveColumns}
                      config={{ ...timelineConfig, scale: timelineScale }}
                      canEdit={canEdit}
                      onScaleChange={(scale) => setScalePick({ viewId: activeView.id, scale })}
                      onOpenRecord={setOpenRecord}
                      working={{ filters: applied, search }}
                    />
                  ) : (
                    <div className="flex flex-col items-center gap-3 px-9 py-24 text-center sm:py-32">
                      <p className="text-base font-semibold tracking-tight">{t("timelineTitle")}</p>
                      {startable.length > 0 && canEdit ? (
                        <>
                          <p className="text-muted-foreground max-w-md text-sm">
                            {t("timelineHint")}
                          </p>
                          <div className="flex flex-wrap justify-center gap-2">
                            <Select
                              value={timelineStart ?? ""}
                              disabled={createView.isPending}
                              onValueChange={setTimelineStart}
                            >
                              <SelectTrigger className="w-44" aria-label={t("timelineStart")}>
                                <SelectValue placeholder={t("timelineStart")} />
                              </SelectTrigger>
                              <SelectContent>
                                {startable.map((column) => (
                                  <SelectItem key={column.id} value={column.id}>
                                    {column.label}
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                            <Select
                              value=""
                              disabled={timelineStart === null || createView.isPending}
                              onValueChange={(value) =>
                                void chooseTimelineEnd(timelineStart as string, value)
                              }
                            >
                              <SelectTrigger className="w-44" aria-label={t("timelineEnd")}>
                                <SelectValue placeholder={t("timelineEnd")} />
                              </SelectTrigger>
                              <SelectContent>
                                {startable
                                  .filter(
                                    (column) =>
                                      column.id !== timelineStart &&
                                      column.type ===
                                        startable.find((start) => start.id === timelineStart)?.type,
                                  )
                                  .map((column) => (
                                    <SelectItem key={column.id} value={column.id}>
                                      {column.label}
                                    </SelectItem>
                                  ))}
                              </SelectContent>
                            </Select>
                          </div>
                        </>
                      ) : (
                        <>
                          <p className="text-muted-foreground max-w-md text-sm">
                            {startable.length > 0 ? t("timelineAskEditor") : t("timelineNoDates")}
                          </p>
                          {canManage && startable.length === 0 && (
                            <Button size="sm" onClick={() => setAddingColumn(true)}>
                              <Plus className="h-4 w-4" /> {t("kanbanAddColumn")}
                            </Button>
                          )}
                        </>
                      )}
                    </div>
                  ))}

                {tab === "list" && (
                  <>
                    <TableListView
                      columns={columns}
                      records={records}
                      isLoading={recordsLoading}
                      onOpenRecord={setOpenRecord}
                      onAddRecord={canEdit ? () => addRecord() : undefined}
                    />
                    {(page > 0 || hasMore) && (
                      <div className="mt-3">
                        <HasMorePager
                          page={page}
                          hasMore={hasMore}
                          isLoading={recordsLoading || recordsPlaceholder}
                          onPage={setPage}
                        />
                      </div>
                    )}
                  </>
                )}
              </>
            )}
            {phoneWorkspace && searchOpen && (
              <div ref={focusRecordSearch} className="flex shrink-0 items-center gap-2 px-3 pb-3">
                <SearchInput
                  value={searchDraft}
                  onChange={setSearchDraft}
                  placeholder={t("search")}
                  className="min-w-0 flex-1 [&>input]:h-12 [&>input]:rounded-2xl [&>input]:shadow-sm"
                />
              </div>
            )}
          </div>
        </div>
      </SplitView>

      {canEdit && (
        <>
          <RenameColumnDialog
            column={renaming}
            onOpenChange={(open) => !open && setRenaming(null)}
            isSaving={changeSchema.isPending}
            onRename={(column, label) =>
              saveColumns(
                currentColumns(table.columns).map((input) =>
                  input.id === column.id ? { ...input, label } : input,
                ),
                () => setRenaming(null),
              )
            }
          />
          <ChangeTypeDialog
            table={table}
            column={retyping}
            onOpenChange={(open) => !open && setRetyping(null)}
            isSaving={changeSchema.isPending}
            error={changeSchema.error}
            onChange={(change) =>
              changeSchema.mutate(change, { onSuccess: () => setRetyping(null) })
            }
          />
          <ColumnFillDialog
            table={table}
            column={filling}
            onOpenChange={(open) => !open && setFilling(null)}
            isSaving={changeSchema.isPending}
            error={changeSchema.error}
            onSave={(column, fill) =>
              changeSchema.mutate(
                {
                  expected_version: table.schema_version,
                  columns: currentColumns(table.columns).map((input) => {
                    if (input.id !== column.id) return input;
                    const { fill: _previous, ...rest } = input;
                    return fill === null ? rest : { ...rest, fill };
                  }),
                },
                {
                  // Saved, the dialog stays open on the column as it now is: the
                  // estimate and Start are what come next.
                  onSuccess: (saved) =>
                    setFilling(
                      fill === null
                        ? null
                        : (saved.columns.find((candidate) => candidate.id === column.id) ?? null),
                    ),
                },
              )
            }
          />
          <AddColumnDialog
            open={addingColumn}
            columns={table.columns}
            onOpenChange={setAddingColumn}
            isSaving={changeSchema.isPending}
            onAdd={(column) =>
              saveColumns([...currentColumns(table.columns), column], (saved) => {
                setAddingColumn(false);
                // A column just added is one the person wants to see, even on a
                // screen that shows only some: labels are unique among live columns.
                const added = saved.columns.find(
                  (candidate) => !candidate.archived && candidate.label === column.label,
                );
                if (visible !== null && added) setVisible([...visible, added.id]);
              })
            }
          />
          <ConfirmDialog
            open={archiving !== null}
            onOpenChange={(open) => !open && setArchiving(null)}
            title={tMenu("archiveTitle", { column: archiving?.label ?? "" })}
            description={tMenu("archiveDescription")}
            confirmLabel={tMenu("archive")}
            destructive
            loading={changeSchema.isPending}
            onConfirm={() =>
              saveColumns(
                currentColumns(table.columns).map((input) =>
                  input.id === archiving?.id ? { ...input, archived: true } : input,
                ),
                () => setArchiving(null),
              )
            }
          >
            <SchemaDependents error={changeSchema.error} />
          </ConfirmDialog>
        </>
      )}

      {canEdit && (
        <ArchiveTableDialog
          open={archivingTable}
          onOpenChange={setArchivingTable}
          name={table.name}
          loading={archive.isPending}
          error={archive.error}
          onConfirm={() => archive.mutate(undefined, { onSuccess: () => setArchivingTable(false) })}
        />
      )}

      {canEdit && (
        <ImportCsvDialog
          tableId={id}
          columns={liveColumns.filter((column) => !READ_ONLY_TYPES.has(column.type))}
          open={importing}
          onOpenChange={setImporting}
        />
      )}

      {canEdit && (
        <NewRecordDialog
          tableId={id}
          columns={table.columns}
          key={addCount}
          open={addingRecord !== null}
          initial={addingRecord ?? undefined}
          onOpenChange={(open) => {
            if (!open) setAddingRecord(null);
          }}
        />
      )}

      {canEdit && (
        <SchemaEditorDialog
          open={schemaOpen}
          onOpenChange={setSchemaOpen}
          table={table}
          onSave={(cols, retyping) =>
            changeSchema.mutate(
              { expected_version: table.schema_version, columns: cols, ...retyping },
              { onSuccess: () => setSchemaOpen(false) },
            )
          }
          isSaving={changeSchema.isPending}
          error={changeSchema.error}
        />
      )}

      <Sheet open={triggersOpen} onOpenChange={setTriggersOpen}>
        <SheetContent side="right" className="w-full sm:w-[28rem]">
          <SheetHeader>
            <SheetTitle>{tTriggers("sheetTitle")}</SheetTitle>
            <SheetClose onClick={() => setTriggersOpen(false)} />
          </SheetHeader>
          <div className="overflow-y-auto p-4">
            <TableTriggersPanel tableId={id} columns={table.columns} canEdit={canEdit} />
          </div>
        </SheetContent>
      </Sheet>

      <Dialog
        open={shareOpen}
        onOpenChange={(open) => {
          setShareOpen(open);
          // A visibility change there is this table's own field: the badge
          // above and the catalog both read it.
          if (!open) void refreshTable();
        }}
      >
        <DialogContent className={`${DIALOG_SCROLL} ${DIALOG_FORM}`}>
          <DialogHeader>
            <DialogTitle>{t("shareTitle", { name: table.name })}</DialogTitle>
            <DialogDescription>{t("shareDescription")}</DialogDescription>
          </DialogHeader>
          <SharingPanel resourceType="table" resourceId={id} canManage={canEdit} />
        </DialogContent>
      </Dialog>
    </div>
  );
  return <TableDisplayContext value={display}>{content}</TableDisplayContext>;
}
