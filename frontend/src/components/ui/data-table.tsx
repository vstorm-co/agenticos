"use client";

import { usePageToolbarSlot } from "@/components/ui/page-toolbar-slot";
import { UndoButton, UndoRow } from "@/components/ui/undo-row";
import { useRemovalStore } from "@/stores/removal-store";
import { Search } from "lucide-react";
import { EmptyIllustration } from "@/components/illustrations/empty-illustration";

import { useChanged } from "@/hooks/use-changed";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { PAGE_SIZE } from "@/components/ui/list-controls";
import { PaginationBar } from "@/components/ui/pagination-bar";
import { SortButton } from "@/components/ui/sort-button";
import { StickyScrollbar } from "@/components/ui/sticky-scrollbar";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";
import { Button } from "./button";
import { ColumnsMenu, HeadingMenu, TableChips, TableSheet } from "./data-table-menu";
import type { Column, TableSort } from "./data-table-model";
import { useTableControlsSlot } from "./table-controls-slot";
import { useTableView } from "./use-table-view";

export type { Column, TableSort } from "./data-table-model";

/** Cell widths for the loading rows, cycled so a column does not read as one bar. */
const SKELETON_WIDTHS = ["w-20", "w-14", "w-24", "w-16"] as const;

/** Tailwind classes that hide a column until the given breakpoint. */
const hideBelowClass = {
  sm: "hidden sm:table-cell",
  md: "hidden md:table-cell",
  lg: "hidden lg:table-cell",
} as const;

interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[] | undefined;
  /** For resource lists with a dedicated detail view. Sorting and paging stay with the table. */
  phoneRow?: (row: T) => ReactNode;
  /**
   * An action row after the records, inside the same scroll container. In a
   * `fillHeight` table it is pinned to the bottom with the footer, so adding a
   * record is in the same place however many rows there are.
   */
  afterRows?: ReactNode;
  getRowKey: (row: T, index: number) => string;
  /**
   * This table is the page's one list: on a phone the button that sorts and filters it
   * joins the page's actions, instead of a line of its own.
   */
  pageList?: boolean;
  /** What the caller's own search narrowed `rows` by. A new one starts at the first page. */
  query?: string;
  loading?: boolean;
  /** Shown when not loading and rows is empty. */
  empty?: ReactNode;
  /**
   * Shown instead of the empty state when the request failed.
   *
   * Without it, a query that answered 502 and a collection with nothing in it
   * render the same pixels — and "no runs yet" is a far more reassuring sentence
   * than the truth. That is a live defect on another page (#32), and the reason
   * this is a separate prop rather than something a caller folds into `empty`:
   * a caller that has to remember is a caller that will not.
   */
  error?: ReactNode;
  onRowClick?: (row: T) => void;
  /** A row that a delete can be taken back on: the key it is deleted under, and its name. */
  removal?: (row: T) => { key: string; name: string };
  /**
   * Which row is the one currently open somewhere else - a detail panel beside
   * the table, usually.
   *
   * Without it a list that opens a panel gives no answer to "which of these am I
   * looking at", and stepping through rows from inside the panel moves a
   * selection nothing on screen shows.
   */
  isRowActive?: (row: T) => boolean;
  /**
   * Which rows a person has ticked for a bulk action.
   *
   * Not the same answer as `isRowActive`: several rows can be ticked while one
   * is open, and a tick is a choice still to act on rather than a place. So it
   * takes a fainter tint and no rule, and the row carries `data-selected` for a
   * cell that has to follow it (a pinned cell paints its own background).
   */
  isRowSelected?: (row: T) => boolean;
  /**
   * Fill the height its container gives it, scrolling the rows rather than the
   * page - and pinning the column headers while they scroll.
   *
   * For a list that shares the screen with something else: a wall of numbers
   * whose headers have scrolled off says nothing, and a page-level scroll takes
   * the filters and the pager with it. The header can only pin here because this
   * component owns the scroll container - the horizontal one it already had
   * becomes the vertical one too, and `sticky` resolves against it. Below `md`
   * the table takes its rows' height and the page scrolls instead, unless it
   * draws a window of rows (`rowHeight`) or loads more (`onEndReached`).
   */
  fillHeight?: boolean;
  /** A grid of cells rather than a list of records: rules between columns, square rows. */
  sheet?: boolean;
  /** Page a complete in-memory collection after sorting. Never use with server paging or infinite loading. */
  clientPagination?: boolean;
  /** Page size for a client-paged collection; defaults to the standard list size. */
  pageSize?: number;
  /** Stack compact, non-virtual tables into labeled rows in narrow containers. */
  stackOnNarrow?: boolean;
  /** Number of skeleton rows while loading. */
  skeletonRows?: number;
  /**
   * A few figures inside a card or a widget rather than a page's own list: short
   * rows that start and end on the edge of what holds them.
   */
  dense?: boolean;
  className?: string;
  /** The current sort when the server sorts. Owned by the caller, shown here. */
  sort?: TableSort;
  /**
   * Asked to sort: the table works out the next state and hands it over whole, so
   * no caller writes its own toggle again. Omit it to sort in the client by each
   * column's `value`.
   */
  onSort?: (sort: TableSort) => void;
  /** Where client-side sorting starts, and what a hidden column's order gives way to. */
  defaultSort?: TableSort;
  /**
   * The height of every row, in pixels, to draw only the rows in view - for a
   * list of thousands, where a row per record would be a DOM the browser cannot
   * scroll. Needs `fillHeight`, since the rows in view are the scroll
   * container's. A row that grows past it only shifts the window by a few rows,
   * which the rows drawn either side of the viewport absorb.
   */
  rowHeight?: number;
  /** Called as the scroll nears the last row, to load the next page into `rows`. */
  onEndReached?: () => void;
}

/** Rows drawn beyond each edge of the viewport, so a fast scroll never shows a gap. */
const OVERSCAN = 8;

const alignClass = { left: "text-left", right: "text-right", center: "text-center" } as const;

/**
 * Flat, theme-aware table with built-in loading, empty and error states and
 * sortable headers — the one table primitive (#139).
 *
 * A heading with a `kind` is a menu: it sorts, filters by the values the column
 * really holds, groups and hides. Two kinds of list, one menu - a list the client
 * holds whole is this component's problem (`value`), and a list the server pages is
 * a request (`sort`/`onSort` and a column's `filter`), because sorting or filtering
 * page one of three claims an answer about rows nobody has seen. What is switched on
 * stands in one line above the rows; there is no line while nothing is.
 */
export function DataTable<T>({
  columns: allColumns,
  rows,
  phoneRow,
  afterRows,
  getRowKey,
  loading,
  empty,
  error,
  onRowClick,
  removal,
  isRowActive,
  isRowSelected,
  fillHeight = false,
  dense = false,
  sheet = false,
  clientPagination = false,
  pageSize = PAGE_SIZE,
  stackOnNarrow = false,
  skeletonRows = 6,
  pageList = false,
  query,
  className,
  sort,
  onSort,
  defaultSort,
  rowHeight,
  onEndReached,
}: DataTableProps<T>) {
  const t = useTranslations("ui");
  const phone = usePhoneLayout();
  const [page, setPage] = useState(0);
  const view = useTableView({
    columns: allColumns,
    rows,
    loading,
    sort,
    onSort,
    defaultSort,
    onChange: () => setPage(0),
  });
  if (useChanged(query)) setPage(0);
  const { columns, rows: visible } = view;
  const activeSort = view.sort;
  const listSlot = useTableControlsSlot();
  const pageSlot = usePageToolbarSlot();
  const controlsSlot = (pageList ? pageSlot : null) ?? listSlot;

  const requestSort = (key: string) =>
    onSort?.(
      activeSort?.by === key
        ? { by: key, dir: activeSort.dir === "asc" ? "desc" : "asc" }
        : { by: key, dir: "desc" },
    );

  const removals = useRemovalStore((state) => state.phases);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewport, setViewport] = useState(0);
  useEffect(() => {
    const element = scrollRef.current;
    if (!rowHeight || !element) return;
    const observer = new ResizeObserver(() => setViewport(element.clientHeight));
    observer.observe(element);
    setViewport(element.clientHeight);
    return () => observer.disconnect();
  }, [rowHeight]);

  const recordCount = visible?.length ?? 0;
  const currentPage = Math.min(page, Math.max(0, Math.ceil(recordCount / pageSize) - 1));
  const pageOffset = clientPagination ? currentPage * pageSize : 0;
  const pageRows = clientPagination ? visible?.slice(pageOffset, pageOffset + pageSize) : visible;
  useEffect(() => {
    if (clientPagination && scrollRef.current) scrollRef.current.scrollTop = 0;
  }, [clientPagination, currentPage, activeSort]);

  const total = pageRows?.length ?? 0;
  const first = rowHeight ? Math.max(0, Math.floor(scrollTop / rowHeight) - OVERSCAN) : 0;
  const lastRow = rowHeight
    ? Math.min(total, Math.ceil((scrollTop + viewport) / rowHeight) + OVERSCAN)
    : total;
  const drawn = rowHeight ? pageRows?.slice(first, lastRow) : pageRows;

  const onScroll = (element: HTMLDivElement) => {
    if (rowHeight) setScrollTop(element.scrollTop);
    const remaining = element.scrollHeight - element.scrollTop - element.clientHeight;
    if (onEndReached && remaining < (rowHeight ?? 48) * OVERSCAN) onEndReached();
  };

  // A failure wins over emptiness, because a failed request has no rows either
  // and would otherwise be drawn as a collection with nothing in it.
  const showError = !loading && error != null;
  const showEmpty = !loading && !showError && visible?.length === 0;
  // The filters emptied it, not the list: said here, with the way back beside it.
  const noMatch = showEmpty && view.filtered.length > 0;
  const showRows = !loading && !showError && !showEmpty;
  const showFooter = showRows && columns.some((col) => col.footer !== undefined);
  // A sheet keeps its add row and its figures at the bottom of the view, as a
  // spreadsheet does: under three rows they hung in the middle of the page.
  const pinBottom = fillHeight && showRows && (showFooter || afterRows !== undefined);
  // On a phone a list is as tall as its rows and the page scrolls. A window of
  // rows or a load-more needs its own scroll container, so it keeps one there too.
  const ownsScroll = rowHeight !== undefined || onEndReached !== undefined;

  const pager = clientPagination && !showError && recordCount > pageSize && (
    <div className="border-border shrink-0 px-(--card-pad) py-3 max-md:pt-5 md:border-t">
      <PaginationBar
        page={currentPage}
        pageSize={pageSize}
        total={recordCount}
        isLoading={loading || showError}
        onPage={setPage}
      />
    </div>
  );

  const startsGroup = (index: number) => {
    const row = pageRows?.[index];
    const before = pageRows?.[index - 1];
    return (
      view.group !== null &&
      row !== undefined &&
      (before === undefined || view.groupLabel(before)?.value !== view.groupLabel(row)?.value)
    );
  };
  const groupHeading = (row: T) => {
    const group = view.groupLabel(row);
    return (
      <span className="text-foreground flex items-center gap-2 text-sm font-semibold">
        {group?.icon}
        {group?.label}
      </span>
    );
  };

  // Filters that leave no row keep the headings: the menu that set them is still open.
  const hasRows = !showError && ((rows?.length ?? 0) > 0 || view.filtered.length > 0);
  // Headings on screen are their own menus; the sheet is for rows without them.
  const offersSheet =
    hasRows && !sheet && view.named.length > 0 && (phoneRow !== undefined || stackOnNarrow);
  const inSlot = phone && controlsSlot !== null;
  const hasChips = view.filtered.length > 0 || view.group !== null;
  // The chips, and on a phone or in a narrow column the button that stands in for
  // the headings: beside the list's search where it has one, else over the rows.
  const controls = !showError && view.named.length > 0 && (
    <>
      {offersSheet && inSlot && createPortal(<TableSheet view={view} />, controlsSlot)}
      <div
        data-slot="table-controls"
        className={cn(
          "flex min-w-0 flex-wrap items-center gap-2 px-(--card-pad) empty:hidden in-data-[list-frame=page]:px-3",
          hasChips && "py-2",
          "[.phone-catalog_&]:px-0",
        )}
      >
        <TableChips view={view} />
        {offersSheet && !inSlot && (phone || stackOnNarrow) && (
          <TableSheet
            view={view}
            className={cn("ms-auto", !phone && "hidden @max-md/table:grid")}
          />
        )}
      </div>
    </>
  );
  const last = columns.at(-1);
  // The columns icon ends the heading row: over the row actions, or in a cell of its own
  // where that heading is a menu itself or gives way to a narrow screen.
  const columnsMenu = view.choosable && hasRows && <ColumnsMenu view={view} />;
  const iconColumn =
    Boolean(columnsMenu) &&
    (last?.kind !== undefined || last?.hideBelow === "lg" || (phone && !!last?.hideBelow));
  const span = columns.length + Number(iconColumn);

  const noMatchNote = (
    <div className="flex flex-col items-center gap-3 py-12">
      <p className="text-foreground text-sm font-medium">{t("table.nothingMatches")}</p>
      <Button variant="outline" size="sm" onClick={view.clear}>
        {t("clearFilters")}
      </Button>
    </div>
  );

  if (phone && phoneRow && (showRows || noMatch) && !ownsScroll && !afterRows && !showFooter) {
    return (
      <div className="phone-catalog flex min-w-0 flex-col">
        {controls}
        {noMatch && noMatchNote}
        {pageRows?.map((row, i) => (
          <Fragment key={getRowKey(row, i)}>
            {startsGroup(i) && <h3 className="px-2 pt-4 pb-1">{groupHeading(row)}</h3>}
            {removal ? (
              <UndoRow removalKey={removal(row).key} name={removal(row).name}>
                {phoneRow(row)}
              </UndoRow>
            ) : (
              phoneRow(row)
            )}
          </Fragment>
        ))}
        {pager}
      </div>
    );
  }
  return (
    <div
      data-slot="data-table"
      data-rows={sheet ? "sheet" : "list"}
      className={cn(
        "overflow-hidden",
        dense &&
          "[&_td]:py-1.5 [&_td:first-child]:ps-0! [&_td:last-child]:pe-0! [&_th]:h-8 [&_th:first-child]:ps-0! [&_th:last-child]:pe-0! [&>div]:px-0!",
        !sheet && "@container/table",
        stackOnNarrow &&
          "@container/table @max-md/table:[&_table]:block @max-md/table:[&_tbody]:block @max-md/table:[&_thead]:hidden @max-md/table:[&_tr]:flex @max-md/table:[&_tr]:flex-wrap",
        fillHeight &&
          (ownsScroll ? "flex min-h-0 flex-1 flex-col" : "flex flex-col md:min-h-0 md:flex-1"),
        className,
      )}
    >
      {controls}
      <div
        ref={scrollRef}
        onScroll={(event) => onScroll(event.currentTarget)}
        className={cn(
          "scrollbar-thin overflow-x-auto overscroll-x-contain",
          fillHeight &&
            (ownsScroll
              ? "min-h-0 flex-1 overflow-y-auto"
              : "md:min-h-0 md:flex-1 md:overflow-y-auto"),
          fillHeight && showEmpty && "flex flex-col",
        )}
      >
        {/* Explicit roles retain semantics when narrow-container CSS changes display
            types. Tabular figures throughout: a count, a cost or an id lines its
            digits up down a column whether or not the column is right-aligned. */}
        <table
          role={stackOnNarrow ? "table" : undefined}
          className={cn(
            "w-full border-collapse text-sm leading-5 tabular-nums",
            pinBottom && "h-full",
          )}
          aria-busy={loading || undefined}
        >
          {/* No column headings over no rows: an empty table read as a grid
              with a hole in it, the empty state boxed again inside it. */}
          <thead
            role={stackOnNarrow ? "rowgroup" : undefined}
            // Opaque, so a pinned header never lets the rows under it show through.
            className={cn(
              // Only a pinned header has anything to hide.
              fillHeight && (pageList ? "bg-background" : "bg-card"),
              fillHeight && "sticky top-0 z-10",
              showEmpty && !noMatch && "hidden",
            )}
          >
            <tr role={stackOnNarrow ? "row" : undefined} className="border-foreground/20 border-b">
              {columns.map((col) => {
                const sortsHere = view.canSort(col);
                const sorted = sortsHere && activeSort?.by === col.key ? activeSort : null;
                return (
                  <th
                    key={col.key}
                    role={stackOnNarrow ? "columnheader" : undefined}
                    scope="col"
                    aria-sort={
                      sorted ? (sorted.dir === "asc" ? "ascending" : "descending") : undefined
                    }
                    className={cn(
                      // One line: a two-word heading wrapped to two rows made every
                      // header taller than the rows under it.
                      // A fixed height rather than padding alone, so a sortable
                      // heading (a button) and a plain one sit on the same line.
                      "px-3 leading-5 whitespace-nowrap",
                      sheet || dense
                        ? "text-muted-foreground h-9 py-1.5 text-xs font-medium"
                        : "text-foreground h-12 py-1 text-base font-semibold",
                      alignClass[col.align ?? "left"],
                      col.hideBelow && hideBelowClass[col.hideBelow],
                      col.className,
                    )}
                  >
                    {sortsHere && col.kind === undefined ? (
                      <SortButton
                        active={sorted !== null}
                        direction={sorted?.dir ?? "desc"}
                        onClick={() => requestSort(col.key)}
                      >
                        {col.header}
                      </SortButton>
                    ) : col === last && !iconColumn && columnsMenu ? (
                      <span className="sr-only">{col.header}</span>
                    ) : hasRows ? (
                      <HeadingMenu view={view} column={col} />
                    ) : (
                      col.header
                    )}
                    {col === last && !iconColumn && columnsMenu}
                  </th>
                );
              })}
              {iconColumn && <th className="w-12 py-1 ps-0 pe-2">{columnsMenu}</th>}
            </tr>
          </thead>
          <tbody
            role={stackOnNarrow ? "rowgroup" : undefined}
            // Layers inside a row stay among the rows: an overlapped stack of faces
            // would otherwise be drawn over the pinned header.
            className="isolate"
          >
            {loading &&
              Array.from({ length: skeletonRows }).map((_, i) => (
                <tr
                  role={stackOnNarrow ? "row" : undefined}
                  key={`sk-${i}`}
                  data-loading-row
                  style={rowHeight ? { height: rowHeight } : undefined}
                  // As tall as a row with a face and two lines, so the list does
                  // not grow under the reader when its rows arrive.
                  className={cn("border-border/60 border-b last:border-0", dense ? "h-10" : "h-16")}
                >
                  {columns.map((col, index) => (
                    <td
                      role={stackOnNarrow ? "cell" : undefined}
                      key={col.key}
                      className={cn(
                        "px-3 py-1 @max-md/table:py-2",
                        col.hideBelow && hideBelowClass[col.hideBelow],
                        col.className,
                      )}
                    >
                      {stackOnNarrow && col.header && (
                        <span
                          data-slot="stacked-column-label"
                          className="text-muted-foreground mb-1 hidden text-xs font-medium @max-md/table:block"
                        >
                          {col.stackedLabel ?? col.header}
                        </span>
                      )}
                      {index === 0 ? (
                        <div className="flex items-center gap-3">
                          <div className="bg-foreground/10 size-9.5 shrink-0 animate-pulse rounded-full" />
                          <div className="min-w-0 flex-1 space-y-2">
                            <div className="bg-foreground/10 h-3.5 w-40 max-w-full animate-pulse rounded" />
                            <div className="bg-foreground/[0.06] h-3 w-24 max-w-full animate-pulse rounded" />
                          </div>
                        </div>
                      ) : (
                        <div
                          className={cn(
                            "bg-foreground/10 h-3.5 max-w-full animate-pulse rounded",
                            SKELETON_WIDTHS[(i + index) % SKELETON_WIDTHS.length],
                          )}
                        />
                      )}
                    </td>
                  ))}
                </tr>
              ))}

            {!loading && first > 0 && (
              <tr aria-hidden="true" style={{ height: first * (rowHeight as number) }} />
            )}
            {!loading &&
              drawn?.map((row, offset) => {
                const removed = removal?.(row);
                const phase = removed && removals[removed.key];
                if (phase === "sent") return null;
                const opens = phase === undefined ? onRowClick : undefined;
                return (
                  <Fragment key={getRowKey(row, pageOffset + first + offset)}>
                    {startsGroup(first + offset) && (
                      <tr data-slot="group">
                        <th
                          scope="rowgroup"
                          colSpan={span}
                          className="h-12 px-3 pt-4 pb-1 text-left"
                        >
                          {groupHeading(row)}
                        </th>
                      </tr>
                    )}
                    <tr
                      role={stackOnNarrow ? "row" : undefined}
                      style={rowHeight ? { height: rowHeight } : undefined}
                      onClick={opens ? () => opens(row) : undefined}
                      tabIndex={opens ? 0 : undefined}
                      onKeyDown={
                        opens
                          ? (event) => {
                              // A control inside the row keeps its own keyboard action.
                              if (event.target !== event.currentTarget) return;
                              if (event.key === "Enter" || event.key === " ") {
                                event.preventDefault();
                                opens(row);
                              }
                            }
                          : undefined
                      }
                      // `aria-selected` as well as the tint, because "which row is
                      // open" is an answer a screen reader needs too, and a colour
                      // is not one.
                      aria-selected={
                        isRowActive || isRowSelected
                          ? Boolean(isRowActive?.(row) || isRowSelected?.(row))
                          : undefined
                      }
                      data-selected={isRowSelected?.(row) || undefined}
                      data-open={isRowActive?.(row) || undefined}
                      className={cn(
                        // `group/row`: a cell can answer the row's hover or focus -
                        // a row number that turns into its checkbox, say.
                        "group/row border-border/60 border-b transition-colors last:border-0 motion-reduce:transition-none",
                        !dense && !sheet && !rowHeight && "@md/table:h-16",
                        phase === "held" && "relative [&>td]:static! [&>td>*]:invisible",
                        opens &&
                          "hover:bg-accent focus-visible:bg-accent focus-visible:outline-ring cursor-pointer focus-visible:outline-2 focus-visible:-outline-offset-2",
                        isRowSelected?.(row) && "bg-primary/5 hover:bg-primary/[0.07]",
                        isRowActive?.(row) && "bg-control-active hover:bg-control-active",
                      )}
                    >
                      {columns.map((col, index) => (
                        <td
                          role={stackOnNarrow ? "cell" : undefined}
                          key={col.key}
                          data-column={stackOnNarrow ? col.key : undefined}
                          className={cn(
                            "text-foreground px-3 py-1 @max-md/table:py-2",
                            alignClass[col.align ?? "left"],
                            col.hideBelow && hideBelowClass[col.hideBelow],
                            col.className,
                          )}
                        >
                          {stackOnNarrow && col.header && (
                            <span
                              data-slot="stacked-column-label"
                              className="text-muted-foreground mb-1 hidden text-xs font-medium @max-md/table:block"
                            >
                              {col.stackedLabel ?? col.header}
                            </span>
                          )}
                          {col.cell(row)}
                          {index === 0 && removed && phase === "held" && (
                            <UndoButton
                              removalKey={removed.key}
                              name={removed.name}
                              className="visible! rounded-none"
                            />
                          )}
                        </td>
                      ))}
                      {iconColumn && <td aria-hidden="true" className="p-0" />}
                    </tr>
                  </Fragment>
                );
              })}
            {!loading && lastRow < total && (
              <tr
                aria-hidden="true"
                style={{ height: (total - lastRow) * (rowHeight as number) }}
              />
            )}
            {!loading && !showError && afterRows && !pinBottom && (
              <tr>
                <td colSpan={span} className="p-0">
                  {afterRows}
                </td>
              </tr>
            )}
            {/* Takes the height the rows leave, so the pinned rows below sit at
                the bottom of a short table; a table taller than the view has
                none left and it collapses. */}
            {pinBottom && <tr aria-hidden="true" data-slot="filler" className="h-full" />}
          </tbody>
          {(showFooter || pinBottom) && (
            <tfoot
              role={stackOnNarrow ? "rowgroup" : undefined}
              // Opaque, like the header, so rows scrolling under it never show through.
              className={cn("bg-card", fillHeight && "sticky bottom-0 z-10")}
            >
              {pinBottom && afterRows && (
                <tr className="border-border border-t">
                  <td colSpan={span} className="p-0">
                    {afterRows}
                  </td>
                </tr>
              )}
              {showFooter && (
                <tr role={stackOnNarrow ? "row" : undefined} className="border-border border-t">
                  {columns.map((col) => (
                    <td
                      role={stackOnNarrow ? "cell" : undefined}
                      key={col.key}
                      className={cn(
                        "h-9 px-3 py-0",
                        alignClass[col.align ?? "left"],
                        col.hideBelow && hideBelowClass[col.hideBelow],
                        col.className,
                      )}
                    >
                      {col.footer}
                    </td>
                  ))}
                  {iconColumn && <td className="p-0" />}
                </tr>
              )}
            </tfoot>
          )}
        </table>

        {showError && (
          <div className="text-destructive-ink px-4 py-6 text-center text-sm" role="alert">
            {error}
          </div>
        )}

        {showEmpty && (
          // The table is the frame: an empty state that brings its own border and
          // fill is drawn without them here.
          <div
            className={cn(
              "text-muted-foreground text-center text-sm [&>*]:border-0 [&>*]:bg-transparent",
              !empty && !noMatch && "px-4 py-6",
              fillHeight && "flex flex-1 flex-col justify-center",
            )}
          >
            {noMatch ? (
              noMatchNote
            ) : typeof empty === "string" || empty == null ? (
              <div className="flex flex-col items-center justify-center gap-3 py-6">
                <EmptyIllustration icon={Search} />
                <p className="text-foreground text-sm font-medium">{empty ?? t("noResults")}</p>
              </div>
            ) : (
              empty
            )}
          </div>
        )}
      </div>
      {/* Its own bar is under the last row; this one floats while that is off screen. */}
      <StickyScrollbar target={scrollRef} />
      {pager}
    </div>
  );
}
