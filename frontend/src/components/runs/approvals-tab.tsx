"use client";

import type { ReactNode } from "react";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { CheckCircle2 } from "lucide-react";

import { DecidedApproval, PendingApproval } from "@/components/runs/approval-cards";
import { DecidedWorkflowApproval } from "@/components/runs/workflow-approvals-card";
import { ExportMenu } from "@/components/runs/export-menu";
import { ErrorState } from "@/components/states";
import { Button, ListCard, ListCardEmpty, ListCardFootRow, Pager, Skeleton } from "@/components/ui";
import {
  useApprovalHistory,
  useApprovals,
  useWorkflowApprovalHistory,
  useWorkflowApprovals,
} from "@/hooks";
import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { Perm } from "@/types/permissions";

/**
 * Every approval, one card: what is waiting on a person at the top, as
 * requests - who wants to do what, for whom, with what - and the record of
 * what was decided under it, as lines.
 *
 * A pending request keeps its arguments *open*: approving a tool name without
 * seeing what it will do is a rubber stamp, not approval. A decided line folds
 * them - the decision has been made, the arguments are the record's detail.
 * Deciding the last outstanding call also resumes the run (see `useApprovals`);
 * the buttons disable while any decision settles, so a double-click cannot
 * decide twice.
 *
 * Each opens the run it belongs to - the panel is where the surrounding
 * conversation is read, which is usually what an approver wants before saying
 * yes.
 *
 * The tool queue is only read for organization approval operators. A failed queue read says so rather
 * than drawing "nothing waiting" - the one sentence this table must not say
 * when it does not know.
 */
/** One server page of the queue - `GET /approvals`' own default. */
const APPROVALS_PAGE = 50;

/** When a request was made, as a number to sort on - none reads as the oldest. */
const askedAt = (createdAt: string | undefined): number => Date.parse(createdAt ?? "") || 0;

export function ApprovalsTab({
  period,
  onFocusRun,
  periodControl,
  includeToolApprovals = true,
}: {
  period: Period;
  onFocusRun: (runId: string | null) => void;
  /**
   * The page's window, drawn first among this tab's own filters: it narrows
   * the same table they do, so it sits with them rather than in a band above.
   */
  periodControl?: ReactNode;
  includeToolApprovals?: boolean;
}) {
  const t = useTranslations("pages.runs");
  const range = { from: periodStart(period), to: periodEnd(period) };
  // Which page of the queue. Not keyed on the window the way the history below
  // is: `/approvals` does not narrow the pending queue by date, so the page's
  // period selector does not redefine what is being paged.
  const [page, setPage] = useState(0);

  const toolQueue = useApprovals({
    skip: page * APPROVALS_PAGE,
    enabled: includeToolApprovals,
  });
  const approvals = includeToolApprovals ? toolQueue.approvals : [];
  const total = includeToolApprovals ? toolQueue.total : 0;
  const isLoading = includeToolApprovals && toolQueue.isLoading;
  const error = includeToolApprovals ? toolQueue.error : null;
  const { decide, refetch } = toolQueue;
  const toolHistory = useApprovalHistory(range, { enabled: includeToolApprovals });
  // The workflow steps' requests are drawn by the card above this table; this
  // tab only has to know that some wait (so it does not say nothing does) and
  // to keep the record of those decided, beside the tool calls' own.
  const stepQueue = useWorkflowApprovals();
  const stepHistory = useWorkflowApprovalHistory(range);
  // Newest first across both kinds, as each endpoint already returns them. The
  // two are paged separately, so the merge is cut back to one page: the newest
  // rows of what was fetched, and the footnote below says as much.
  const decided = [
    ...(includeToolApprovals ? toolHistory.approvals : []).map((approval) => ({
      kind: "tool" as const,
      approval,
    })),
    ...stepHistory.approvals.map((approval) => ({ kind: "step" as const, approval })),
  ]
    .sort((a, b) => askedAt(b.approval.created_at) - askedAt(a.approval.created_at))
    .slice(0, APPROVALS_PAGE);
  const history = {
    isLoading: (includeToolApprovals && toolHistory.isLoading) || stepHistory.isLoading,
    error: (includeToolApprovals ? toolHistory.error : null) ?? stepHistory.error,
    total: (includeToolApprovals ? toolHistory.total : 0) + stepHistory.total,
    shown: decided.length,
  };

  // A decision removes a row, so the last page can empty under the reader. Step
  // back rather than leaving them on a page that says nothing is waiting while
  // the badge says otherwise (the render-time adjustment pattern).
  const pageCount = Math.max(1, Math.ceil(total / APPROVALS_PAGE));
  const stepCountKnown = !stepQueue.isLoading && !stepQueue.error;
  const quiet =
    total === 0 &&
    stepCountKnown &&
    stepQueue.total === 0 &&
    decided.length === 0 &&
    !history.isLoading &&
    !history.error;
  if (page >= pageCount) setPage(pageCount - 1);
  if (
    !includeToolApprovals &&
    (stepQueue.total > 0 || stepQueue.error) &&
    decided.length === 0 &&
    !history.isLoading &&
    !history.error
  ) {
    // The workflow card already carries the requests or its retry action.
    return null;
  }

  return (
    <ListCard
      namedByPage
      framed
      fill
      title={t("approvalsTitle")}
      // An empty queue with no record says so once, in the body; a count of
      // "Nothing waiting" over "No approvals pending" said it twice.
      counted={
        isLoading || history.isLoading || stepQueue.isLoading
          ? null
          : quiet || !stepCountKnown || history.error
            ? undefined
            : t("approvalsCounted", { waiting: total + stepQueue.total, decided: history.total })
      }
      controls={periodControl}
      action={
        <ExportMenu
          permission={Perm.approvalsDecide}
          endpoint="/approvals/export"
          kind="approvals"
          // Every status the table shows, queue and record alike - absent, the
          // route exports the pending queue alone. Pairs, because the
          // parameter repeats.
          params={[
            ["status", "pending"],
            ["status", "approved"],
            ["status", "rejected"],
            ["status", "expired"],
          ]}
          rangeParams={{ from: "created_from", to: "created_to" }}
          range={range}
        />
      }
      contentClassName="p-0"
    >
      {error ? (
        <ErrorState
          title={t("queueCouldNotBeRead")}
          description={t("aParkedRunIsStill")}
          cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
          className="m-6"
        />
      ) : (
        <>
          {/* What is waiting first, as requests a person reads, then the record
              of what was answered, as lines - one card for both, because they
              are the same calls in two states. */}
          {isLoading ? (
            <div className="space-y-3 p-6">
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-24 w-full" />
            </div>
          ) : approvals.length === 0 ? (
            // Not while the card above has steps waiting on the same person:
            // "nothing waiting" under "waiting on you" contradicts itself. Nor
            // when that queue could not be read - then nobody knows. With a
            // record below, the count above already says nothing is waiting.
            quiet && (
              <ListCardEmpty
                icon={CheckCircle2}
                title={t("nothingWaiting")}
                description={t("agentsAreRunningWithout")}
              />
            )
          ) : (
            <section aria-label={t("waitingSection")}>
              <ul className="divide-y">
                {approvals.map((approval) => (
                  <PendingApproval
                    key={approval.id}
                    approval={approval}
                    deciding={decide.isPending}
                    onDecide={(approved, note) =>
                      decide.mutate({ id: approval.id, approved, note })
                    }
                    onOpenRun={() => onFocusRun(approval.run_id)}
                  />
                ))}
              </ul>
            </section>
          )}
          {decided.length > 0 && (
            <section aria-label={t("decidedSection")} className="border-t">
              <h3 className="text-muted-foreground px-6 pt-4 pb-1 text-xs font-medium">
                {t("decidedSection")}
              </h3>
              <ul className="divide-y">
                {decided.map((entry) =>
                  entry.kind === "tool" ? (
                    <DecidedApproval
                      key={entry.approval.id}
                      approval={entry.approval}
                      onOpenRun={() => onFocusRun(entry.approval.run_id)}
                    />
                  ) : (
                    <DecidedWorkflowApproval key={entry.approval.id} approval={entry.approval} />
                  ),
                )}
              </ul>
            </section>
          )}
          {/* The queue is server-paged. It used to be one page of fifty with a
              line explaining the gap, which left the newest request - the one an
              alert is about - unreachable until enough older calls were decided
              (#1336). The pager is the way to it, and the decide controls stay
              on the row where they belong. */}
          {total > APPROVALS_PAGE && (
            <ListCardFootRow>
              <Pager
                page={page}
                pageCount={pageCount}
                matched={approvals.length}
                total={total}
                onPage={setPage}
                counted={t("approvalCount", { count: total })}
              />
            </ListCardFootRow>
          )}
          {/* The record is one page of the same fifty, newest first - the
              counted line above reports the window's total, so without this
              the gap between "214 decided" and fifty rows goes unexplained. */}
          {history.total > history.shown && (
            <ListCardFootRow>
              <p className="text-muted-foreground text-xs" role="note">
                {t("showingTheNewestOf", {
                  shown: history.shown,
                  total: history.total,
                })}
              </p>
            </ListCardFootRow>
          )}
          {history.error != null && (
            <ListCardFootRow>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-muted-foreground text-sm" role="alert">
                  {t("decisionsCouldNotBeRead")}
                </p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  loading={
                    (includeToolApprovals && toolHistory.isFetching) || stepHistory.isFetching
                  }
                  onClick={() => {
                    if (includeToolApprovals && toolHistory.error) void toolHistory.refetch();
                    if (stepHistory.error) void stepHistory.refetch();
                  }}
                >
                  {t("tryAgain")}
                </Button>
              </div>
            </ListCardFootRow>
          )}
        </>
      )}
    </ListCard>
  );
}
