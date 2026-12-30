"use client";

import { useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Clock3, Gavel, ListTodo, Pin, Plus, Table2, X } from "lucide-react";

import { ChatWorkspaceFrame } from "@/components/chat/chat-workspace-frame";
import { useRequiredChatWorkspace, type RoomPanel } from "@/components/chat/chat-workspace-context";
import { PanelEmpty } from "@/components/chat/panel-empty";
import { Button, IconButton, IconTooltip } from "@/components/ui";
import {
  useOpenRoomBoard,
  useRoomActivity,
  useRoomActivityActions,
} from "@/hooks/use-room-activity";
import { usePermissions } from "@/hooks/use-permissions";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import type { Room } from "@/types/room";
import type { RoomMark } from "@/types/room-activity";

import { DecisionDialog } from "./decision-dialog";
import { MakeTaskDialog } from "./make-task-dialog";
import { MessageRefRow } from "./message-ref-row";
import { RoomTaskBoard } from "./room-task-board";

const ICONS = { tasks: ListTodo, decisions: Gavel, pins: Pin, scheduled: Clock3 };

/**
 * What the room keeps, beside its messages, a tab for each: its tasks, what was
 * decided, pinned, and waits to be sent. Everything leads back to its message.
 */
export function RoomKeepsPanel({ room }: { room: Room }) {
  const t = useTranslations("rooms.keeps");
  const taskText = useTranslations("rooms.task");
  const decisionText = useTranslations("rooms.decision");
  const [adding, setAdding] = useState<"task" | "decision" | null>(null);
  const locale = useLocale();
  const workspace = useRequiredChatWorkspace();
  const {
    pins,
    decisions,
    tasks,
    scheduled,
    can_edit_tasks: canEditTasks,
  } = useRoomActivity(room.id);
  const { unmark, cancelScheduled } = useRoomActivityActions(room.id);
  const { can } = usePermissions();
  const board = useOpenRoomBoard(room.id);
  const writable = !room.is_archived;
  // Docked it stays beside the message it led to; over the chat it would hide it.
  const uncover = () => {
    const frame = document.getElementById(`${workspace.id}-panel-${workspace.activePanel}`);
    if (!frame || getComputedStyle(frame).position !== "relative") workspace.close();
  };
  const marks = (list: RoomMark[]) => (
    <ul className="divide-border/60 -my-2 divide-y">
      {list.map((mark) => (
        <MessageRefRow
          key={mark.message_id}
          roomId={room.id}
          of={mark}
          text={mark.text}
          note={mark.marked_by ? t(`by.${mark.kind}`, { name: mark.marked_by.name }) : undefined}
          onOpen={uncover}
        >
          {writable && (
            <Remove
              label={t("remove", { text: mark.text })}
              disabled={unmark.isPending}
              onClick={() => unmark.mutate({ id: mark.message_id, kind: mark.kind })}
            />
          )}
        </MessageRefRow>
      ))}
    </ul>
  );
  return (
    <>
      <Tab
        panel="tasks"
        count={tasks.length}
        add={
          writable && canEditTasks
            ? { label: taskText("new"), onClick: () => setAdding("task") }
            : undefined
        }
        action={
          writable &&
          tasks.length > 0 &&
          can(Perm.tablesCreate) && (
            <IconTooltip label={t("openBoard")}>
              <IconButton
                className="touch-hit -my-1 size-8"
                aria-label={t("openBoard")}
                disabled={board.isPending}
                onClick={() => board.mutate()}
              >
                <Table2 />
              </IconButton>
            </IconTooltip>
          )
        }
      >
        <RoomTaskBoard
          roomId={room.id}
          tasks={tasks}
          readOnly={!writable || !canEditTasks}
          onOpenMessage={uncover}
        />
      </Tab>
      <Tab
        panel="decisions"
        count={decisions.length}
        add={
          writable
            ? { label: decisionText("new"), onClick: () => setAdding("decision") }
            : undefined
        }
      >
        {marks(decisions)}
      </Tab>
      <Tab panel="pins" count={pins.length}>
        {marks(pins)}
      </Tab>
      <Tab panel="scheduled" count={scheduled.length}>
        <ul className="divide-border/60 -my-2 divide-y">
          {scheduled.map((post) => (
            <li key={post.id} className="flex items-start gap-2 py-2">
              <div className="min-w-0 flex-1">
                <p className="line-clamp-3 text-sm wrap-anywhere">{post.content}</p>
                <p
                  className={cn(
                    "text-xs",
                    post.refusal ? "text-destructive-ink" : "text-muted-foreground",
                  )}
                >
                  {post.refusal ??
                    new Date(post.send_at).toLocaleString(locale, {
                      dateStyle: "medium",
                      timeStyle: "short",
                    })}
                </p>
              </div>
              <Remove
                label={t("remove", { text: post.content })}
                disabled={cancelScheduled.isPending}
                onClick={() => cancelScheduled.mutate(post.id)}
              />
            </li>
          ))}
        </ul>
      </Tab>
      {adding === "task" && <MakeTaskDialog roomId={room.id} onClose={() => setAdding(null)} />}
      {adding === "decision" && <DecisionDialog roomId={room.id} onClose={() => setAdding(null)} />}
    </>
  );
}

/** One tab of the panel; an empty one says how something gets there, with its button. */
function Tab({
  panel,
  count,
  add,
  action,
  children,
}: {
  panel: RoomPanel;
  count: number;
  /** Starts a new one from here, where one can start without a message. */
  add?: { label: string; onClick: () => void };
  action?: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("rooms.keeps");
  return (
    <ChatWorkspaceFrame panel={panel}>
      <div className="border-foreground/10 flex min-h-14 shrink-0 items-center gap-2 border-b px-4 py-2">
        <h2 className="text-sm font-semibold">{t(`tab.${panel}`)}</h2>
        {count > 0 && <span className="text-muted-foreground text-xs tabular-nums">{count}</span>}
        <span className="flex-1" />
        {action}
        {add && count > 0 && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="-my-1"
            onClick={add.onClick}
          >
            <Plus aria-hidden />
            {add.label}
          </Button>
        )}
      </div>
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto p-4">
        {count === 0 ? (
          <PanelEmpty
            icon={ICONS[panel]}
            title={t(`emptyTitle.${panel}`)}
            action={
              add && (
                <Button type="button" size="sm" onClick={add.onClick}>
                  <Plus aria-hidden />
                  {add.label}
                </Button>
              )
            }
          >
            {t(`empty.${panel}`)}
          </PanelEmpty>
        ) : (
          children
        )}
      </div>
    </ChatWorkspaceFrame>
  );
}

function Remove({
  label,
  disabled,
  onClick,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      type="button"
      size="sm"
      variant="ghost"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="text-muted-foreground touch:size-11 mt-1 size-8 shrink-0 rounded-full p-0"
    >
      <X className="size-4" aria-hidden />
    </Button>
  );
}
