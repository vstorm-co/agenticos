"use client";

import { useMemo, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Gavel, ListTodo, Pin, PinOff } from "lucide-react";

import type { MessageAction } from "@/components/chat/message-action";
import { useRoomActivity, useRoomActivityActions } from "@/hooks/use-room-activity";

import { DecisionDialog } from "./decision-dialog";
import { MakeTaskDialog } from "./make-task-dialog";

interface Said {
  id: string;
  content: string;
}

/**
 * What a room adds to its saved messages' menus: pin it, keep a decision, make it a task.
 *
 * Held once for the room rather than by every message, with the dialogs those open.
 * `forMessage` is undefined outside a room and in one its reader cannot change.
 */
export function useRoomMessageActions(roomId: string | undefined): {
  forMessage: ((message: Said) => MessageAction[]) | undefined;
  dialogs: ReactNode;
} {
  const t = useTranslations("rooms");
  const { pins, decisions, can_edit_tasks: canEditTasks } = useRoomActivity(roomId);
  const { mark, unmark } = useRoomActivityActions(roomId ?? "");
  const [open, setOpen] = useState<{ dialog: "decision" | "task"; of: Said } | null>(null);
  const pin = mark.mutate;
  const unpin = unmark.mutate;
  const forMessage = useMemo(() => {
    if (roomId === undefined) return undefined;
    return ({ id, content }: Said): MessageAction[] => {
      const pinned = pins.some((kept) => kept.message_id === id);
      const decided = decisions.some((kept) => kept.message_id === id);
      return [
        {
          id: "room-pin",
          label: pinned ? t("keeps.unpin") : t("keeps.pin"),
          icon: pinned ? PinOff : Pin,
          onSelect: () => (pinned ? unpin : pin)({ id, kind: "pin" }),
        },
        {
          id: "room-decision",
          label: decided ? t("decision.undo") : t("decision.title"),
          icon: Gavel,
          onSelect: () =>
            decided
              ? unpin({ id, kind: "decision" })
              : setOpen({ dialog: "decision", of: { id, content } }),
        },
        ...(canEditTasks
          ? [
              {
                id: "room-task",
                label: t("task.title"),
                icon: ListTodo,
                onSelect: () => setOpen({ dialog: "task", of: { id, content } }),
              },
            ]
          : []),
      ];
    };
  }, [roomId, pins, decisions, canEditTasks, pin, unpin, t]);
  const Dialog = open?.dialog === "task" ? MakeTaskDialog : DecisionDialog;
  return {
    forMessage,
    dialogs: roomId !== undefined && open !== null && (
      <Dialog
        key={open.of.id}
        roomId={roomId}
        messageId={open.of.id}
        said={open.of.content}
        onClose={() => setOpen(null)}
      />
    ),
  };
}
