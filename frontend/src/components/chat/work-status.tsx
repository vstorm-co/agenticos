"use client";

import { Circle, CircleCheck, CircleDashed, CircleDot, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui";
import { BOARD_COLUMNS, useSetWorkStatus, type BoardColumn } from "@/hooks/use-conversation-board";
import { cn } from "@/lib/utils";
import type { Conversation, WorkStatus } from "@/types";

const ICONS: Record<BoardColumn, LucideIcon> = {
  none: CircleDashed,
  todo: Circle,
  in_progress: CircleDot,
  done: CircleCheck,
};

/** The mark a status is drawn with, in the menu, on a row and over a board column. */
export function WorkStatusIcon({
  status,
  className,
}: {
  status: WorkStatus | null | undefined;
  className?: string;
}) {
  const column = status ?? "none";
  const Icon = ICONS[column];
  return (
    <Icon
      aria-hidden
      className={cn(
        "size-4 shrink-0",
        column === "in_progress" && "text-warning",
        column === "done" && "text-success",
        column === "none" || column === "todo" ? "text-muted-foreground" : undefined,
        className,
      )}
    />
  );
}

/** To do, In progress, Done or none, as the choices of an open menu. */
export function WorkStatusChoices({ conversation }: { conversation: Conversation }) {
  const t = useTranslations("chat.workStatus");
  const setStatus = useSetWorkStatus();
  const current: BoardColumn = conversation.work_status ?? "none";
  return (
    <DropdownMenuRadioGroup
      value={current}
      onValueChange={(next) =>
        setStatus.mutate({
          id: conversation.id,
          status: next === "none" ? null : (next as WorkStatus),
        })
      }
    >
      {BOARD_COLUMNS.map((column) => (
        <DropdownMenuRadioItem key={column} value={column} indicator="check">
          <WorkStatusIcon status={column === "none" ? null : column} />
          {t(column)}
        </DropdownMenuRadioItem>
      ))}
    </DropdownMenuRadioGroup>
  );
}

/**
 * "Status" in a chat's actions menu: To do, In progress, Done, or none. Callers
 * render it only for who may change the chat (`mayChangeStatus`).
 */
export function WorkStatusSubmenu({ conversation }: { conversation: Conversation }) {
  const t = useTranslations("chat.workStatus");
  return (
    <DropdownMenuSub>
      <DropdownMenuSubTrigger>
        <WorkStatusIcon status={conversation.work_status} />
        {t("label")}
      </DropdownMenuSubTrigger>
      <DropdownMenuSubContent>
        <WorkStatusChoices conversation={conversation} />
      </DropdownMenuSubContent>
    </DropdownMenuSub>
  );
}
