"use client";

import { useMoney } from "@/components/providers/currency-provider";
import { cn } from "@/lib/utils";

import type { ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { Database, ThumbsDown } from "lucide-react";
import { ChatIcon as MessageSquare } from "@/components/icons/product-icons";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { RunStatusBadge } from "@/components/agents/status-badge";
import { PartialBadge } from "@/components/runs/partial-badge";
import { displayName, type IdentifiedMember } from "@/components/orgs/member-identity";
import { RunSourceTag } from "@/components/runs/run-source";
import { ModalityBadge, SurfaceIcon, surfaceLabel } from "@/components/runs/surface-icon";
import { clock } from "@/lib/voice/clock";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { Badge, DataTable, EntityAvatar, type Column } from "@/components/ui";
import { useAuthStore } from "@/stores";
import { ROUTES } from "@/lib/constants";
import { modelShortName } from "@/lib/model-profiles";
import { formatDateTime, formatElapsed, formatRunDuration, timeAgo } from "@/lib/utils";
import { isRagCall, type ActivityRow, type RagCall } from "@/types/rag-activity";
import type { AgentRun } from "@/types/runs";

/** The orders `GET /runs` offers, matching `RunOrder` on the backend. */
export type RunSortKey = "started_at" | "duration" | "cost" | "tokens";
export type RunDetailColumn = "user" | "surface" | "model" | "tokens";
const DETAIL_COLUMNS: ReadonlySet<string> = new Set(["user", "surface", "model", "tokens"]);

export interface RunSort {
  by: RunSortKey;
  dir: "asc" | "desc";
}

/** What a model call shows in the columns runs are read by, keyed by column. */
function useCallCells(): Record<string, (call: RagCall) => ReactNode> {
  const t = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const nothing = <span className="text-muted-foreground text-xs">-</span>;
  const named = (call: RagCall) => (
    <span className="flex min-w-0 items-center gap-2 text-xs">
      <span className="bg-muted text-muted-foreground grid size-5 shrink-0 place-items-center rounded-md">
        <Database className="size-3" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="block truncate">
          {t(`rag.${call.operation}`)}
          {call.input_count > 1 && (
            <span className="text-muted-foreground ms-1.5 tabular-nums">×{call.input_count}</span>
          )}
        </span>
        {call.document_name && (
          <span className="text-muted-foreground block truncate" title={call.document_name}>
            {call.document_name}
          </span>
        )}
      </span>
    </span>
  );
  const started = (call: RagCall) => (
    <time
      className="text-muted-foreground text-xs whitespace-nowrap"
      dateTime={call.started_at}
      title={formatDateTime(call.started_at, locale)}
    >
      {timeAgo(call.started_at, tTime, locale)}
    </time>
  );
  return {
    status: (call) => (
      <div className="space-y-1">
        <span title={call.error ?? undefined}>
          <RunStatusBadge status={call.error ? "failed" : "completed"} />
        </span>
        <div className="space-y-1 sm:hidden">
          {named(call)}
          {started(call)}
        </div>
      </div>
    ),
    agent: (call) => <div className="max-w-[12rem]">{named(call)}</div>,
    user: () => nothing,
    surface: () => (
      <span className="text-muted-foreground whitespace-nowrap">{t("rag.title")}</span>
    ),
    model: (call) => (
      <span className="flex items-center gap-1.5 text-xs">
        <ProviderIcon provider={call.provider} className="h-3.5 w-3.5 shrink-0" />
        <span className="max-w-[11rem] truncate" title={call.model}>
          {modelShortName(call.model)}
        </span>
      </span>
    ),
    tokens: (call) =>
      call.input_tokens === null && call.output_tokens === null ? (
        nothing
      ) : (
        <span className="font-mono text-xs">
          {((call.input_tokens ?? 0) + (call.output_tokens ?? 0)).toLocaleString(locale)}
        </span>
      ),
    // A call made for a run is on that run's bill already, so it reads as a part of it.
    cost: (call) =>
      call.cost_usd === null ? (
        nothing
      ) : (
        <span
          className={cn(
            "font-mono text-xs wrap-anywhere sm:whitespace-nowrap",
            call.run_id !== null && "text-muted-foreground",
          )}
          title={call.run_id === null ? undefined : t("rag.inRunCost")}
        >
          {formatMoney(call.cost_usd, locale)}
        </span>
      ),
    duration: (call) => (
      <span className="text-muted-foreground font-mono text-xs whitespace-nowrap">
        {formatElapsed(call.duration_ms, locale)}
      </span>
    ),
    started_at: started,
    conversation: () => null,
  };
}

/**
 * Run history as rows, wherever they came from.
 *
 * One table for the top level and for one run's delegations, because a row is a
 * row - what differs is which rows were asked for, and that is the caller's
 * sentence to write. The one thing the table itself must never do is let the two
 * kinds look identical: a delegated row's cost is *already inside* its parent's,
 * so a page that mixes them silently has a cost column nobody can add up. That
 * is the bug this badge exists for, next to a month-to-date figure that counts
 * each parent once.
 *
 * `sort`/`onSort` turn the Started, Took and Cost headers into sort controls.
 * Both are optional and travel together: a delegations table and a focused run
 * render the same rows with nothing to sort - the order came from the one query
 * that asked for them - so they pass neither and get plain headers. When they
 * are given, the sort is the server's over the whole narrowed set, never this
 * page of rows: the slowest run of a month is not in whichever twenty-five a
 * feed returned.
 *
 * Activity also lists the model calls behind retrieval and summaries here. A call
 * fills the same columns and says what it was for where a run names its agent.
 */
export function RunTable({
  runs,
  sort,
  onSort,
  onOpen,
  openRunId,
  fillHeight,
  agentsById,
  membersById,
  detailColumns,
}: {
  runs: readonly ActivityRow[];
  /** Omit for all metadata, or choose the detail columns shown beside the essentials. */
  detailColumns?: readonly RunDetailColumn[];
  sort?: RunSort;
  onSort?: (sort: RunSort) => void;
  /** Opens a row's detail. Given, every row becomes clickable; a delegations
   * table and a focused run pass nothing - the detail is already on screen. */
  onOpen?: (row: ActivityRow) => void;
  /** Which row the detail beside this table is showing, when one is. */
  openRunId?: string | null;
  /** Scroll the rows inside the card, headers pinned - see `DataTable`. */
  fillHeight?: boolean;
  /** Names for the Agent column, keyed by id. Given only by a caller whose
   * reader holds agents:view - the column is withheld, not dashed out, when
   * the names cannot be resolved. */
  agentsById?: Map<
    string,
    { name: string; slug: string; has_avatar?: boolean; avatar_color?: number | null }
  >;
  /** Faces for the User column, from the member list any member may read. */
  membersById?: Map<string, IdentifiedMember>;
}) {
  const t = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  // Grouped digits: `245037` beside `2550` in one column is a length to compare,
  // `245,037` beside `2,550` is a number to read.
  const tokenCount = new Intl.NumberFormat(locale);
  const meId = useAuthStore((state) => state.user?.id ?? null);
  const sortable = sort !== undefined && onSort !== undefined;
  const promptPreview = (run: AgentRun) =>
    run.preview && (run.eval_case?.graded ? t("grading", { input: run.preview }) : run.preview);

  const personLabel = (run: AgentRun) => {
    const chat = run.asked_in_chat;
    if (chat) {
      const description = t(chat.bot_name ? "askedInChatThrough" : "askedInChat", {
        platform: surfaceLabel(chat.platform, t),
        name: chat.name,
        hasHandle: chat.handle ? "yes" : "no",
        handle: chat.handle ?? "",
        bot: chat.bot_name ?? "",
      });
      return (
        <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs" title={description}>
          <SurfaceIcon surface={chat.platform} />
          <span className="max-w-[10rem] truncate">{chat.name}</span>
          <Badge variant="outline" className="shrink-0">
            {t("unverifiedSender")}
          </Badge>
        </span>
      );
    }
    if (run.initiated_by_publisher_fallback) {
      return <span className="text-muted-foreground text-xs">{t("anonymousRequester")}</span>;
    }
    const member = run.user_id === null ? undefined : membersById?.get(run.user_id);
    if (member === undefined) return <span className="text-muted-foreground text-xs">-</span>;
    return (
      <span className="flex items-center gap-2 text-xs whitespace-nowrap">
        <EntityAvatar
          seed={member.user_id}
          name={member.full_name || member.email}
          imageSrc={`/api/users/avatar/${member.user_id}`}
          hasImage={member.avatar_url !== null}
          className="h-5 w-5 shrink-0 text-[9px]"
          ariaHidden
        />
        <span className="max-w-[10rem] truncate" title={displayName(member)}>
          {displayName(member)}
        </span>
      </span>
    );
  };
  const callCells = useCallCells();
  const hasPeople =
    membersById !== undefined ||
    runs.some(
      (row) => !isRagCall(row) && (row.asked_in_chat || row.initiated_by_publisher_fallback),
    );

  /** The agent's face and name, or nothing when the reader cannot resolve it. */
  const agentLabel = (run: AgentRun) => {
    if (run.system_role === "channel_decision") {
      return <span className="truncate italic">{t("systemRoleChannelDecision")}</span>;
    }
    // Work a platform role did is named for the role, not for the starter agent it is
    // recorded under: that agent's instructions never ran (#2575).
    if (run.system_role === "daily_briefing" || run.system_role === "memory_maintenance") {
      return (
        <span className="truncate italic">
          {t(run.system_role === "daily_briefing" ? "systemRoleBriefing" : "systemRoleMaintenance")}
        </span>
      );
    }
    const agent = agentsById?.get(run.agent_id);
    if (agent === undefined) {
      // A platform agent - the judge, the assistant - is in no agent list.
      return run.origin ? (
        <span className="truncate" title={run.origin.agent_name}>
          {run.origin.agent_name}
        </span>
      ) : null;
    }
    return (
      <>
        <span aria-hidden>
          <AgentAvatar
            agentId={run.agent_id}
            slug={agent.slug}
            hasAvatar={agent.has_avatar ?? false}
            colorSlot={agent.avatar_color}
            size="sm"
            className="h-5 w-5"
          />
        </span>
        <span className="truncate" title={agent.name}>
          {agent.name}
        </span>
      </>
    );
  };

  const columns: Omit<Column<AgentRun>, "sortValue">[] = [
    {
      key: "status",
      header: t("status"),
      className: "sm:ps-5",
      cell: (run) => {
        const asked = promptPreview(run);
        const agent = agentLabel(run);
        return (
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <RunStatusBadge status={run.status} />
              <PartialBadge reason={run.partial_reason} status={run.status} />
              {/* The reason this list is worth reading top to bottom: an
                answer somebody said was wrong. A marker, not a count -
                the row links to the detail where the comment is read. */}
              {run.down_rated && (
                <ThumbsDown
                  role="img"
                  aria-label={t("ratedDown")}
                  className="text-destructive h-3.5 w-3.5 shrink-0"
                />
              )}
            </div>
            {run.parent_run_id !== null && (
              <Badge
                variant="outline"
                className="block w-fit"
                title={t("delegatedCostIsAlreadyIn")}
              >
                {/* The task id when there is one, because it is what makes
                  this row and a delegation panel in a transcript visibly
                  the same delegation rather than two things about the same
                  agent. It is withheld for an orphan, whose parent - and
                  whose transcript - has been deleted. */}
                {run.subagent_task_id === null
                  ? t("delegated")
                  : t("delegatedTask", { taskId: run.subagent_task_id })}
              </Badge>
            )}
            {(run.asked_in_chat || run.initiated_by_publisher_fallback) && (
              <span className="block min-w-0 sm:hidden">{personLabel(run)}</span>
            )}
            {/* The request is often the only way to distinguish one run from another. */}
            <div className="space-y-1 sm:hidden">
              {asked && (
                <p className="text-foreground line-clamp-2 text-sm wrap-anywhere" title={asked}>
                  {asked}
                </p>
              )}
              <span className="text-muted-foreground flex min-w-0 items-center gap-1.5 text-xs">
                <SurfaceIcon surface={run.surface} />
                <span className="truncate">{surfaceLabel(run.surface, t)}</span>
                <ModalityBadge modality={run.modality} />
              </span>
              {(agent || run.started_at !== null) && (
                <span className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs">
                  {agent && <span className="flex min-w-0 items-center gap-1.5">{agent}</span>}
                  {run.started_at !== null && (
                    <time dateTime={run.started_at} title={formatDateTime(run.started_at, locale)}>
                      {timeAgo(run.started_at, tTime, locale)}
                    </time>
                  )}
                </span>
              )}
            </div>
          </div>
        );
      },
    },
    ...(agentsById !== undefined || runs.some(isRagCall)
      ? ([
          {
            key: "agent",
            hideBelow: "sm",
            header: t("agentOrTask"),
            cell: (run) => {
              const label = agentLabel(run);
              if (label === null) {
                return <span className="text-muted-foreground text-xs">-</span>;
              }
              return (
                // One line: a two-word agent name wrapping made its row taller
                // than every row around it, and the list stopped reading as one.
                <span className="flex max-w-[12rem] items-center gap-2 text-xs whitespace-nowrap">
                  {label}
                </span>
              );
            },
          },
        ] as Column<AgentRun>[])
      : []),
    ...(hasPeople
      ? ([
          {
            key: "user",
            hideBelow: "sm",
            header: t("askedByColumn"),
            cell: personLabel,
          },
        ] as Column<AgentRun>[])
      : []),
    {
      key: "surface",
      hideBelow: "sm",
      header: t("surface"),
      // The mark and the name together: the mark is what makes a column of
      // fifty rows scannable, the name is what a screen reader hears. Under
      // them, what the run was asked - which is how a run is found again to
      // become a dataset case.
      cell: (run) => {
        const asked = promptPreview(run);
        return (
          <span className="text-muted-foreground block">
            <span className="flex items-center gap-1.5 whitespace-nowrap">
              <SurfaceIcon surface={run.surface} />
              {surfaceLabel(run.surface, t)}
              <ModalityBadge modality={run.modality} />
            </span>
            <RunSourceTag run={run} />
            {asked && (
              <span className="block max-w-56 truncate text-xs" title={asked}>
                {asked}
              </span>
            )}
          </span>
        );
      },
    },
    {
      key: "model",
      hideBelow: "sm",
      header: t("model"),
      // The vendor's mark beside the profile label, the way the Builder's
      // current-model row draws it - one presentation for a model everywhere.
      // The model alone, the vendor's mark saying whose it is; one line,
      // truncated, with the whole label in the title: a model name
      // wrapping over three lines makes every row in the list three rows tall,
      // and the list is narrow whenever the run detail is open beside it.
      cell: (run) => (
        <span className="flex items-center gap-1.5 text-xs">
          {run.provider !== null && (
            <ProviderIcon provider={run.provider} className="h-3.5 w-3.5 shrink-0" />
          )}
          <span className="max-w-[11rem] truncate" title={run.model_label ?? undefined}>
            {run.model_label === null ? "-" : modelShortName(run.model_label)}
          </span>
        </span>
      ),
    },
    {
      key: "tokens",
      hideBelow: "sm",
      header: t("tokens"),
      align: "right",
      sortable,
      cell: (run) => (
        <span className="font-mono text-xs">
          {tokenCount.format(run.input_tokens + run.output_tokens)}
        </span>
      ),
    },
    {
      key: "cost",
      header: t("cost"),
      align: "right",
      className: "max-sm:w-24 max-sm:align-top",
      sortable,
      // A call is one row (#54): its reconnects' runs are summed into it.
      cell: (run) => (
        <span className="font-mono text-xs wrap-anywhere sm:whitespace-nowrap">
          {formatMoney(run.voice_chain?.cost_usd ?? run.cost_usd, locale)}
          {run.cost_is_partial && (
            <span className="text-muted-foreground" title={t("modelRunHadNo")}>
              {" +"}
            </span>
          )}
        </span>
      ),
    },
    {
      key: "duration",
      hideBelow: "sm",
      header: t("took"),
      align: "right",
      sortable,
      // A still-running or parked run reads "-", the same absence the
      // duration sort places last in both directions - it has no
      // duration yet, which is a different fact from having been fast.
      cell: (run) =>
        run.voice_chain ? (
          <span className="text-muted-foreground font-mono text-xs whitespace-nowrap">
            {clock(run.voice_chain.seconds)}
            {run.voice_chain.connections > 1 && (
              <span className="block font-sans">
                {t("reconnected", { count: run.voice_chain.connections - 1 })}
              </span>
            )}
          </span>
        ) : (
          <span className="text-muted-foreground font-mono text-xs whitespace-nowrap">
            {formatRunDuration(run.started_at, run.ended_at, locale)}
          </span>
        ),
    },
    {
      key: "started_at",
      hideBelow: "sm",
      header: t("started"),
      sortable,
      // Relative on the row, absolute on hover: a feed is scanned as "how long
      // ago", and the instant is one hover away when a reader needs to line a
      // run up against a deploy or a bill.
      cell: (run) =>
        run.started_at === null ? (
          <span className="text-muted-foreground text-xs">-</span>
        ) : (
          <span
            className="text-muted-foreground text-xs whitespace-nowrap"
            title={formatDateTime(run.started_at, locale)}
          >
            {timeAgo(run.started_at, tTime, locale)}
          </span>
        ),
    },
    {
      key: "conversation",
      hideBelow: "sm",
      header: "",
      align: "right",
      className: "pr-5",
      // The chat behind the run, one click away (#765) - only when there is a
      // conversation to open, and only on the reader's own runs: the chat page
      // lists its owner's threads, so anybody else's link would land on an
      // empty sidebar dressed as the conversation.
      cell: (run) =>
        run.conversation_id !== null &&
        !run.initiated_by_publisher_fallback &&
        run.user_id !== null &&
        run.user_id === meId ? (
          <Link
            href={`${ROUTES.CHAT}?id=${run.conversation_id}`}
            aria-label={t("openTheChatBehind")}
            title={t("openTheChatBehind")}
            className="text-muted-foreground hover:text-foreground inline-flex"
            // The link leaves the page; without this a clickable row would
            // also open the run detail underneath the navigation.
            onClick={(event) => event.stopPropagation()}
          >
            <MessageSquare className="h-4 w-4" aria-hidden />
          </Link>
        ) : null,
    },
  ];

  const shown = columns
    .filter(
      (column) =>
        detailColumns === undefined ||
        !DETAIL_COLUMNS.has(column.key) ||
        detailColumns.some((key) => key === column.key),
    )
    .map((column): Column<ActivityRow> => ({
      ...column,
      cell: (row) => (isRagCall(row) ? callCells[column.key]?.(row) : column.cell(row)),
    }));

  return (
    <DataTable<ActivityRow>
      columns={shown}
      rows={[...runs]}
      getRowKey={(row) => row.id}
      sort={sort}
      // The keys the two sortable columns carry are exactly `RunSortKey`, so the
      // widening to `string` on the way through the primitive is undone here.
      onSort={onSort ? (next) => onSort({ by: next.by as RunSortKey, dir: next.dir }) : undefined}
      onRowClick={onOpen}
      isRowActive={openRunId == null ? undefined : (run) => run.id === openRunId}
      fillHeight={fillHeight}
      // Wide enough for every column from the small breakpoint up; a phone
      // shows two columns and needs no floor.
      className={cn(
        "rounded-none border-0 bg-transparent max-sm:[&_table]:table-fixed max-sm:[&_tbody_td]:py-3 max-sm:[&_tbody_td:last-child]:font-medium max-sm:[&_tbody_td:last-child]:tabular-nums",
        detailColumns === undefined && "sm:[&_table]:min-w-[46rem]",
      )}
    />
  );
}
