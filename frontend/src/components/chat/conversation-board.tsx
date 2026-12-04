"use client";

import Link from "next/link";
import { createPortal } from "react-dom";
import { MoreHorizontal, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { HTMLAttributes } from "react";

import { ConversationAgents } from "@/components/agents/conversation-agents";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
  IconButton,
  Skeleton,
} from "@/components/ui";
import { useKanbanDrag } from "@/components/tables/use-kanban-drag";
import {
  BOARD_COLUMNS,
  mayChangeStatus,
  useBoardColumn,
  useSetWorkStatus,
  type BoardColumn,
} from "@/hooks/use-conversation-board";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { cn, timeAgo } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { Conversation, WorkStatus } from "@/types";
import { WorkStatusIcon } from "./work-status";

const CARD =
  "group border-border/60 bg-card hover:border-foreground/20 relative isolate space-y-2 rounded-xl border p-3 text-sm shadow-sm transition-[border-color,box-shadow] hover:shadow-md";

function statusOf(column: BoardColumn): WorkStatus | null {
  return column === "none" ? null : column;
}

/**
 * The reader's chats as a board: one column per status, and one for chats
 * nobody gave a status. Dragging a card to another column sets its status; so
 * does "Move to" on the card, for a keyboard or a screen reader. A chat the
 * reader may only view can be opened from here and not moved.
 */
export function ConversationBoard() {
  const userId = useAuthStore((state) => state.user?.id);
  const setStatus = useSetWorkStatus();
  const move = (conversation: Conversation, column: BoardColumn) => {
    const status = statusOf(column);
    if ((conversation.work_status ?? null) === status) return;
    setStatus.mutate({ id: conversation.id, status });
  };
  const { cardProps, laneProps, draggingItem, position, preview } = useKanbanDrag<Conversation>(
    (conversation, target) => move(conversation, (target ?? "none") as BoardColumn),
  );
  return (
    <>
      <div
        data-kanban-board
        className="flex min-h-0 flex-1 items-stretch gap-4 overflow-x-auto pb-2"
      >
        {BOARD_COLUMNS.map((column) => (
          <BoardLane
            key={column}
            column={column}
            userId={userId}
            dropProps={laneProps(statusOf(column), true)}
            cardProps={cardProps}
            onMove={move}
          />
        ))}
      </div>
      {draggingItem !== null &&
        position !== null &&
        preview !== null &&
        createPortal(
          <div
            data-kanban-drag-preview
            aria-hidden
            inert
            className={cn(CARD, "pointer-events-none fixed z-[100] shadow-xl")}
            style={{
              left: position.x - preview.offsetX,
              top: position.y - preview.offsetY,
              width: preview.width,
              minHeight: preview.height,
            }}
          >
            <CardBody conversation={draggingItem} />
          </div>,
          document.body,
        )}
    </>
  );
}

function BoardLane({
  column,
  userId,
  dropProps,
  cardProps,
  onMove,
}: {
  column: BoardColumn;
  userId: string | undefined;
  dropProps: HTMLAttributes<HTMLDivElement>;
  cardProps: (conversation: Conversation) => HTMLAttributes<HTMLDivElement>;
  onMove: (conversation: Conversation, column: BoardColumn) => void;
}) {
  const t = useTranslations("chat.board");
  const tStatus = useTranslations("chat.workStatus");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const { data, isLoading, error, refetch } = useBoardColumn(column);
  const items = data?.items ?? [];
  const heading = tStatus(column);
  return (
    <section
      aria-label={heading}
      className="bg-foreground/[0.025] data-[drag-over=true]:bg-accent/70 data-[drag-over=true]:ring-ring/40 flex min-h-full w-72 shrink-0 flex-col gap-3 rounded-2xl p-3 transition-colors data-[drag-over=true]:ring-2 data-[drag-over=true]:ring-inset"
      {...dropProps}
    >
      <h2 className="flex items-center gap-2 px-1 py-1 text-sm font-medium">
        <WorkStatusIcon status={statusOf(column)} />
        <span className="min-w-0 flex-1 truncate">{heading}</span>
        {data && <Badge variant="secondary">{data.total}</Badge>}
      </h2>
      <div className="min-h-24 flex-1 space-y-2">
        {isLoading && <Skeleton className="h-16 w-full" />}
        {!isLoading && !error && items.length === 0 && (
          <p className="text-muted-foreground border-border/60 flex min-h-24 items-center justify-center rounded-xl border border-dashed px-3 text-xs">
            {t("empty")}
          </p>
        )}
        {items.map((conversation) => {
          const movable = mayChangeStatus(conversation, userId);
          return (
            <div
              key={conversation.id}
              data-board-card={conversation.id}
              className={CARD}
              {...(movable ? cardProps(conversation) : { draggable: false })}
            >
              <Link
                href={`${ROUTES.CHAT}?id=${conversation.id}`}
                aria-label={t("open", { title: conversation.title || t("untitled") })}
                className="focus-visible:ring-ring absolute inset-0 -z-10 rounded-[inherit] outline-none focus-visible:ring-2"
              />
              <CardBody conversation={conversation} />
              {movable && (
                <div data-kanban-actions className="absolute top-2 right-2">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <IconButton
                        aria-label={t("moveNamed", { title: conversation.title || t("untitled") })}
                        className="touch:opacity-100 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
                      >
                        <MoreHorizontal className="size-4" />
                      </IconButton>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuLabel>{t("moveTo")}</DropdownMenuLabel>
                      {BOARD_COLUMNS.filter((target) => target !== column).map((target) => (
                        <DropdownMenuItem
                          key={target}
                          onSelect={() => onMove(conversation, target)}
                        >
                          <WorkStatusIcon status={statusOf(target)} />
                          {tStatus(target)}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
              )}
            </div>
          );
        })}
        {data && data.total > items.length && (
          <p className="text-muted-foreground px-1 text-xs">
            {t("newest", { shown: items.length, total: data.total })}
          </p>
        )}
      </div>
      {error && (
        <div className="space-y-2 px-1">
          <p role="alert" className="text-destructive text-xs">
            {getErrorMessage(error, tErrors)}
          </p>
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            {tc("retry")}
          </Button>
        </div>
      )}
    </section>
  );
}

function CardBody({ conversation }: { conversation: Conversation }) {
  const t = useTranslations("chat.board");
  const tTime = useTranslations("time");
  const locale = useLocale();
  return (
    <>
      <p className="pr-7 leading-5 font-medium break-words">
        {conversation.title || t("untitled")}
      </p>
      <div className="text-muted-foreground flex min-w-0 items-center gap-2 text-xs">
        <ConversationAgents
          agents={conversation.agents}
          codingAgents={conversation.coding_agents}
          showName={false}
        />
        {conversation.share_permission && (
          <span role="img" aria-label={t("shared")} title={t("shared")}>
            <Users aria-hidden className="size-3.5" />
          </span>
        )}
        <span className="truncate">
          {timeAgo(conversation.updated_at ?? conversation.created_at, tTime, locale)}
        </span>
      </div>
    </>
  );
}
