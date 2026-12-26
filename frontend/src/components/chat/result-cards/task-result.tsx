"use client";

import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { ListTodo } from "lucide-react";

import { PrincipalBadges } from "@/components/tables/principal-cell";
import { Badge, Button, Checkbox } from "@/components/ui";
import { useDurableTasks, useLiveTasks } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { DurableTask, TaskStatus } from "@/lib/tasks-api";
import { cn } from "@/lib/utils";
import { ResultCard, ResultHeader, ResultMark, ResultRow, ResultRows } from "./result-card";

const TONE = {
  planned: "secondary",
  in_progress: "default",
  waiting_for_user: "warning",
  blocked: "destructive",
  done: "success",
  cancelled: "outline",
} as const satisfies Record<TaskStatus, string>;

/** The tasks one turn wrote on a board, ticked off here or opened on the board. */
export function TaskResult({ tableId, tasks }: { tableId: string; tasks: DurableTask[] }) {
  const t = useTranslations("chat.resultCards");
  const { boards, update } = useDurableTasks();
  const live = useLiveTasks(
    tableId,
    tasks.map((task) => task.id),
  );
  const board = boards.data?.find((candidate) => candidate.table_id === tableId);

  return (
    <ResultCard label={t("task.title")}>
      <ResultHeader
        mark={<ResultMark icon={ListTodo} />}
        title={t("task.title")}
        subtitle={
          board?.scope_name
            ? t("task.countOn", { count: tasks.length, board: board.scope_name })
            : t("task.count", { count: tasks.length })
        }
        action={
          <Button asChild size="sm" variant="secondary">
            <Link href={ROUTES.TABLE_DETAIL(tableId)}>{t("task.open")}</Link>
          </Button>
        }
      />
      <ResultRows>
        {tasks.map((written) => (
          <TaskRow
            key={written.id}
            task={live.get(written.id) ?? written}
            // Ticking needs the task as it is now: its revision guards the write.
            editable={board?.can_edit === true && live.has(written.id)}
            busy={update.isPending}
            onStatus={(task, status) => update.mutate({ task, status })}
          />
        ))}
      </ResultRows>
    </ResultCard>
  );
}

function TaskRow({
  task,
  editable,
  busy,
  onStatus,
}: {
  task: DurableTask;
  editable: boolean;
  busy: boolean;
  onStatus: (task: DurableTask, status: TaskStatus) => void;
}) {
  const t = useTranslations("chat.resultCards");
  const status = useTranslations("durableTasks");
  const format = useFormatter();
  const done = task.status === "done";
  const agent = task.assignee_agent_id;
  const person = task.assignee_user_id;
  return (
    <ResultRow className="max-sm:flex-wrap">
      <Checkbox
        checked={done}
        disabled={!editable || busy}
        aria-label={t("task.markDone", { title: task.title })}
        onCheckedChange={(checked) => onStatus(task, checked === true ? "done" : "planned")}
        className="rounded-full"
      />
      <span
        className={cn("min-w-0 flex-1 sm:truncate", done && "text-muted-foreground line-through")}
        title={task.title}
      >
        {task.title}
      </span>
      <span className="flex min-w-0 items-center gap-3 max-sm:w-full max-sm:pl-7">
        {(agent ?? person) && (
          <span className="text-muted-foreground max-w-36 min-w-0 truncate text-[13px]">
            <PrincipalBadges value={agent ?? person} kind={agent ? "agent" : "user"} />
          </span>
        )}
        {task.due_at && (
          <time
            dateTime={task.due_at}
            className="text-muted-foreground text-[13px] whitespace-nowrap"
          >
            {format.dateTime(new Date(task.due_at), { day: "numeric", month: "short" })}
          </time>
        )}
        <Badge variant={TONE[task.status]} className="max-sm:ml-auto">
          {status(`status.${task.status}`)}
        </Badge>
      </span>
    </ResultRow>
  );
}
