"use client";

import { useTranslations } from "next-intl";
import { Bot, MoreHorizontal, UserRound } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PersonFace } from "@/components/chat/person-face";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { useRoomActivity, useRoomActivityActions } from "@/hooks/use-room-activity";
import type { TaskStatus } from "@/lib/tasks-api";
import { cn } from "@/lib/utils";
import type { RoomTask } from "@/types/room-activity";

const STATUSES: TaskStatus[] = [
  "planned",
  "in_progress",
  "waiting_for_user",
  "blocked",
  "done",
  "cancelled",
];

export const taskOver = (task: RoomTask) => task.status === "done" || task.status === "cancelled";

/** The agent or the person who has a task; an agent the reader cannot see has no name. */
export function useTaskHolder(task: RoomTask) {
  const { agents } = useAgents({ includeArchived: true });
  const agent = agents.find((candidate) => candidate.id === task.agent_id);
  return { agent, name: agent?.name ?? task.assignee?.name };
}

/** Who has a task made from a message and where it stands, which its reader can change here. */
export function RoomTaskRow({
  roomId,
  task,
  readOnly = false,
}: {
  roomId: string;
  task: RoomTask;
  readOnly?: boolean;
}) {
  return (
    <div className="flex min-h-9 items-center gap-2">
      <TaskHolder task={task} />
      <span
        className={cn(
          "min-w-0 truncate text-sm",
          taskOver(task) && "text-muted-foreground line-through",
        )}
      >
        {task.title}
      </span>
      <TaskStatusMenu roomId={roomId} task={task} readOnly={readOnly} />
    </div>
  );
}

export function TaskHolder({ task }: { task: RoomTask }) {
  const t = useTranslations("rooms.task");
  const { agent, name } = useTaskHolder(task);
  return (
    <span className="grid size-5 shrink-0 place-items-center" title={name}>
      {name && <span className="sr-only">{t("has", { name })}</span>}
      {agent ? (
        <AgentAvatar
          agentId={agent.id}
          slug={agent.slug}
          hasAvatar={agent.has_avatar}
          colorSlot={agent.avatar_color}
          size="sm"
          className="size-5 border-0"
        />
      ) : task.agent_id ? (
        <Bot className="text-muted-foreground size-4" aria-hidden />
      ) : task.assignee ? (
        <PersonFace person={task.assignee} className="size-5 text-[8px]" />
      ) : (
        <UserRound className="text-muted-foreground size-4" aria-hidden />
      )}
    </span>
  );
}

/** Moves a task to another status; in a card, whose column names the status, only a ⋯. */
export function TaskStatusMenu({
  roomId,
  task,
  readOnly = false,
  inCard = false,
}: {
  roomId: string;
  task: RoomTask;
  readOnly?: boolean;
  inCard?: boolean;
}) {
  const t = useTranslations("rooms.task");
  const { setTaskStatus } = useRoomActivityActions(roomId);
  const fixed = !useRoomActivity(roomId).can_edit_tasks || readOnly;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          disabled={fixed || setTaskStatus.isPending}
          aria-label={t("change", { title: task.title, status: t(`status.${task.status}`) })}
          className={cn(
            "focus-visible:ring-ring touch:min-h-11 shrink-0 text-xs focus-visible:ring-2 focus-visible:outline-none",
            inCard
              ? "text-muted-foreground hover:bg-accent hover:text-foreground touch:min-w-11 -me-1 -mt-1 grid size-7 place-items-center rounded-md"
              : "bg-control hover:bg-control-hover min-h-7 rounded-full px-2.5",
            inCard && fixed && "invisible",
          )}
        >
          {inCard ? <MoreHorizontal className="size-4" aria-hidden /> : t(`status.${task.status}`)}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align={inCard ? "end" : "start"} data-phone-actions>
        {STATUSES.map((status) => (
          <DropdownMenuItem
            key={status}
            disabled={status === task.status}
            onSelect={() => setTaskStatus.mutate({ id: task.task_id, status })}
          >
            {t(`status.${status}`)}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
