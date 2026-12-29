"use client";

import Link from "next/link";
import { ChevronDown, MoreHorizontal, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";

import { ConversationAgents } from "@/components/agents/conversation-agents";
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
import { useAgentPresence } from "@/hooks/use-agent-presence";
import {
  mayChangeStatus,
  useBoardColumn,
  type BoardColumn,
  type BoardColumnData,
} from "@/hooks/use-conversation-board";
import type { PresenceRun } from "@/lib/agent-presence-api";
import { getErrorMessage } from "@/lib/api-error";
import { platformCallKind } from "@/lib/approval-card";
import { ROUTES } from "@/lib/constants";
import { cn, timeAgo } from "@/lib/utils";
import { OPERATOR_PLAN_TOOL } from "@/lib/operator-plan";
import { useAuthStore } from "@/stores";
import type { Conversation } from "@/types";
import { presenceLine } from "./agent-presence-section";
import { WorkStatusChoices, WorkStatusIcon } from "./work-status";

/** What a chat needs now, before the status somebody gave it. */
type Group = "waiting" | "working" | "review" | "todo" | "in_progress" | "done" | "none";

const GROUPS: readonly Group[] = [
  "waiting",
  "working",
  "review",
  "in_progress",
  "todo",
  "none",
  "done",
];

/** Folded until asked for: finished work, and chats nobody ever sorted. */
const FOLDED: ReadonlySet<Group> = new Set(["done", "none"]);

const TONE: Partial<Record<Group, "warning" | "success">> = {
  waiting: "warning",
  review: "success",
};

/** Rows a group opens with; the rest come with "Show more". */
const FIRST_ROWS = 20;

interface Row {
  conversation: Conversation;
  /** The run that waits or works in it, where one does. */
  run: PresenceRun | null;
}

function groupOf(conversation: Conversation, run: PresenceRun | null): Group {
  if (run?.state === "waiting") return "waiting";
  if (run || conversation.running_since) return "working";
  if (conversation.unread) return "review";
  return conversation.work_status ?? "none";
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
 * The reader's chats by what they need: the ones waiting on them first, then the
 * ones an agent is working in, then answers they have not read. Those three come
 * from the runs themselves; the rest are the statuses people set, which any row's
 * menu changes for who may change that chat.
 */
export function ConversationBoard() {
  const t = useTranslations("chat.board");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const columns: Record<BoardColumn, ReturnType<typeof useBoardColumn>> = {
    todo: useBoardColumn("todo"),
    in_progress: useBoardColumn("in_progress"),
    done: useBoardColumn("done"),
    none: useBoardColumn("none"),
  };
  const presence = useAgentPresence();
  const reads = Object.values(columns);
  const failed = reads.find((read) => read.error);
  const live = liveRuns(presence.data?.items.flatMap((agent) => agent.runs) ?? []);
  const rows = new Map<Group, Row[]>();
  for (const { data } of reads) {
    for (const conversation of data?.items ?? []) {
      const run = live.get(conversation.id) ?? null;
      const group = groupOf(conversation, run);
      rows.set(group, [...(rows.get(group) ?? []), { conversation, run }]);
    }
  }
  if (reads.some((read) => read.isLoading))
    return (
      <div role="status" aria-label={tc("loading")} className="space-y-3">
        {[0, 1, 2].map((row) => (
          <Skeleton key={row} className="h-16 w-full rounded-2xl" />
        ))}
      </div>
    );
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-6 pb-4">
      {failed && (
        <div className="flex flex-wrap items-center gap-3">
          <p role="alert" className="text-destructive text-sm">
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
      {GROUPS.map((group) => (
        <BoardGroup
          key={group}
          group={group}
          rows={rows.get(group) ?? []}
          total={totalOf(group, rows, columns)}
        />
      ))}
      {!failed && rows.size === 0 && (
        <p className="text-muted-foreground py-12 text-center text-sm">{t("empty")}</p>
      )}
    </div>
  );
}

/** A status can hold more chats than the board reads; its count still says how many. */
function totalOf(
  group: Group,
  rows: Map<Group, Row[]>,
  columns: Record<BoardColumn, { data?: BoardColumnData }>,
): number {
  const shown = rows.get(group)?.length ?? 0;
  if (group === "waiting" || group === "working" || group === "review") return shown;
  const { data } = columns[group];
  return shown + Math.max(0, (data?.total ?? 0) - (data?.items.length ?? 0));
}

function BoardGroup({ group, rows, total }: { group: Group; rows: Row[]; total: number }) {
  const t = useTranslations("chat.board");
  const [open, setOpen] = useState(!FOLDED.has(group));
  const [limit, setLimit] = useState(FIRST_ROWS);
  if (rows.length === 0) return null;
  const title = t(`groups.${group}`);
  return (
    <section aria-label={title} className="min-w-0">
      <header className="mb-2.5 flex min-h-8 items-center gap-2 px-1">
        <h2 className={cn("text-base font-semibold", !open && "text-muted-foreground")}>{title}</h2>
        <Badge
          variant={TONE[group] ?? "secondary"}
          className={cn(
            "tabular-nums",
            group === "working" && "bg-badge/45 text-foreground dark:bg-badge/25",
          )}
        >
          {total}
        </Badge>
        {FOLDED.has(group) && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            aria-expanded={open}
            aria-label={t(open ? "hideGroup" : "showGroup", { group: title })}
            onClick={() => setOpen(!open)}
          >
            <ChevronDown className={cn("transition-transform", open && "rotate-180")} aria-hidden />
            {t(open ? "hide" : "show")}
          </Button>
        )}
      </header>
      {open && (
        <ul className="bg-card divide-y rounded-2xl border">
          {rows.slice(0, limit).map((row) => (
            <BoardRow key={row.conversation.id} group={group} {...row} />
          ))}
          {rows.length > limit && (
            <li className="p-2 text-center">
              <Button size="sm" variant="ghost" onClick={() => setLimit(limit + FIRST_ROWS)}>
                {t("more")}
              </Button>
            </li>
          )}
          {rows.length <= limit && total > rows.length && (
            <li className="text-muted-foreground p-3 text-center text-xs">
              {t("newest", { shown: rows.length, total })}
            </li>
          )}
        </ul>
      )}
    </section>
  );
}

function BoardRow({ group, conversation, run }: Row & { group: Group }) {
  const t = useTranslations("chat.board");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const userId = useAuthStore((state) => state.user?.id);
  const title = conversation.title || t("untitled");
  const live = group === "waiting" || group === "working";
  const agent = conversation.agents?.[0]?.name;
  const at =
    (live && (run?.started_at ?? conversation.running_since)) ||
    (conversation.updated_at ?? conversation.created_at);
  const line = run ? <RunLine run={run} /> : null;
  return (
    <li className="group hover:bg-muted/30 relative isolate flex min-w-0 items-center gap-3 px-4 py-3 transition-colors first:rounded-t-2xl last:rounded-b-2xl">
      <Link
        href={`${ROUTES.CHAT}?id=${conversation.id}`}
        aria-label={t("open", { title })}
        className="focus-visible:ring-ring absolute inset-0 -z-10 rounded-[inherit] outline-none focus-visible:ring-2"
      />
      <span className="grid w-8 shrink-0 place-items-center">
        {conversation.agents?.length || conversation.coding_agents?.length ? (
          <ConversationAgents
            agents={conversation.agents}
            codingAgents={conversation.coding_agents}
            size="row"
            showName={false}
            compact
          />
        ) : (
          <WorkStatusIcon status={conversation.work_status} />
        )}
      </span>
      <span className="pointer-events-none min-w-0 flex-1">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate text-sm font-medium">{title}</span>
          {conversation.share_permission && (
            <span role="img" aria-label={t("shared")} title={t("shared")}>
              <Users aria-hidden className="text-muted-foreground size-3.5" />
            </span>
          )}
        </span>
        <span className="text-muted-foreground block truncate text-sm">
          {line ?? <span className="md:hidden">{agent}</span>}
        </span>
      </span>
      <span className="text-muted-foreground pointer-events-none w-40 shrink-0 truncate text-sm max-md:hidden">
        {agent}
      </span>
      <span className="text-muted-foreground pointer-events-none w-24 shrink-0 truncate text-sm max-sm:hidden">
        {timeAgo(at, tTime, locale)}
      </span>
      <span className="pointer-events-none flex w-28 shrink-0 justify-end max-sm:hidden [&>a]:pointer-events-auto">
        {group === "working" && (
          <span
            aria-hidden
            className="bg-badge/35 relative h-1 w-full overflow-hidden rounded-full"
          >
            <span className="bg-badge absolute inset-y-0 w-1/2 animate-pulse rounded-full motion-reduce:animate-none" />
          </span>
        )}
        {(group === "waiting" || group === "review") && (
          <Button
            asChild
            size="sm"
            variant={group === "waiting" ? "default" : "secondary"}
            tabIndex={-1}
          >
            <Link href={`${ROUTES.CHAT}?id=${conversation.id}`} aria-hidden>
              {t(
                group === "review"
                  ? "actions.read"
                  : run?.waiting_for === "answer"
                    ? "actions.answer"
                    : "actions.review",
              )}
            </Link>
          </Button>
        )}
      </span>
      {!mayChangeStatus(conversation, userId) ? (
        // Its place is kept, so the columns stand in line with the rows that have one.
        <span aria-hidden className="size-8 shrink-0" />
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <IconButton aria-label={t("moveNamed", { title })}>
              <MoreHorizontal className="size-4" />
            </IconButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuLabel>{t("moveTo")}</DropdownMenuLabel>
            <WorkStatusChoices conversation={conversation} />
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </li>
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
