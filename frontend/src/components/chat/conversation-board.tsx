"use client";

import Link from "next/link";
import { GripVertical, MoreHorizontal, Users } from "lucide-react";
import { LayoutGroup, MotionConfig, motion } from "motion/react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ComponentProps, type ReactNode } from "react";

import { ConversationAgents } from "@/components/agents/conversation-agents";
import { KANBAN_CARD } from "@/components/tables/kanban-card";
import { KanbanDragPreview } from "@/components/tables/kanban-drag-preview";
import { KANBAN_HEADER, KANBAN_LANE, KANBAN_LANE_OVER } from "@/components/tables/table-layout";
import { useKanbanDrag } from "@/components/tables/use-kanban-drag";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuTrigger,
  IconButton,
  Skeleton,
} from "@/components/ui";
import { EmptyNote } from "@/components/ui/empty-note";
import { useAgentPresence } from "@/hooks/use-agent-presence";
import {
  BOARD_COLUMNS,
  mayChangeStatus,
  useBoardColumn,
  useSetWorkStatus,
  type BoardColumn,
} from "@/hooks/use-conversation-board";
import type { PresenceRun } from "@/lib/agent-presence-api";
import { getErrorMessage } from "@/lib/api-error";
import { platformCallKind } from "@/lib/approval-card";
import { ROUTES } from "@/lib/constants";
import { cn, timeAgo } from "@/lib/utils";
import { OPERATOR_PLAN_TOOL } from "@/lib/operator-plan";
import { useAuthStore } from "@/stores";
import type { Conversation, WorkStatus } from "@/types";
import { presenceLine } from "./agent-presence-section";
import { WorkStatusChoices, WorkStatusIcon } from "./work-status";

/** What a chat needs now, whatever status somebody gave it; none where it is quiet. */
type Need = "waiting" | "working" | "review";

/** A lane shows the chats waiting on the reader first, then work under way, then unread. */
const NEEDS: readonly (Need | null)[] = ["waiting", "working", "review", null];

/** Cards a lane opens with; the rest come with "Show more". */
const FIRST_CARDS = 20;

/** Lanes share the width where they fit and keep a readable one where they do not. */
const BOARD =
  "grid min-h-0 flex-1 auto-cols-[minmax(17rem,1fr)] grid-flow-col grid-rows-[minmax(0,1fr)] gap-3 overflow-x-auto overflow-y-hidden pb-[max(1rem,var(--phone-foot,0px))] max-sm:auto-cols-[82%]";

interface Card {
  conversation: Conversation;
  /** The run that waits or works in it, where one does. */
  run: PresenceRun | null;
  need: Need | null;
}

function needOf(conversation: Conversation, run: PresenceRun | null): Need | null {
  if (run?.state === "waiting") return "waiting";
  if (run || conversation.running_since) return "working";
  return conversation.unread ? "review" : null;
}

/** The run each chat should be known by: one that waits on the reader before one at work. */
function liveRuns(runs: PresenceRun[]): Map<string, PresenceRun> {
  const live = new Map<string, PresenceRun>();
  for (const run of runs) {
    if (!run.conversation_id) continue;
    if (run.state !== "waiting" && run.state !== "working" && run.state !== "thinking") continue;
    if (live.get(run.conversation_id)?.state !== "waiting") live.set(run.conversation_id, run);
  }
  return live;
}

/**
 * The reader's chats in a lane per status. A card is dragged to another lane, or
 * moved from its menu, by whoever may change that chat. What a chat needs now
 * comes from its runs: those cards say it and stand first in their lane.
 */
export function ConversationBoard() {
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const lanes: Record<BoardColumn, ReturnType<typeof useBoardColumn>> = {
    none: useBoardColumn("none"),
    todo: useBoardColumn("todo"),
    in_progress: useBoardColumn("in_progress"),
    done: useBoardColumn("done"),
  };
  const presence = useAgentPresence();
  const setStatus = useSetWorkStatus();
  const drag = useKanbanDrag<Conversation>((conversation, target) => {
    if ((conversation.work_status ?? null) !== target)
      setStatus.mutate({ id: conversation.id, status: target as WorkStatus | null });
  });
  const live = liveRuns(presence.data?.items.flatMap((agent) => agent.runs) ?? []);
  const cardOf = (conversation: Conversation): Card => {
    const run = live.get(conversation.id) ?? null;
    return { conversation, run, need: needOf(conversation, run) };
  };
  const reads = Object.values(lanes);
  const failed = reads.find((read) => read.error);
  return (
    <MotionConfig reducedMotion="user">
      {failed && (
        <div className="flex flex-wrap items-center gap-3">
          <p role="alert" className="text-destructive-ink text-sm">
            {getErrorMessage(failed.error, tErrors)}
          </p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void Promise.all(reads.map((read) => read.refetch()))}
          >
            {tc("retry")}
          </Button>
        </div>
      )}
      <LayoutGroup>
        <div data-kanban-board className={BOARD}>
          {BOARD_COLUMNS.map((column) => (
            <BoardLane
              key={column}
              column={column}
              loading={lanes[column].isLoading}
              cards={(lanes[column].data?.items ?? []).map(cardOf)}
              total={lanes[column].data?.total ?? 0}
              cardProps={drag.cardProps}
              laneProps={drag.laneProps(column === "none" ? null : column, true)}
            />
          ))}
        </div>
      </LayoutGroup>
      {drag.draggingItem && (
        <KanbanDragPreview drag={drag}>
          <CardFace {...cardOf(drag.draggingItem)} />
        </KanbanDragPreview>
      )}
    </MotionConfig>
  );
}

type Drag = ReturnType<typeof useKanbanDrag<Conversation>>;

function BoardLane({
  column,
  loading,
  cards,
  total,
  cardProps,
  laneProps,
}: {
  column: BoardColumn;
  loading: boolean;
  cards: Card[];
  /** A status can hold more chats than the board reads; its count still says how many. */
  total: number;
  cardProps: Drag["cardProps"];
  laneProps: ComponentProps<"section">;
}) {
  const t = useTranslations("chat.board");
  const tc = useTranslations("common");
  const [limit, setLimit] = useState(FIRST_CARDS);
  const title = t(`groups.${column}`);
  const sorted = NEEDS.flatMap((need) => cards.filter((card) => card.need === need));
  return (
    <section
      {...laneProps}
      aria-label={title}
      aria-busy={loading || undefined}
      className={cn(KANBAN_LANE, KANBAN_LANE_OVER, "min-h-0 w-auto min-w-0 p-2")}
    >
      <header className={KANBAN_HEADER}>
        <h2 className="flex min-w-0 items-center gap-2 text-sm font-medium">
          <WorkStatusIcon status={column === "none" ? null : column} />
          <span className="truncate">{title}</span>
        </h2>
        {!loading && (
          <Badge variant="secondary" className="tabular-nums">
            {total}
          </Badge>
        )}
      </header>
      {loading ? (
        <div role="status" aria-label={tc("loading")} className="space-y-2">
          {[0, 1, 2].map((card) => (
            <Skeleton key={card} className="h-24 w-full rounded-xl" />
          ))}
        </div>
      ) : cards.length === 0 ? (
        <EmptyNote className="min-h-24">{t("empty")}</EmptyNote>
      ) : (
        // Each lane scrolls under its own heading, so every lane stays a place to drop on.
        <ul className="-mx-1 min-h-0 grow scrollbar-thin space-y-2 overflow-y-auto overscroll-y-contain px-1 pb-1">
          {sorted.slice(0, limit).map((card) => (
            <BoardCard key={card.conversation.id} card={card} cardProps={cardProps} />
          ))}
        </ul>
      )}
      {cards.length > limit && (
        <Button size="sm" variant="ghost" onClick={() => setLimit(limit + FIRST_CARDS)}>
          {t("more")}
        </Button>
      )}
      {cards.length <= limit && total > cards.length && (
        <p className="text-muted-foreground px-1 text-center text-xs">
          {t("newest", { shown: cards.length, total })}
        </p>
      )}
    </section>
  );
}

function BoardCard({ card, cardProps }: { card: Card; cardProps: Drag["cardProps"] }) {
  const t = useTranslations("chat.board");
  const { conversation } = card;
  const movable = mayChangeStatus(
    conversation,
    useAuthStore((state) => state.user?.id),
  );
  const title = conversation.title || t("untitled");
  return (
    <motion.li
      layout="position"
      layoutId={conversation.id}
      transition={{ duration: 0.18 }}
      className="min-w-0"
    >
      <div
        {...(movable ? cardProps(conversation) : undefined)}
        data-touch-drag-handle={movable || undefined}
        className={cn(KANBAN_CARD, movable && "cursor-grab active:cursor-grabbing")}
      >
        <Link
          href={`${ROUTES.CHAT}?id=${conversation.id}`}
          // The card is what is dragged, not the address of its chat.
          draggable={false}
          aria-label={t("open", { title })}
          className="focus-visible:ring-ring absolute inset-0 z-0 rounded-[inherit] outline-none focus-visible:ring-2"
        />
        <CardFace
          {...card}
          handle={
            movable && (
              <span
                aria-hidden
                data-kanban-handle
                className="text-muted-foreground touch:flex pointer-events-auto relative -my-3 -ms-3 -me-1 hidden h-11 w-9 shrink-0 touch-none items-center justify-center select-none"
              >
                <GripVertical className="size-4" />
              </span>
            )
          }
          menu={
            movable && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <IconButton
                    data-kanban-actions
                    aria-label={t("moveNamed", { title })}
                    className="touch:opacity-100 bg-card pointer-events-auto -my-2 -me-2 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100 [@media(hover:hover)]:absolute [@media(hover:hover)]:top-0 [@media(hover:hover)]:right-0"
                  >
                    <MoreHorizontal className="size-4" />
                  </IconButton>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuLabel>{t("moveTo")}</DropdownMenuLabel>
                  <WorkStatusChoices conversation={conversation} />
                </DropdownMenuContent>
              </DropdownMenu>
            )
          }
        />
      </div>
    </motion.li>
  );
}

/** A card's own content, also what is seen under the pointer while it is dragged. */
function CardFace({
  conversation,
  run,
  need,
  handle,
  menu,
}: Card & { handle?: ReactNode; menu?: ReactNode }) {
  const t = useTranslations("chat.board");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const at =
    ((need === "waiting" || need === "working") &&
      (run?.started_at ?? conversation.running_since)) ||
    (conversation.updated_at ?? conversation.created_at);
  const withAgent = Boolean(conversation.agents?.length || conversation.coding_agents?.length);
  return (
    // The link under it opens the chat; only what can be pressed takes the pointer.
    <div className="pointer-events-none relative space-y-2.5">
      <div className="flex items-start gap-2">
        {handle}
        <p className="line-clamp-2 min-w-0 flex-1 leading-5 font-medium wrap-anywhere">
          {conversation.title || t("untitled")}
        </p>
        {menu}
      </div>
      {need && <CardNeed need={need} run={run} conversation={conversation} />}
      <div className="text-muted-foreground flex min-h-5 items-center gap-2 text-xs">
        {withAgent && (
          <span className="-ms-1">
            <ConversationAgents
              agents={conversation.agents}
              codingAgents={conversation.coding_agents}
              size="row"
              showName={false}
              compact
            />
          </span>
        )}
        <span className="min-w-0 flex-1 truncate">{conversation.agents?.[0]?.name}</span>
        {conversation.share_permission && (
          <span role="img" aria-label={t("shared")} title={t("shared")}>
            <Users aria-hidden className="size-3.5" />
          </span>
        )}
        <span className="shrink-0">{timeAgo(at, tTime, locale)}</span>
      </div>
    </div>
  );
}

const NEED_DOT: Record<Need, string> = {
  waiting: "bg-warning",
  working: "bg-badge motion-safe:animate-pulse",
  review: "bg-success",
};

/** What the chat needs, what its run asks or does, and the way to answer it. */
function CardNeed({ need, run, conversation }: { need: Need } & Omit<Card, "need">) {
  const t = useTranslations("chat.board");
  return (
    <div className="flex items-end gap-2">
      <div className="min-w-0 flex-1 space-y-0.5 text-xs">
        <p className="flex items-center gap-1.5 font-medium">
          <span aria-hidden className={cn("size-2 shrink-0 rounded-full", NEED_DOT[need])} />
          {t(`groups.${need}`)}
        </p>
        {run && (
          <p className="text-muted-foreground line-clamp-2 wrap-anywhere">
            <RunLine run={run} />
          </p>
        )}
      </div>
      {need === "waiting" && (
        <Button asChild size="sm" tabIndex={-1} className="pointer-events-auto">
          <Link
            data-kanban-actions
            href={`${ROUTES.CHAT}?id=${conversation.id}`}
            draggable={false}
            aria-hidden
          >
            {t(run?.waiting_for === "answer" ? "actions.answer" : "actions.review")}
          </Link>
        </Button>
      )}
    </div>
  );
}

/** What the run asks or does, in the words the chat list uses for it. */
function RunLine({ run }: { run: PresenceRun }): ReactNode {
  const t = useTranslations("chat.presence");
  const tTools = useTranslations("chat.tools");
  const words = useTranslations("chat.approvals");
  if (run.state === "waiting") {
    const question = run.questions[0]?.questions[0]?.question;
    if (question) return question;
    const tool = run.approvals[0]?.tool_name ?? "";
    if (tool === OPERATOR_PLAN_TOOL) return words("plan.askAll");
    const kind = platformCallKind(tool);
    if (kind !== null) return words(`${kind}.ask`, { count: run.approvals.length });
  }
  return presenceLine(run, t, tTools);
}
