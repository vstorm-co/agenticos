"use client";

import { useLocale, useTranslations } from "next-intl";
import { Table2, X } from "lucide-react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { useOpenRoomBoard, useRoomActivityActions } from "@/hooks/use-room-activity";
import { usePermissions } from "@/hooks/use-permissions";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import type { Room } from "@/types/room";
import type { RoomActivity, RoomMark } from "@/types/room-activity";

import { MessageRefRow } from "./message-ref-row";
import { RoomTaskRow } from "./room-task-row";

export type KeepsTab = "pins" | "decisions" | "tasks" | "scheduled";
const TABS: KeepsTab[] = ["pins", "decisions", "tasks", "scheduled"];

/** Everything the room keeps, each line a way back to the message it came from. */
export function RoomKeepsDialog({
  room,
  activity,
  tab,
  onTab,
  onClose,
}: {
  room: Room;
  activity: RoomActivity;
  tab: KeepsTab;
  onTab: (tab: KeepsTab) => void;
  onClose: () => void;
}) {
  const t = useTranslations("rooms.keeps");
  const locale = useLocale();
  const { unmark, cancelScheduled } = useRoomActivityActions(room.id);
  const writable = !room.is_archived;
  const { can } = usePermissions();
  const board = useOpenRoomBoard(room.id);
  const marks = (list: RoomMark[]) => (
    <ul className="space-y-0.5">
      {list.map((mark) => (
        <MessageRefRow
          key={mark.message_id}
          roomId={room.id}
          of={mark}
          text={mark.text}
          note={mark.marked_by ? t(`by.${mark.kind}`, { name: mark.marked_by.name }) : undefined}
          onOpen={onClose}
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
  const body: Record<KeepsTab, React.ReactNode> = {
    pins: marks(activity.pins),
    decisions: marks(activity.decisions),
    tasks: (
      <ul className="space-y-1">
        {activity.tasks.map((task) => (
          <li key={task.task_id}>
            <RoomTaskRow
              roomId={room.id}
              task={task}
              readOnly={!writable}
              onOpenMessage={onClose}
            />
          </li>
        ))}
      </ul>
    ),
    scheduled: (
      <ul className="space-y-1">
        {activity.scheduled.map((post) => (
          <li key={post.id} className="flex items-start gap-2 py-1.5">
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
    ),
  };
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("title", { name: room.name })}</DialogTitle>
          <DialogDescription className="sr-only">{t("heading")}</DialogDescription>
        </DialogHeader>
        <Tabs
          value={tab}
          onValueChange={(value) => onTab(value as KeepsTab)}
          className="flex min-h-0 flex-1 flex-col"
        >
          <TabsList>
            {TABS.map((value) => (
              <TabsTrigger key={value} value={value}>
                {t(`tab.${value}`)}
              </TabsTrigger>
            ))}
          </TabsList>
          {TABS.map((value) => (
            <TabsContent key={value} value={value} className={cn(DIALOG_BODY, "mt-3")}>
              {activity[value].length > 0 ? (
                body[value]
              ) : (
                <p className="text-muted-foreground py-6 text-center text-sm">
                  {t(`empty.${value}`)}
                </p>
              )}
              {value === "tasks" && writable && can(Perm.tablesCreate) && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={board.isPending}
                  onClick={() => board.mutate()}
                  className="mx-auto mt-3 flex"
                >
                  <Table2 aria-hidden />
                  {t("openBoard")}
                </Button>
              )}
            </TabsContent>
          ))}
        </Tabs>
      </DialogContent>
    </Dialog>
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
