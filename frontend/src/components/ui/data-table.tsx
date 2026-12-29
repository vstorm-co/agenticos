"use client";

import { UndoButton, UndoRow } from "@/components/ui/undo-row";
import { useRemovalStore } from "@/stores/removal-store";
import { Search } from "lucide-react";
import { EmptyIllustration } from "@/components/illustrations/empty-illustration";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { PAGE_SIZE } from "@/components/ui/list-controls";
import { PaginationBar } from "@/components/ui/pagination-bar";
import { SortButton } from "@/components/ui/sort-button";
import { StickyScrollbar } from "@/components/ui/sticky-scrollbar";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";

/** Cell widths for the loading rows, cycled so a column does not read as one bar. */
const SKELETON_WIDTHS = ["w-20", "w-14", "w-24", "w-16"] as const;

export interface Column<T> {
  /** Stable key for the column. Server-side sorting and filtering send it as-is. */
  key: string;
  header: ReactNode;
  /** Plain label for stacked cells when the header contains interactive controls. */
  stackedLabel?: string;
  cell: (row: T) => ReactNode;
  align?: "left" | "right" | "center";
  /** Extra classes for the <td>/<th> (e.g. width, hidden on mobile). */
  className?: string;
  /**
   * Hide this column below the given breakpoint so low-priority columns
   * collapse on small screens instead of forcing horizontal scroll.
   * Omit to keep the column always visible.
   */
  hideBelow?: "sm" | "md" | "lg";
  /**
   * Renders the header as a sort control. With `onSort` on the table the click
   * is the caller's (server-side sorting); without it the table sorts the rows
   * it holds, which needs `sortValue` — a client-mode column without one renders
   * a plain header rather than a control that flips its arrow over rows that
   * never move.
   */
  sortable?: boolean;
  /**
   * What this column sorts rows by when the table sorts client-side. A null
   * sorts last in both directions: a run with no duration yet has no place on
   * a fast-to-slow scale, which is a different fact from having been fast.
   */
  sortValue?: (row: T) => string | number | null;
  /**
   * This column's cell in a footer row under the records - a sum, a count.
   * The row is drawn when any column has one, pinned to the bottom of a
   * `fillHeight` table so it stays in view while the rows scroll, and scrolled
   * sideways with them so each figure stays under its column.
   */
  footer?: ReactNode;
}

export interface TableSort {
  by: string;
  dir: "asc" | "desc";
}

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
   * Asked to sort — the table computes the next state (same column flips, a new
   * column starts descending) and hands it over whole, so no caller writes its
   * own toggle reducer again. Omit to sort client-side via `sortValue`.
   */
  onSort?: (sort: TableSort) => void;
  /** Where client-side sorting starts. Ignored when `onSort` is given. */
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

function compare(a: string | number | null, b: string | number | null, dir: "asc" | "desc") {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
  const order =
    typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b));
  return dir === "asc" ? order : -order;
}

/**
 * Flat, theme-aware table with built-in loading, empty and error states and
 * sortable headers — the one table primitive (#139).
 *
 * Two modes for sorting, because the two kinds of list in this product are
 * genuinely different: a list the client holds whole is this component's
 * problem (`sortValue`), and a list the server pages is a request
 * (`sort`/`onSort`) — a client-side sort of page one, on a list with three
 * pages, is worse than no header. Filtering deliberately lives outside: the
 * standard is a control strip inside the list card (`ListCardControlsRow`),
 * never a second header row under the columns.
 */
export function DataTable<T>({
  columns,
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
  const [clientSort, setClientSort] = useState<TableSort | null>(defaultSort ?? null);

  const serverSorted = onSort !== undefined;
  const activeSort = serverSorted ? (sort ?? null) : clientSort;

  const requestSort = (key: string) => {
    const next: TableSort =
      activeSort?.by === key
        ? { by: key, dir: activeSort.dir === "asc" ? "desc" : "asc" }
        : { by: key, dir: "desc" };
    setPage(0);
    if (onSort) onSort(next);
    else setClientSort(next);
  };

  const visible = useMemo(() => {
    if (!rows) return rows;
    let result = rows;
    if (!serverSorted && clientSort) {
      const col = columns.find((entry) => entry.key === clientSort.by);
      const read = col?.sortValue;
      if (read) result = [...result].sort((a, b) => compare(read(a), read(b), clientSort.dir));
    }
    return result;
  }, [rows, columns, serverSorted, clientSort]);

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
  }, [clientPagination, currentPage, clientSort]);

  const total = pageRows?.length ?? 0;
  const first = rowHeight ? Math.max(0, Math.floor(scrollTop / rowHeight) - OVERSCAN) : 0;
  const last = rowHeight
    ? Math.min(total, Math.ceil((scrollTop + viewport) / rowHeight) + OVERSCAN)
    : total;
  const drawn = rowHeight ? pageRows?.slice(first, last) : pageRows;

  const onScroll = (element: HTMLDivElement) => {
    if (rowHeight) setScrollTop(element.scrollTop);
    const remaining = element.scrollHeight - element.scrollTop - element.clientHeight;
    if (onEndReached && remaining < (rowHeight ?? 48) * OVERSCAN) onEndReached();
  };

  // A failure wins over emptiness, because a failed request has no rows either
  // and would otherwise be drawn as a collection with nothing in it.
  const showError = !loading && error != null;
  const showEmpty = !loading && !showError && visible && visible.length === 0;
  const showRows = !loading && !showError && !showEmpty;
  const showFooter = showRows && columns.some((col) => col.footer !== undefined);
  // A sheet keeps its add row and its figures at the bottom of the view, as a
  // spreadsheet does: under three rows they hung in the middle of the page.
  const pinBottom = fillHeight && showRows && (showFooter || afterRows !== undefined);
  // On a phone a list is as tall as its rows and the page scrolls. A window of
  // rows or a load-more needs its own scroll container, so it keeps one there too.
  const ownsScroll = rowHeight !== undefined || onEndReached !== undefined;

  const pager = clientPagination && !showError && recordCount > pageSize && (
    <div className="border-border shrink-0 border-t px-(--card-pad) py-3">
      <PaginationBar
        page={currentPage}
        pageSize={pageSize}
        total={recordCount}
        isLoading={loading || showError}
        onPage={setPage}
      />
    </div>
  );

  if (phone && phoneRow && showRows && !ownsScroll && !afterRows && !showFooter) {
    const sortable = columns.filter(
      (col) => col.sortable && (serverSorted || col.sortValue !== undefined),
    );
    return (
      <div className="phone-catalog flex min-w-0 flex-col">
        {sortable.length > 0 && (
          <div className="text-muted-foreground flex min-w-0 scrollbar-none gap-4 overflow-x-auto px-2 text-xs whitespace-nowrap [&>button]:min-h-11 [&>button]:shrink-0">
            {sortable.map((col) => (
              <SortButton
                key={col.key}
                active={activeSort?.by === col.key}
                direction={activeSort?.dir ?? "desc"}
                onClick={() => requestSort(col.key)}
              >
                {col.header}
              </SortButton>
            ))}
          </div>
        )}
        {pageRows?.map((row, i) => (
          <Fragment key={getRowKey(row, i)}>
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
            className={cn("bg-card", fillHeight && "sticky top-0 z-10", showEmpty && "hidden")}
          >
            <tr role={stackOnNarrow ? "row" : undefined} className="border-border border-b">
              {columns.map((col) => {
                const sortsHere = col.sortable && (serverSorted || col.sortValue !== undefined);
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
                      "text-muted-foreground h-9 px-3 py-1.5 text-xs leading-5 font-medium whitespace-nowrap",
                      alignClass[col.align ?? "left"],
                      col.hideBelow && hideBelowClass[col.hideBelow],
                      col.className,
                    )}
                  >
                    {sortsHere ? (
                      <SortButton
                        active={sorted !== null}
                        direction={sorted?.dir ?? "desc"}
                        onClick={() => requestSort(col.key)}
                      >
                        {col.header}
                      </SortButton>
                    ) : (
                      col.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody role={stackOnNarrow ? "rowgroup" : undefined}>
            {loading &&
              Array.from({ length: skeletonRows }).map((_, i) => (
                <tr
                  role={stackOnNarrow ? "row" : undefined}
                  key={`sk-${i}`}
                  style={rowHeight ? { height: rowHeight } : undefined}
                  // As tall as a row with a face and two lines, so the list does
                  // not grow under the reader when its rows arrive.
                  className="border-border/60 h-14 border-b last:border-0"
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
                          <div className="bg-foreground/10 size-8 shrink-0 animate-pulse rounded-full" />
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
                  <tr
                    role={stackOnNarrow ? "row" : undefined}
                    key={getRowKey(row, pageOffset + first + offset)}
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
                  </tr>
                );
              })}
            {!loading && last < total && (
              <tr aria-hidden="true" style={{ height: (total - last) * (rowHeight as number) }} />
            )}
            {!loading && !showError && afterRows && !pinBottom && (
              <tr>
                <td colSpan={columns.length} className="p-0">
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
                  <td colSpan={columns.length} className="p-0">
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
                </tr>
              )}
            </tfoot>
          )}
        </table>

        {showError && (
          <div className="text-destructive px-4 py-6 text-center text-sm" role="alert">
            {error}
          </div>
        )}

        {showEmpty && (
          // The table is the frame: an empty state that brings its own border and
          // fill is drawn without them here.
          <div
            className={cn(
              "text-muted-foreground text-center text-sm [&>*]:border-0 [&>*]:bg-transparent",
              !empty && "px-4 py-6",
              fillHeight && "flex flex-1 flex-col justify-center",
            )}
          >
            {typeof empty === "string" || empty == null ? (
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
