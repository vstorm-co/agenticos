import type { ColumnDef, TableViewConfig } from "@/types/tables";

/**
 * A board's settings carried over to another Group by column.
 *
 * WIP limits and a sprint's done lanes are keyed by the old column's options, so
 * saved as they were the change is refused (#3959 review). Each one moves to the
 * new column's option of the same label, ignoring case; one with no such option
 * is dropped. A sprint left with no done lane stops running in sprints, since it
 * cannot say what is finished, and a row split by the new grouping is dropped.
 */
export function regroupConfig(
  config: TableViewConfig,
  from: ColumnDef | null,
  to: ColumnDef,
): TableViewConfig {
  const target = new Map(
    to.options.filter((option) => !option.archived).map((o) => [o.label.toLowerCase(), o.id]),
  );
  const moved = (lane: string): string | undefined => {
    const label = from?.options.find((option) => option.id === lane)?.label.toLowerCase();
    return label === undefined ? undefined : target.get(label);
  };
  const kanban = config.kanban;
  if (!kanban) return { ...config, group_by: to.id };
  const limits = Object.fromEntries(
    Object.entries(kanban.column_limits ?? {}).flatMap(([lane, limit]) => {
      const next = moved(lane);
      return next === undefined ? [] : [[next, limit]];
    }),
  );
  const done = (kanban.sprint?.done_lanes ?? [])
    .map(moved)
    .filter((lane): lane is string => lane !== undefined);
  return {
    ...config,
    group_by: to.id,
    kanban: {
      ...kanban,
      column_limits: limits,
      swimlane_by: kanban.swimlane_by === to.id ? null : kanban.swimlane_by,
      sprint: kanban.sprint && done.length > 0 ? { ...kanban.sprint, done_lanes: done } : null,
    },
  };
}
