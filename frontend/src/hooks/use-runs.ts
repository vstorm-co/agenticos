"use client";

import { useTranslations } from "next-intl";
import { useEffect } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { ApiError, apiClient } from "@/lib/api-client";
import { readThrough } from "@/lib/offline/device-cache";
import { DASHBOARD_FRESHNESS } from "@/lib/query-freshness";
import { qk } from "@/lib/query-keys";
import type {
  AgentRun,
  AgentRunList,
  ApprovalList,
  CostSummary,
  ResumedRun,
  RunManifest,
  RunSource,
  RunStatus,
  RunTranscript,
  ToolApproval,
} from "@/types/runs";

/**
 * Run history for the organization, or for one agent.
 *
 * The two are different questions and take opposite arithmetic, which is why
 * `agentId` changes more than a filter. Without one this is the organization's
 * history and delegated rows are excluded, so the count agrees with a bill that
 * charges a parent's run once. With one it is what *that agent* did, and its
 * delegated rows are the only record of that - an agent which only ever runs as
 * somebody's delegate would otherwise show an empty history beside a spend
 * figure of forty dollars.
 *
 * One run's delegations are asked for by parent, with `useDelegatedRuns`.
 *
 * `startedFrom` windows both the rows and `total`. It exists because a count with
 * no window reads *all time* while a spend figure beside it reads one calendar
 * month, so an organization three years old showed "8,412 runs" next to "$31.20"
 * and the obvious reading of the pair was wrong by three years (#198). Any figure
 * drawn next to money passes one.
 *
 * `orderBy`/`descending` are how the Took column sorts - computed in SQL over
 * the whole narrowed set, because sorting one page of twenty-five sorts the
 * wrong set. Only a departure from the feed is put on the wire: the default
 * order is the server's, so an unfiltered call stays bodyless and keeps the
 * same cache entry it always had.
 */
export function useRuns(
  agentId?: string,
  options?: {
    enabled?: boolean;
    /**
     * Poll while something is expected to appear - a trigger's fire dispatched
     * after its request committed, so for a moment there is no row for it.
     */
    refetchIntervalMs?: number;
    refetchInBackground?: boolean;
    startedFrom?: string;
    startedTo?: string;
    orderBy?: "started_at" | "duration" | "cost" | "tokens";
    descending?: boolean;
    rated?: "down" | "up";
    /** Narrows to these statuses - `failed,budget_exceeded` is "the problems". */
    statuses?: RunStatus[];
    /** `true` adds the partial answers to the statuses, or lists them alone; `false` leaves them out. */
    partial?: boolean;
    surface?: string;
    /** Conversations, an agent answering evals, or a platform agent's own work. */
    source?: RunSource;
    /**
     * `false` leaves out what the platform does on its own to look after people,
     * where the question is what an agent is doing. A run waiting for a decision
     * is listed either way.
     */
    includeBackground?: boolean;
    /** Voice calls or text runs (#54); a call is one row, however often it reconnected. */
    modality?: "text" | "voice";
    /** The model as the run recorded it - the dashboard's bars count these. */
    modelLabel?: string;
    /** Who the run ran as. */
    userId?: string;
    /** Narrow to one conversation, or to a routine across its execution chats. */
    conversationId?: string;
    triggerId?: string;
    /** The frozen spec the run executed - "did v4 behave better than v3", as rows. */
    agentVersionId?: string;
    /** Only test runs from the Builder's panel (true), only the rest (false) (#2074). */
    isTest?: boolean;
    /** Rows to skip - the pager's, always a multiple of the page size. */
    skip?: number;
  },
) {
  const {
    startedFrom,
    startedTo,
    orderBy,
    descending,
    rated,
    statuses,
    partial,
    surface,
    source,
    includeBackground,
    modality,
    modelLabel,
    userId,
    conversationId,
    triggerId,
    agentVersionId,
    isTest,
    skip,
  } = options ?? {};
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.runs.list({
      agentId,
      startedFrom,
      startedTo,
      orderBy,
      descending,
      rated,
      statuses,
      partial,
      surface,
      source,
      includeBackground,
      modality,
      modelLabel,
      userId,
      conversationId,
      triggerId,
      agentVersionId,
      isTest,
      skip,
    }),
    queryFn: () => {
      const params: Record<string, string> = {};
      if (agentId) {
        params.agent_id = agentId;
        params.include_delegations = "true";
      }
      if (startedFrom) params.started_from = startedFrom;
      if (startedTo) params.started_to = startedTo;
      if (orderBy && orderBy !== "started_at") params.order_by = orderBy;
      if (descending === false) params.descending = "false";
      // The highest-signal queue on this page: the runs somebody said were
      // wrong. A run matches if anybody rated a message it produced that way.
      if (rated) params.rated = rated;
      if (isTest !== undefined) params.test = String(isTest);
      if (statuses && statuses.length > 0) params.status = statuses.join(",");
      if (partial !== undefined) params.partial = String(partial);
      if (surface) params.surface = surface;
      if (source) params.source = source;
      if (includeBackground === false) params.include_background = "false";
      if (modality) params.modality = modality;
      if (modelLabel) params.model_label = modelLabel;
      if (userId) params.user_id = userId;
      if (conversationId) params.conversation_id = conversationId;
      if (triggerId) params.trigger_id = triggerId;
      if (agentVersionId) params.agent_version_id = agentVersionId;
      if (skip) params.skip = String(skip);
      return apiClient.get<AgentRunList>(
        "/runs",
        Object.keys(params).length > 0 ? { params } : undefined,
      );
    },
    enabled: options?.enabled ?? true,
    refetchInterval: options?.refetchIntervalMs ?? false,
    refetchIntervalInBackground: options?.refetchInBackground ?? false,
    // The RUNS figure and the Run history tab are left open while an agent runs
    // and read back on return, so they carry the dashboard's freshness like the
    // spend figure beside them; on the app-wide five-minute cache the list only
    // moves on a full page reload.
    ...DASHBOARD_FRESHNESS,
  });
  return { runs: data?.items ?? [], total: data?.total ?? 0, isLoading, error, refetch };
}

/**
 * One run, by id - where a link from somewhere else lands.
 *
 * Fetched on its own rather than found in the list, because the run being asked
 * about is usually a delegated one and the list deliberately does not contain
 * those. `error` is returned because a run that is gone and a run the caller may
 * not read are the same absence, and only one of them is the reader's problem.
 */
export function useRun(runId: string) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.runs.detail(runId),
    queryFn: () => apiClient.get<AgentRun>(`/runs/${runId}`),
    // Hold the run being read while the next one is in flight. Stepping through
    // a conversation is a new query key per run, so without this every arrow
    // press drops the whole detail to a skeleton and rebuilds it - the page
    // blanks, reflows and comes back, on a surface whose entire purpose is
    // reading several runs in a row. The caller can tell what it is holding:
    // `data.id` is the run this answer is about, not the one asked for.
    placeholderData: keepPreviousData,
  });
  return { run: data, isLoading, error, refetch };
}

/**
 * Warm the neighbours of the run being read, so an arrow press is a cache hit.
 *
 * Both queries the detail view makes, for both directions, at the moment the
 * reader arrives - which is the moment they are least likely to be waiting on
 * anything. Stepping then renders from cache with no request in flight at all,
 * where holding the previous answer only hides a wait that still happens.
 *
 * `staleTime` is what makes it worth doing: prefetched with the app-wide
 * default of five minutes, the step reuses the row rather than re-asking for it
 * the moment it is rendered.
 */
export function usePrefetchRuns(runIds: (string | null | undefined)[]) {
  const queryClient = useQueryClient();
  const ids = runIds.filter((id): id is string => typeof id === "string");
  const key = ids.join(",");
  useEffect(() => {
    for (const id of key === "" ? [] : key.split(",")) {
      void queryClient.prefetchQuery({
        queryKey: qk.runs.detail(id),
        queryFn: () => apiClient.get<AgentRun>(`/runs/${id}`),
      });
      void queryClient.prefetchQuery({
        queryKey: qk.runs.transcript(id, "conversation"),
        queryFn: () =>
          apiClient.get<RunTranscript>(`/runs/${id}/transcript`, {
            params: { scope: "conversation" },
          }),
      });
    }
  }, [key, queryClient]);
}

/** What one transcript request answers, which is the server's own page size. */
export const TRANSCRIPT_PAGE = 100;

/**
 * A run's transcript - the turns it produced, with the ratings people gave.
 *
 * The run-detail surface reads it to show the answers rated down and the
 * comments left with them, which is where the dashboard's "quality fell four
 * points" becomes the eleven conversations that did it. `error` is returned so
 * the surface can tell a run with nothing rated down from a request that failed:
 * every page here renders its empty state on a failed query, and those two must
 * not be the same pixels.
 */
export function useRunTranscript(
  runId: string,
  scope: "run" | "conversation" = "run",
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
    tail?: boolean;
    /**
     * An explicit window into a long log, in pages of a hundred from the oldest.
     *
     * For a reader stepping back through a trigger's fires: `tail` answers the
     * newest page and nothing else could reach the ones before it, so a run-log
     * past a hundred turns had its history sealed off.
     */
    page?: number;
  },
) {
  // `tail` reads the *newest* page: the endpoint orders oldest-first and answers
  // its first hundred, so a long-lived thread - a trigger's run-log after ~50
  // fires - would otherwise show only its oldest history and never the run just
  // fired. The first request learns the total; when more pages exist, a second
  // asks for the last one. Keyed separately from the plain read, because the two
  // are different answers over the same id.
  const tail = options?.tail ?? false;
  const page = options?.page;
  const { data, isLoading, error } = useQuery({
    queryKey:
      page !== undefined
        ? [...qk.runs.transcript(runId, scope), "page", page]
        : tail
          ? [...qk.runs.transcript(runId, scope), "tail"]
          : qk.runs.transcript(runId, scope),
    queryFn: async () => {
      // An asked-for page needs no discovery request: the caller learned the
      // total from a previous answer, which is where its page number came from.
      if (page !== undefined) {
        return apiClient.get<RunTranscript>(`/runs/${runId}/transcript`, {
          params: { scope, skip: String(page * TRANSCRIPT_PAGE) },
        });
      }
      const first = await apiClient.get<RunTranscript>(
        `/runs/${runId}/transcript`,
        scope === "run" ? undefined : { params: { scope } },
      );
      if (!tail || first.total <= first.items.length) return first;
      return apiClient.get<RunTranscript>(`/runs/${runId}/transcript`, {
        params: { scope, skip: String(Math.max(0, first.total - TRANSCRIPT_PAGE)) },
      });
    },
    // A trigger's run-log opens on `last_run_id`, which is null until the first
    // fire - there is nothing to read until then, so the caller opts out.
    enabled: options?.enabled ?? true,
    // Set while a fire is in flight, so the just-appended reply is picked up
    // without a reload; left off otherwise, a transcript being an immutable record.
    refetchInterval: options?.refetchInterval ?? false,
    // Held across a step for the reason `useRun` holds its row, and it matters
    // more here: read `scope=conversation`, two runs of one thread answer with
    // the *same* turns, so dropping the timeline to a skeleton between them
    // rebuilds a list that was already correct. `data.run_id` says which run
    // the answer being held is anchored on.
    placeholderData: keepPreviousData,
  });
  return { transcript: data, isLoading, error };
}

/**
 * What one run handed its model - the prompt, the tools, the request waterfall.
 *
 * `error` is returned and it carries a meaning: the endpoint answers 404 for a
 * run that recorded nothing, which is a fact about that run - it never reached a
 * model, or it ran before this was recorded - and not a failed request. A
 * surface that drew both as an empty panel would say the agent was given no
 * prompt and no tools, which is a claim about the agent.
 *
 * Never refetched on its own: a manifest is written once when the run ends and
 * cannot change afterwards, so the app-wide cache is exactly right for it.
 */
class PendingRunManifest extends Error {}

export function useRunManifest(runId: string, options?: { enabled?: boolean }) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.runs.manifest(runId),
    queryFn: async () => {
      try {
        return await apiClient.get<RunManifest>(`/runs/${runId}/manifest`);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          const run = await apiClient.get<AgentRun>(`/runs/${runId}`);
          if (run.status === "running") throw new PendingRunManifest();
          // Settlement may have committed between the missing record and the
          // status read. Close that race with one fresh read, even for old runs.
          return await apiClient.get<RunManifest>(`/runs/${runId}/manifest`);
        }
        throw error;
      }
    },
    enabled: options?.enabled ?? true,
    // An active run has no record until settlement. Only that state is polled;
    // a terminal run's 404 and authorization/network errors remain final.
    retry: (_count, error) => error instanceof PendingRunManifest,
    retryDelay: 2000,
  });
  return { manifest: data, isLoading, error };
}

/** What one run delegated - the rows the top-level list leaves out. */
export function useDelegatedRuns(parentRunId: string) {
  const { data, isLoading } = useQuery({
    queryKey: qk.runs.delegations(parentRunId),
    queryFn: () => apiClient.get<AgentRunList>("/runs", { params: { parent_run_id: parentRunId } }),
  });
  return { runs: data?.items ?? [], total: data?.total ?? 0, isLoading };
}

/**
 * The approval queue.
 *
 * Polled rather than pushed: a parked run is waiting on a person who may not
 * have the page open, and a thirty-second refresh is enough for a queue whose
 * items are minutes old.
 *
 * `enabled` is how a caller without `approvals:decide` opts out, and it is not a
 * cosmetic choice: reading the queue takes the same permission as deciding one,
 * so a refused caller would answer 403 every thirty seconds for as long as the
 * page stayed open. It matters more that an empty list is then unambiguous -
 * with the query disabled there is no `[]` from a refusal for the queue to draw
 * as "nothing waiting".
 */
export function useApprovals(options?: {
  enabled?: boolean;
  skip?: number;
  /**
   * Keep polling while the page is hidden. The desktop app's console window
   * closes to the tray hidden, and it still has to see a new approval to raise
   * its notification.
   */
  refetchInBackground?: boolean;
}) {
  // The queue is server-paged. It used to ask for no page at all and take the
  // route's default fifty, so with fifty or more waiting, the request an alert
  // was about was the one row its reader could not reach - the alert addresses
  // the tab and not the approval, deliberately, because the decide controls are
  // on the row (#1336).
  const skip = options?.skip ?? 0;
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.runs.approvals(skip),
    queryFn: () => {
      const ask = () =>
        apiClient.get<ApprovalList>("/approvals", { params: { skip: String(skip) } });
      // The first page is what the apps keep to read offline (#2097).
      return skip === 0 ? readThrough("approvals", ask) : ask();
    },
    networkMode: "offlineFirst",
    refetchInterval: 30_000,
    refetchIntervalInBackground: options?.refetchInBackground ?? false,
    enabled: options?.enabled ?? true,
    // The previous page stays on screen while the next loads. Not only to avoid
    // a flash of empty table: `total` is what the pager counts, and a page
    // change that dropped it to zero made the tab decide the current page no
    // longer exists and snap back to the first.
    placeholderData: keepPreviousData,
  });

  const decide = useDecideApproval();
  return {
    approvals: data?.items ?? [],
    total: data?.total ?? 0,
    isLoading,
    error,
    decide,
    refetch,
  };
}

/** Review a single link against the live pending queue, independent of the visible page. */
export function useLinkedApproval(runId: string, id: string) {
  return useQuery({
    queryKey: qk.runs.linkedApproval(runId, id),
    queryFn: async ({ signal }): Promise<ToolApproval | null> => {
      let skip = 0;
      for (;;) {
        const page = await apiClient.get<ApprovalList>("/approvals", {
          params: { run_id: runId, skip: String(skip) },
          signal,
        });
        const match = page.items.find(
          (item) => item.id === id && item.run_id === runId && item.status === "pending",
        );
        if (match) return match;
        skip += page.items.length;
        if (!page.items.length || skip >= page.total) return null;
      }
    },
    refetchOnMount: "always",
    refetchInterval: 15_000,
    retry: false,
    networkMode: "always",
  });
}

/**
 * The calls the given runs are parked on: a workflow run's waiting agent steps (#3938).
 *
 * Without `approvals:decide` the server answers only the reader's own platform
 * calls, so an empty list here means nothing this reader may decide.
 */
export function useParkedCalls(runIds: readonly string[]) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.runs.approvalsOf(runIds),
    queryFn: () => parkedCallsOf(runIds),
    enabled: runIds.length > 0,
    refetchInterval: 15_000,
  });
  return {
    // A forced refetch ignores `enabled`; with no run named the queue is unfiltered.
    approvals: runIds.length > 0 ? (data ?? []) : [],
    isLoading: runIds.length > 0 && isLoading,
    error,
    refetch,
  };
}

/** `GET /approvals` takes at most this many `run_id` filters in one request. */
const RUN_FILTER_LIMIT = 50;

/** The pending calls the runs parked on, asked for in batches the API accepts. */
async function parkedCallsOf(runIds: readonly string[]): Promise<ToolApproval[]> {
  if (runIds.length === 0) return [];
  const batches: string[][] = [];
  for (let start = 0; start < runIds.length; start += RUN_FILTER_LIMIT) {
    batches.push(runIds.slice(start, start + RUN_FILTER_LIMIT));
  }
  const pages = await Promise.all(
    batches.map((batch) =>
      apiClient.get<ApprovalList>("/approvals", {
        params: batch.map((id): [string, string] => ["run_id", id]),
      }),
    ),
  );
  return pages.flatMap((page) => page.items);
}

/**
 * Decide a parked tool call.
 *
 * `resumesRun: false` is for a run something else continues - a workflow's agent
 * step wakes on the decision by itself, and refuses a resume from the client.
 */
export function useDecideApproval({ resumesRun = true }: { resumesRun?: boolean } = {}) {
  const t = useTranslations("pages.runs");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const resume = useResumeRun({ ignoreStillParked: true });
  return useMutation({
    mutationFn: ({ id, approved, note }: { id: string; approved: boolean; note?: string }) =>
      apiClient.post<ToolApproval>(`/approvals/${id}`, { approved, note }),
    onSuccess: async (approval) => {
      // The invalidation refetches the queue, so the read below is fresh.
      await queryClient.invalidateQueries({ queryKey: qk.runs.all() });
      const approved = approval.status === "approved";
      if (approval.mcp_app_tool_call_id) {
        toast.success(t(approved ? "decisionApproved" : "decisionRejected"));
        return;
      }
      if (approval.continues_in_chat) {
        // The server continues a chat run itself once its last call is decided;
        // a resume from here would answer the chat twice.
        toast.success(t(approved ? "decisionApprovedInChat" : "decisionRejectedInChat"));
        return;
      }
      if (!resumesRun) return;
      // A cached page can still include a just-decided row, or omit a pending
      // row on another page. Let the server check the full run after every
      // decision; its still-pending refusal is expected and does not run a model.
      resume.mutate(approval.run_id);
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
}

/**
 * The resume refusal that means another call on the run still awaits a decision.
 *
 * `POST /runs/{id}/resume` answers it as a 400 whose details name the pending
 * approval ids - the only resume refusal carrying `pending`, which keeps a spec
 * that can no longer be built, or a run that is not parked at all, toasting
 * like any other failure.
 */
function stillAwaitingDecision(error: unknown): boolean {
  return error instanceof ApiError && error.status === 400 && Array.isArray(error.details?.pending);
}

/**
 * The resume refusal that means the run is already past its park.
 *
 * On a chat run the server continues the run itself, so a resume can arrive
 * after the run has moved on. It then loses the race and is refused with the run
 * `running` or `completed`. Any other status (stopped, failed, expired) is news
 * worth a toast.
 */
function alreadyContinuing(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === 400 &&
    (error.details?.status === "running" || error.details?.status === "completed")
  );
}

/**
 * Continue a run whose parked tool calls have all been decided.
 *
 * A decision is a click; continuing the run executes an agent - the backend
 * keeps the two apart on purpose, and the chat's approval dialog has always
 * called both. The approvals queue did not, which is how a run approved from
 * the Activity page stayed `awaiting_approval` forever: approved, undisputed,
 * and never picked back up.
 *
 * `ignoreStillParked` is for the queue's automatic resume after a decision. The
 * "anything still pending?" check it makes first reads one cached page of
 * fifty, so a run whose other parked call sits past those fifty reads as clear
 * and the resume is attempted anyway; the backend's still-parked refusal is
 * that check's answer arriving late, not news for the person who just decided.
 * Every other failure still toasts, and a resume somebody clicked never passes
 * this flag.
 *
 * `continuesInChat` marks a run the server continues in its chat. The button
 * then is a manual retry: its answer also goes to the chat, and losing the race
 * to the server's own continuation is not an error.
 */
export function useResumeRun(options?: { ignoreStillParked?: boolean; continuesInChat?: boolean }) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("pages.runs");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => apiClient.post<ResumedRun>(`/runs/${runId}/resume`),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: qk.runs.all() });
      toast.success(t(options?.continuesInChat ? "runResumedInChat" : "runResumed"));
    },
    onError: async (error, runId) => {
      if (options?.continuesInChat) {
        if (alreadyContinuing(error)) {
          await queryClient.invalidateQueries({ queryKey: qk.runs.all() });
          toast.info(t("alreadyContinuing"));
          return;
        }
        if (
          stillAwaitingDecision(error) ||
          (error instanceof ApiError &&
            error.status === 400 &&
            error.details?.status === "awaiting_answer")
        ) {
          try {
            const current = await apiClient.get<AgentRun>(`/runs/${runId}`);
            queryClient.setQueryData(qk.runs.detail(runId), current);
            await queryClient.invalidateQueries({ queryKey: qk.runs.all() });
            if (
              current.continues_in_chat &&
              ["running", "completed", "awaiting_approval", "awaiting_answer"].includes(
                current.status,
              )
            ) {
              toast.info(t("alreadyContinuing"));
              return;
            }
          } catch {
            // A failed refresh must not hide the original resume failure.
          }
        }
      }
      if (options?.ignoreStillParked && stillAwaitingDecision(error)) return;
      toast.error(getErrorMessage(error, tErrors, t("resumeFailed")));
    },
  });
}

/**
 * The record of decided approvals over a window - the queue's counterpart.
 *
 * Newest first, because a record is read backwards from now, where the queue
 * drains oldest-first. Its own query and key: a decision must refresh the
 * queue at once, while the record only moves with the window.
 */
export function useApprovalHistory(
  range: { from: string; to: string },
  options?: { enabled?: boolean },
) {
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: qk.runs.approvalHistory(range.from, range.to),
    queryFn: () =>
      apiClient.get<ApprovalList>("/approvals", {
        // Pairs, because `status` repeats - everything except the queue.
        params: [
          ["status", "approved"],
          ["status", "rejected"],
          ["status", "expired"],
          ["created_from", range.from],
          ["created_to", range.to],
          ["oldest_first", "false"],
        ],
      }),
    enabled: options?.enabled ?? true,
  });
  return {
    approvals: data?.items ?? [],
    total: data?.total ?? 0,
    isLoading,
    isFetching,
    error,
    refetch,
  };
}

/**
 * Spend and its breakdowns, over a rolling window or an explicit one.
 *
 * The two window shapes are `GET /spend`'s own: a number of days for the
 * callers that only ever want "the last month or so" (the dashboard widgets,
 * the spending-limit control), an explicit `from`/`to` for the Activity page,
 * whose picker can name a range no rolling count reaches. `month_to_date_usd`
 * ignores the window either way - it is the invoice-reconciliation figure.
 *
 * Carries the dashboard's freshness even though the runs page and the
 * organization's spending-limit control read it too: a spend figure is the
 * last number anybody wants served from a five-minute cache, and refetching
 * it when a tab regains focus is right on all three surfaces.
 *
 * `error` is returned because the tab reading it must be able to tell a failed
 * request from a month with no spend in it. Drawn from `data` alone the two are
 * the same "nothing spent yet", and on a page about money the wrong one of those
 * is the reassuring one.
 *
 * `enabled` is how a caller without `runs:view` opts out, the same bargain
 * `useApprovals` strikes: the route refuses that caller, so asking is a 403
 * whose empty rendering would read as nothing spent.
 */
export function useSpend(
  range: number | { from: string; to: string } = 30,
  options?: { enabled?: boolean },
) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.runs.spend(range),
    queryFn: () =>
      readThrough(`spend:${typeof range === "number" ? range : `${range.from}..${range.to}`}`, () =>
        apiClient.get<CostSummary>("/spend", {
          params:
            typeof range === "number"
              ? { days: String(range) }
              : { from: range.from, to: range.to },
        }),
      ),
    enabled: options?.enabled ?? true,
    ...DASHBOARD_FRESHNESS,
  });
  return { spend: data, isLoading, error, refetch };
}
