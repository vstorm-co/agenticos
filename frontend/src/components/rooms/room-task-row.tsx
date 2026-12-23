"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Bot, UserRound } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PersonFace } from "@/components/chat/person-face";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { roomHref } from "@/lib/room-links";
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

/** Who has a task made from a message and where it stands, which its reader can change here. */
export function RoomTaskRow({
  roomId,
  task,
  readOnly = false,
  onOpenMessage,
}: {
  roomId: string;
  task: RoomTask;
  readOnly?: boolean;
  /** Set in a list, where the title leads back to the message; absent under the message. */
  onOpenMessage?: () => void;
}) {
  const t = useTranslations("rooms.task");
  const { agents } = useAgents({ includeArchived: true });
  const { setTaskStatus } = useRoomActivityActions(roomId);
  const agent = agents.find((candidate) => candidate.id === task.agent_id);
  const over = task.status === "done" || task.status === "cancelled";
  const who = agent?.name ?? task.assignee?.name;
  const title = cn("min-w-0 truncate text-sm", over && "text-muted-foreground line-through");
  return (
    <div className="flex min-h-9 items-center gap-2">
      <span className="grid size-5 shrink-0 place-items-center" title={who}>
        {who && <span className="sr-only">{t("has", { name: who })}</span>}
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
      {onOpenMessage ? (
        <Link
          href={roomHref(roomId, task.message_id)}
          onClick={onOpenMessage}
          className={cn(title, "flex-1 hover:underline")}
        >
          {task.title}
        </Link>
      ) : (
        <span className={title}>{task.title}</span>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            disabled={readOnly || setTaskStatus.isPending}
            aria-label={t("change", { title: task.title, status: t(`status.${task.status}`) })}
            className="bg-control hover:bg-control-hover focus-visible:ring-ring touch:min-h-11 min-h-7 shrink-0 rounded-full px-2.5 text-xs focus-visible:ring-2 focus-visible:outline-none"
          >
            {t(`status.${task.status}`)}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align={onOpenMessage ? "end" : "start"} data-phone-actions>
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
    </div>
  );
}
