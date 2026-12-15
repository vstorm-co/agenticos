import type { ReactNode } from "react";

import {
  KANBAN_GRID,
  KANBAN_HEADER,
  KANBAN_LANE,
  TABLE_WORKSPACE,
  TABLE_TOOLBAR,
  TABLE_SEARCH,
} from "@/components/tables/table-layout";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";

/** Use a skeleton only for a known layout; pending reserves space without inventing fields. */
type Variant =
  | "skeleton-list"
  | "skeleton-cards"
  | "skeleton-tiles"
  | "skeleton-table"
  | "skeleton-board"
  | "pending"
  | "stats";

/**
 * How many placeholders a variant shows when the caller does not say.
 *
 * A count cannot be read from the data: React Query only reports `isLoading`
 * while the cache is empty, so the `total` these hooks return arrives with the
 * rows themselves and is zero here. Failing that, these are chosen to fill
 * roughly one screen without over-promising - six cards is two rows of three at
 * 1440px, which is what the grids show first - rather than the largest number
 * that would still fit.
 */
const DEFAULT_ROWS: Record<Variant, number> = {
  "skeleton-list": 4,
  "skeleton-cards": 6,
  "skeleton-tiles": 6,
  "skeleton-table": 8,
  "skeleton-board": 6,
  pending: 1,
  stats: 4,
};

/** Cell widths cycled across a table's columns so a row does not read as a bar. */
const CELL_WIDTHS = ["w-24", "w-16", "w-28", "w-14", "w-20", "w-12"] as const;

interface LoadingStateProps {
  /** Which shape to stand in for. Defaults to a row list. */
  variant?: Variant;
  /** Rows for a list, table or panel; cards for a grid. Defaults per variant. */
  rows?: number;
  /** Columns for `skeleton-table`. Ignored by every other variant. */
  columns?: number;
  className?: string;
}

/**
 * A placeholder shaped like the content that is about to replace it.
 *
 * Pick the variant that matches what the page renders, and pass `className` to
 * reconcile the last difference - the grid variants' column counts are merged
 * by `cn`, so a two-up page passes `lg:grid-cols-2` instead of getting a
 * variant of its own.
 *
 * Motion is a plain `animate-pulse`. `globals.css` already flattens every
 * animation under `prefers-reduced-motion: reduce`, so these settle to a static
 * grey at full opacity there and nothing extra is needed per element.
 */
export function LoadingState({
  variant = "skeleton-list",
  rows,
  columns = 5,
  className,
}: LoadingStateProps) {
  const count = rows ?? DEFAULT_ROWS[variant];

  switch (variant) {
    case "skeleton-list":
      return <RowList count={count} className={className} />;
    case "skeleton-cards":
      return <CardGrid count={count} className={className} />;
    case "skeleton-tiles":
      return <TileGrid count={count} className={className} />;
    case "skeleton-table":
      return <Table rows={count} columns={columns} className={className} />;
    case "skeleton-board":
      return <Board lanes={count} className={className} />;
    case "pending":
      return (
        <Shell className={cn("flex min-h-48 items-center justify-center", className)}>
          <Spinner className="text-muted-foreground size-5" aria-hidden />
        </Shell>
      );
    case "stats":
      return <Stats count={count} className={className} />;
  }
}

/**
 * One placeholder bar. `bg-foreground/10` is the primary tone and
 * `bg-foreground/8` the secondary one; `cn` lets a caller swap either.
 */
function Bar({ className }: { className?: string }) {
  return <div className={cn("bg-foreground/10 animate-pulse rounded", className)} />;
}

/**
 * The announced wrapper. One `role="status"` per skeleton, so a screen reader
 * hears "Loading" once instead of narrating twenty decorative bars.
 */
function Shell({ className, children }: { className?: string; children: ReactNode }) {
  const t = useTranslations("states");
  return (
    <div role="status" aria-busy="true" aria-label={t("loading")} className={className}>
      {children}
    </div>
  );
}

/** Keys for a fixed-length placeholder run - index is the only identity there is. */
function keys(count: number): number[] {
  return Array.from({ length: count }, (_, i) => i);
}

/** Bordered rows with a leading icon square. Vault, integrations, activity lists. */
function RowList({ count, className }: { count: number; className?: string }) {
  return (
    <Shell className={cn("space-y-3", className)}>
      {keys(count).map((i) => (
        <div
          key={i}
          className="border-border bg-card flex items-center gap-3 rounded-xl border p-4"
        >
          <Bar className="h-9 w-9 shrink-0 rounded-lg" />
          <div className="flex-1 space-y-2">
            <Bar className="h-3 w-1/3" />
            <Bar className="bg-foreground/8 h-3 w-2/3" />
          </div>
        </div>
      ))}
    </Shell>
  );
}

/** Grid of text cards - name, slug, status badge, two lines. Agents, skills, MCP servers. */
function CardGrid({ count, className }: { count: number; className?: string }) {
  return (
    <Shell className={cn("grid gap-3 sm:grid-cols-2 xl:grid-cols-3", className)}>
      {keys(count).map((i) => (
        <div key={i} className="border-border bg-card space-y-3 rounded-xl border p-5">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-2">
              <Bar className="h-3.5 w-1/2" />
              <Bar className="bg-foreground/8 h-3 w-1/3" />
            </div>
            <Bar className="h-5 w-16 shrink-0 rounded-full" />
          </div>
          <Bar className="bg-foreground/8 h-3 w-full" />
          <Bar className="bg-foreground/8 h-3 w-4/5" />
        </div>
      ))}
    </Shell>
  );
}

/** Grid of taller cards led by an icon tile, closed by a footer row. Knowledge bases, organizations. */
function TileGrid({ count, className }: { count: number; className?: string }) {
  return (
    <Shell className={cn("grid auto-rows-fr gap-4 sm:grid-cols-2 lg:grid-cols-3", className)}>
      {keys(count).map((i) => (
        <div key={i} className="border-border bg-card flex flex-col rounded-xl border p-5">
          <div className="flex items-start justify-between gap-2">
            <Bar className="h-9 w-9 shrink-0 rounded-lg" />
            <Bar className="h-5 w-14 rounded-full" />
          </div>
          <div className="mt-4 flex-1 space-y-2">
            <Bar className="h-4 w-2/3" />
            <Bar className="bg-foreground/8 h-3 w-full" />
          </div>
          <div className="mt-5 flex items-center justify-between gap-2">
            <Bar className="bg-foreground/8 h-3 w-1/3" />
            <Bar className="bg-foreground/8 h-3.5 w-3.5" />
          </div>
        </div>
      ))}
    </Shell>
  );
}

/** Header row plus body rows at the caller's column count. Run history, the permission matrix. */
function Table({
  rows,
  columns,
  className,
}: {
  rows: number;
  columns: number;
  className?: string;
}) {
  const cols = keys(columns);

  return (
    <Shell className={cn("overflow-x-auto", className)}>
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b">
            {cols.map((col) => (
              <th key={col} className="h-9 px-3 py-2 first:pl-0">
                <Bar className="h-3 w-16" />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {keys(rows).map((row) => (
            // A real row's height, with a face and two lines first, so nothing
            // jumps when the rows arrive.
            <tr key={row} className="h-14 border-b last:border-0">
              {cols.map((col) => (
                <td key={col} className="px-3 py-2 first:pl-0">
                  {col === 0 ? (
                    <div className="flex items-center gap-3">
                      <Bar className="size-8 shrink-0 rounded-full" />
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <Bar className="h-3.5 w-40 max-w-full" />
                        <Bar className="bg-foreground/8 h-3 w-24 max-w-full" />
                      </div>
                    </div>
                  ) : (
                    <Bar className={cn("h-3.5", CELL_WIDTHS[(col + row) % CELL_WIDTHS.length])} />
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </Shell>
  );
}

/** Lanes of cards, as a Kanban board draws them. Task boards. */
function Board({ lanes, className }: { lanes: number; className?: string }) {
  return (
    <Shell className={cn(TABLE_WORKSPACE, className)}>
      <div className={TABLE_TOOLBAR}>
        <div className="order-last ml-auto max-sm:order-none max-sm:flex max-sm:basis-full max-sm:justify-end">
          <Bar className="h-9 w-28 rounded-lg" />
        </div>
        <Bar className={cn(TABLE_SEARCH, "h-9 rounded-lg max-sm:h-11")} />
        {keys(3).map((button) => (
          <Bar key={button} className="size-9 rounded-lg" />
        ))}
      </div>
      <div className={cn(KANBAN_GRID, "overflow-hidden")}>
        {keys(lanes).map((lane) => (
          <div key={lane} className={KANBAN_LANE}>
            <div className={KANBAN_HEADER}>
              <Bar className="h-5 w-20 rounded-full" />
              <Bar className="bg-foreground/8 h-4 w-6 rounded-full" />
            </div>
            <div className="min-h-24 grow">
              <Skeleton className="h-16 w-full" />
            </div>
          </div>
        ))}
      </div>
    </Shell>
  );
}

/** Stat tiles - label, figure, sparkline slot. Admin dashboards, activity totals. */
function Stats({ count, className }: { count: number; className?: string }) {
  return (
    <Shell className={cn("grid gap-4 sm:grid-cols-2 lg:grid-cols-4", className)}>
      {keys(count).map((i) => (
        <div key={i} className="border-border bg-card space-y-3 rounded-xl border p-5">
          <Bar className="h-3 w-2/5" />
          <Bar className="bg-foreground/15 h-8 w-1/2 rounded-md" />
          <Bar className="bg-foreground/8 h-10 w-full rounded-md" />
        </div>
      ))}
    </Shell>
  );
}
