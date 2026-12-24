"use client";

import Link from "next/link";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { roomHref } from "@/lib/room-links";
import type { TaskStatus } from "@/lib/tasks-api";
import { cn } from "@/lib/utils";
import type { RoomTask } from "@/types/room-activity";

import { TaskHolder, TaskStatusMenu, taskOver, useTaskHolder } from "./room-task-row";

const STATUSES: { status: TaskStatus; dot: string; always?: boolean }[] = [
  { status: "planned", dot: "bg-muted-foreground/60", always: true },
  { status: "in_progress", dot: "bg-chart", always: true },
  { status: "waiting_for_user", dot: "bg-warning" },
  { status: "blocked", dot: "bg-destructive" },
  { status: "done", dot: "bg-success", always: true },
  { status: "cancelled", dot: "bg-muted-foreground/30" },
];

/**
 * The room's tasks under where they stand, one status below another. A task is
 * dragged to another status, or moved from its menu.
 */
export function RoomTaskBoard({
  roomId,
  tasks,
  readOnly,
  onOpenMessage,
}: {
  roomId: string;
  tasks: RoomTask[];
  readOnly: boolean;
  onOpenMessage: () => void;
}) {
  const t = useTranslations("rooms.task");
  const { setTaskStatus } = useRoomActivityActions(roomId);
  const [over, setOver] = useState<TaskStatus | null>(null);
  const [dragged, setDragged] = useState<RoomTask | null>(null);
  const groups = STATUSES.map((group) => ({
    ...group,
    tasks: tasks.filter((task) => task.status === group.status),
  })).filter(({ always, tasks }) => always || tasks.length > 0);
  return (
    <div className="space-y-4">
      {groups.map(({ status, dot, tasks }) => (
        // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- pointer dragging; the ⋯ menu moves a task without it
        <section
          key={status}
          aria-label={t(`status.${status}`)}
          onDragOver={(event) => {
            if (!dragged) return;
            event.preventDefault();
            setOver(status);
          }}
          onDragLeave={() => setOver(null)}
          onDrop={() => {
            setOver(null);
            if (dragged && dragged.status !== status)
              setTaskStatus.mutate({ id: dragged.task_id, status });
          }}
          className={cn(
            "-mx-2 rounded-xl p-2 transition-colors",
            over === status && dragged?.status !== status && "bg-foreground/[0.06]",
          )}
        >
          <h4 className="flex items-center gap-2 text-xs font-medium">
            <span className={cn("size-2 shrink-0 rounded-full", dot)} aria-hidden />
            <span className="truncate">{t(`status.${status}`)}</span>
            <span className="text-muted-foreground tabular-nums">{tasks.length}</span>
          </h4>
          <ul className="mt-2 space-y-1.5 empty:hidden">
            {tasks.map((task) => (
              <TaskCard
                key={task.task_id}
                roomId={roomId}
                task={task}
                readOnly={readOnly}
                onOpenMessage={onOpenMessage}
                onDrag={setDragged}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function TaskCard({
  roomId,
  task,
  readOnly,
  onOpenMessage,
  onDrag,
}: {
  roomId: string;
  task: RoomTask;
  readOnly: boolean;
  onOpenMessage: () => void;
  onDrag: (task: RoomTask | null) => void;
}) {
  const locale = useLocale();
  const { name } = useTaskHolder(task);
  const over = taskOver(task);
  const [now] = useState(() => Date.now());
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- pointer dragging; the ⋯ menu moves a task without it
    <li
      draggable={!readOnly}
      onDragStart={() => onDrag(task)}
      onDragEnd={() => onDrag(null)}
      className={cn(
        "bg-background border-border/70 rounded-xl border px-3 py-2.5",
        !readOnly && "cursor-grab active:cursor-grabbing",
      )}
    >
      <div className="flex items-start gap-1">
        <Link
          href={roomHref(roomId, task.message_id)}
          onClick={onOpenMessage}
          // The card is what is dragged, not the address of its message.
          draggable={false}
          className={cn(
            "focus-visible:ring-ring line-clamp-3 min-w-0 flex-1 rounded-sm text-sm leading-snug wrap-anywhere hover:underline focus-visible:ring-2 focus-visible:outline-none",
            over && "text-muted-foreground line-through",
          )}
        >
          {task.title}
        </Link>
        <TaskStatusMenu roomId={roomId} task={task} readOnly={readOnly} inCard />
      </div>
      <div className="text-muted-foreground mt-2 flex items-center gap-1.5 text-xs">
        <TaskHolder task={task} />
        <span className="min-w-0 flex-1 truncate" aria-hidden>
          {name}
        </span>
        {task.due_at && (
          <time
            dateTime={task.due_at}
            className={cn(
              "shrink-0 tabular-nums",
              !over && Date.parse(task.due_at) < now && "text-destructive-ink",
            )}
          >
            {new Date(task.due_at).toLocaleDateString(locale, { day: "numeric", month: "short" })}
          </time>
        )}
      </div>
    </li>
  );
}
