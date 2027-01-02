"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";
import { ListTodo } from "lucide-react";
import { TableDetail } from "@/components/tables/table-detail";
import { ListCard, ListCardEmpty } from "@/components/ui";
import { LoadingState } from "@/components/states";
import { useDurableTasks } from "@/hooks/use-durable-tasks";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import type { Project } from "@/types/projects";

/**
 * The project's task board, shown in place: the same table `/tables/<id>`
 * opens, without its own header. The first person who may start one opens the
 * tab on its empty lanes: the request returns the board a project already has,
 * so two people arriving together share it.
 */
export function ProjectTasks({
  project,
  actionsSlot = null,
}: {
  project: Project;
  /** The page header's place for the board's New task. */
  actionsSlot?: HTMLElement | null;
}) {
  const t = useTranslations("durableTasks");
  const { can } = usePermissions();
  const { boards, ensure } = useDurableTasks();
  const board = boards.data?.find(
    (entry) => entry.scope_kind === "project" && entry.scope_id === project.id,
  );
  const starts =
    boards.data !== undefined &&
    !board &&
    project.can_use &&
    can(Perm.tablesCreate) &&
    can(Perm.tablesEdit);
  const { mutate: start, isIdle } = ensure;
  useEffect(() => {
    if (starts && isIdle) start({ kind: "project", id: project.id });
  }, [starts, isIdle, start, project.id]);

  if (board) return <TableDetail id={board.table_id} embedded actionsSlot={actionsSlot} />;
  const error = boards.error ?? ensure.error;
  // A project's board is a Kanban one: lanes stand in for it while it is read or made.
  if (!error && (boards.isLoading || starts)) return <LoadingState variant="skeleton-board" />;
  return (
    <ListCard namedByPage fill title={t("tasks")} empty={!error}>
      {error ? (
        <ListCardEmpty
          error={error}
          onRetry={() =>
            boards.error ? void boards.refetch() : start({ kind: "project", id: project.id })
          }
        />
      ) : (
        <ListCardEmpty icon={ListTodo} title={t("empty")} />
      )}
    </ListCard>
  );
}
