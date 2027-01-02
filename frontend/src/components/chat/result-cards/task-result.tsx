"use client";

import { useState, type DragEvent } from "react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";

import { ScoreRing } from "@/components/evals/score-ring";
import { PrincipalBadges } from "@/components/tables/principal-cell";
import { Badge, Button, Checkbox } from "@/components/ui";
import { useDurableTasks, useLiveTasks } from "@/hooks";
import { useNarrowScreen } from "@/hooks/use-narrow-screen";
import { ROUTES } from "@/lib/constants";
import type { DurableTask, TaskStatus } from "@/lib/tasks-api";
import { cn } from "@/lib/utils";
import { ResultCard, ResultHeader, ResultRow, ResultRows } from "./result-card";

const TONE = {
  planned: "secondary",
  in_progress: "default",
  waiting_for_user: "warning",
  blocked: "destructive",
  done: "success",
  cancelled: "outline",
} as const satisfies Record<TaskStatus, string>;

/** The board's statuses as three columns; a card dropped on one takes its first status. */
const COLUMNS = [
  { key: "planned", holds: ["planned"] },
  { key: "in_progress", holds: ["in_progress", "waiting_for_user", "blocked"] },
  { key: "done", holds: ["done", "cancelled"] },
] as const satisfies { key: TaskStatus; holds: TaskStatus[] }[];

interface TaskProps {
  task: DurableTask;
  editable: boolean;
  busy: boolean;
  onStatus: (task: DurableTask, status: TaskStatus) => void;
}

/** The tasks one turn wrote on a board, ticked off here or opened on the board. */
export function TaskResult({ tableId, tasks }: { tableId: string; tasks: DurableTask[] }) {
  const t = useTranslations("chat.resultCards");
  const { boards, update } = useDurableTasks();
  const phone = useNarrowScreen();
  const live = useLiveTasks(
    tableId,
    tasks.map((task) => task.id),
  );
  const board = boards.data?.find((candidate) => candidate.table_id === tableId);
  const now = tasks.map((written): TaskProps => ({
    task: live.get(written.id) ?? written,
    // Moving a task needs it as it is now: its revision guards the write.
    editable: board?.can_edit === true && live.has(written.id),
    busy: update.isPending,
    onStatus: (task, status) => update.mutate({ task, status }),
  }));
  const done = now.filter(({ task }) => task.status === "done").length;
  // Decided by what the turn wrote, so ticking one never turns the list into a board.
  const columns = tasks.length > 2 && new Set(tasks.map(({ status }) => status)).size > 1 && !phone;

  return (
    <ResultCard label={t("task.title")}>
      <ResultHeader
        mark={<ScoreRing share={done / tasks.length} label={`${done}/${tasks.length}`} />}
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
      {columns ? (
        <TaskColumns tasks={now} />
      ) : (
        <ResultRows>
          {now.map((props) => (
            <TaskRow key={props.task.id} {...props} />
          ))}
        </ResultRows>
      )}
    </ResultCard>
  );
}

function TaskTick({ task, editable, busy, onStatus }: TaskProps) {
  const t = useTranslations("chat.resultCards");
  return (
    <Checkbox
      checked={task.status === "done"}
      disabled={!editable || busy}
      aria-label={t("task.markDone", { title: task.title })}
      onCheckedChange={(checked) => onStatus(task, checked === true ? "done" : "planned")}
      className="shrink-0 rounded-full"
    />
  );
}

/** Whoever has the task, pinned to it as it is handed out. */
function Assignee({ task }: { task: DurableTask }) {
  const agent = task.assignee_agent_id;
  const who = agent ?? task.assignee_user_id;
  if (!who) return null;
  return (
    <span
      data-task-pin
      className="text-muted-foreground max-w-36 min-w-0 origin-left truncate text-sm"
    >
      <PrincipalBadges value={who} kind={agent ? "agent" : "user"} />
    </span>
  );
}

function TaskColumns({ tasks }: { tasks: TaskProps[] }) {
  const status = useTranslations("durableTasks.status");
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<TaskStatus | null>(null);

  function drop(event: DragEvent, column: TaskStatus) {
    event.preventDefault();
    const moved = tasks.find(({ task }) => task.id === dragged);
    setDragged(null);
    setOver(null);
    if (moved && moved.task.status !== column) moved.onStatus(moved.task, column);
  }

  return (
    <div className="grid grid-cols-3 gap-2 border-t p-3">
      {COLUMNS.map(({ key, holds }) => (
        <div
          key={key}
          role="group"
          aria-label={status(key)}
          data-over={over === key || undefined}
          onDragOver={(event) => {
            event.preventDefault();
            setOver(key);
          }}
          onDragLeave={() => setOver(null)}
          onDrop={(event) => drop(event, key)}
          className="data-over:bg-muted/60 min-w-0 rounded-xl p-1 transition-colors"
        >
          <p className="text-muted-foreground px-1 pb-2 text-xs">{status(key)}</p>
          <ul className="min-h-10 space-y-2">
            {tasks
              .filter(({ task }) => (holds as TaskStatus[]).includes(task.status))
              .map((props) => (
                <li
                  key={props.task.id}
                  draggable={props.editable && !props.busy}
                  onDragStart={(event) => {
                    event.dataTransfer.effectAllowed = "move";
                    setDragged(props.task.id);
                  }}
                  onDragEnd={() => setDragged(null)}
                  className={cn(
                    "bg-background space-y-2 rounded-xl border p-3 text-sm",
                    props.editable && "cursor-grab active:cursor-grabbing",
                    dragged === props.task.id && "opacity-50",
                  )}
                >
                  <span className="flex min-w-0 items-start gap-2">
                    <TaskTick {...props} />
                    <TaskTitle task={props.task} className="wrap-anywhere" />
                  </span>
                  <Assignee task={props.task} />
                </li>
              ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function TaskTitle({ task, className }: { task: DurableTask; className?: string }) {
  const done = task.status === "done";
  return (
    <span title={task.title} className={cn("min-w-0", done && "text-muted-foreground", className)}>
      {/* The line is drawn through the words, not switched on under them. */}
      <span data-done={done || undefined} className="task-strike">
        {task.title}
      </span>
    </span>
  );
}

function TaskRow(props: TaskProps) {
  const { task } = props;
  const status = useTranslations("durableTasks");
  const format = useFormatter();
  return (
    <ResultRow className="max-sm:flex-wrap">
      <TaskTick {...props} />
      <TaskTitle task={task} className="flex-1 sm:truncate" />
      <span className="flex min-w-0 items-center gap-3 max-sm:w-full max-sm:pl-7">
        <Assignee task={task} />
        {task.due_at && (
          <time dateTime={task.due_at} className="text-muted-foreground text-sm whitespace-nowrap">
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
