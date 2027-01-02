// Keep the project loading state aligned with the workspace as each query resolves.
export const TABLE_WORKSPACE =
  "bg-card border-border flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border";
export const TABLE_TOOLBAR =
  "bg-background/40 flex shrink-0 flex-wrap items-center gap-2 border-b px-3 py-2.5 sm:px-4";
export const TABLE_SEARCH = "min-w-0 max-sm:basis-full sm:w-40 sm:flex-none";
export const KANBAN_GRID =
  "grid min-h-0 flex-1 auto-cols-max grid-flow-col items-stretch gap-4 overflow-auto p-4";
export const KANBAN_LANE = "bg-foreground/[0.025] flex w-80 flex-col gap-3 rounded-2xl p-3";
/** A lane while a card held over it can be dropped there. */
export const KANBAN_LANE_OVER =
  "data-[drag-over=true]:bg-accent/70 data-[drag-over=true]:ring-ring/40 transition-colors data-[drag-over=true]:ring-2 data-[drag-over=true]:ring-inset";
export const KANBAN_HEADER = "flex items-center justify-between gap-3 px-1 py-1.5";
