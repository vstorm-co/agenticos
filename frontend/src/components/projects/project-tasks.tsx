"use client";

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
 * opens, without its own header. A project with no board yet offers to start
 * one to project users who may create tables and edit tasks.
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

  if (board)
    return (
      <TableDetail
        id={board.table_id}
        embedded
        actionsSlot={actionsSlot}
        loadingAs="skeleton-board"
      />
    );
  // A project's board is a Kanban one: lanes stand in for it while boards load.
  if (boards.isLoading) return <LoadingState variant="skeleton-board" />;
  const canStart = project.can_use && can(Perm.tablesCreate) && can(Perm.tablesEdit);
  return (
    <ListCard namedByPage fill title={t("tasks")} empty={!boards.error}>
      {boards.error ? (
        <ListCardEmpty error={boards.error} onRetry={() => void boards.refetch()} />
      ) : (
        <ListCardEmpty
          icon={ListTodo}
          title={t("empty")}
          cta={
            canStart && !ensure.isPending
              ? {
                  label: t("startBoard"),
                  onClick: () => ensure.mutate({ kind: "project", id: project.id }),
                }
              : undefined
          }
        />
      )}
    </ListCard>
  );
}
