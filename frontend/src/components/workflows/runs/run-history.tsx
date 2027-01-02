"use client";

import { useMoney } from "@/components/providers/currency-provider";

import Link from "next/link";
import { useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useLocale, useTranslations } from "next-intl";

import { EmptyState, ErrorState } from "@/components/states";
import { Column, DataTable, ListCard, PaginationBar } from "@/components/ui";
import { useNodeCatalog, useRunHistory, useUrlState, useWorkflows } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { cn, formatDateTime, formatRunDuration } from "@/lib/utils";
import { RUN_HISTORY_PAGE } from "@/lib/workflows/runs-api";
import type { WorkflowRunRead, WorkflowRunStatus } from "@/lib/workflows/types";

import { CancelRunButton } from "./cancel-run-button";
import { RunIdentity, RunSource, shortRunId } from "./run-reference";
import { WorkflowRunStatusBadge, RUN_DOT } from "./run-status";

const NARROW_CELL = "@max-md/table:w-1/2 @max-md/table:py-2";
const STATUSES = Object.keys(RUN_DOT) as WorkflowRunStatus[];
/** A run's version: a test of the whole draft, a test of one step, or the published one. */
const MODES = ["test", "step", "real"] as const;
const MODE_LABEL = { test: "runModeTest", step: "runModeStep", real: "runModeReal" } as const;
const MODE_QUERY: Record<string, { mode: "real" | "test"; stepTest?: boolean }> = {
  test: { mode: "test", stepTest: false },
  step: { mode: "test", stepTest: true },
  real: { mode: "real" },
};
const TRIGGERS = [
  "api",
  "websocket",
  "webhook",
  "chat",
  "schedule",
  "table_created",
  "table_updated",
  "table_deleted",
  "workflow_call",
  "workflow_failed",
  "agent",
  "form",
  "channel_message",
  "github",
  "gmail",
  "outlook",
  "app",
] as const;
const HOUR_MS = 3_600_000;
/** How far back each "started within" choice reaches. */
const SINCE_MS: Record<string, number> = {
  "1h": HOUR_MS,
  "24h": 24 * HOUR_MS,
  "7d": 7 * 24 * HOUR_MS,
  "30d": 30 * 24 * HOUR_MS,
};

/**
 * A run history: newest first, a page at a time, narrowed by state, by draft,
 * step test or published version, by what started it and by how recently -
 * every filter applied on the server, and each kept in the address so a
 * filtered list can be linked. One workflow's
 * runs, or with no `workflowId` every workflow's the caller may see, each row
 * naming its workflow. A row opens the run.
 */
export function RunHistory({ workflowId }: { workflowId?: string }) {
  const t = useTranslations("pages.workflows");
  const locale = useLocale();
  const money = useMoney();
  const tc = useTranslations("common");
  const router = useRouter();
  const [status, setStatus] = useUrlState("status");
  const [mode, setMode] = useUrlState("mode");
  const [trigger, setTrigger] = useUrlState("trigger");
  const [since, setSince] = useUrlState("since");
  // What "the last 24 hours" counts back from: the page's opening, or the moment
  // the choice was made - not each render, which would make every poll a new query.
  const [anchor, setAnchor] = useState(() => Date.now());
  const reach = since === null ? undefined : SINCE_MS[since];
  const [pageParam, setPage] = useUrlState("page");
  const page = Math.max(0, Number(pageParam ?? "0") || 0);
  const version = mode === null ? undefined : MODE_QUERY[mode];
  const { runs, total, isLoading, isPlaceholderData, error, refetch } = useRunHistory({
    workflowId,
    status: (status ?? undefined) as WorkflowRunStatus | undefined,
    ...version,
    triggeredBy: trigger ?? undefined,
    createdAfter: reach === undefined ? undefined : new Date(anchor - reach).toISOString(),
    page,
  });
  const { workflows } = useWorkflows({ enabled: workflowId === undefined });
  const names = new Map(workflows.map((workflow) => [workflow.id, workflow.name]));
  const { nodes } = useNodeCatalog();

  const modeLabel = (run: WorkflowRunRead) => {
    const step = run.tested_step;
    if (step) {
      // An unnamed step reads as what it is - "Map fields" - not as its id.
      const name =
        step.label?.trim() ||
        nodes.find((definition) => definition.id === step.definition_id)?.name ||
        null;
      if (step.continued)
        return name === null ? t("runModeContinued") : t("runModeContinuedNamed", { step: name });
      return name === null ? t("runModeStep") : t("runModeStepNamed", { step: name });
    }
    return run.mode === "test" ? t("runModeTest") : t("runModeReal");
  };

  /** A filter changed: back to the first page, which is where its results start. */
  const narrow =
    (set: (value: string | null) => void) =>
    ([value]: string[]) => {
      set(value ?? null);
      setPage(null);
    };

  const columns: Column<WorkflowRunRead>[] = [
    ...(workflowId === undefined
      ? [
          {
            key: "workflow",
            kind: "text" as const,
            header: t("runColumns.workflow"),
            className: NARROW_CELL,
            cell: (run: WorkflowRunRead) => names.get(run.workflow_id) ?? "—",
          },
        ]
      : []),
    {
      key: "id",
      kind: "text",
      header: t("runColumns.id"),
      className: NARROW_CELL,
      cell: (run) => <RunIdentity runId={run.id} workflowId={run.workflow_id} />,
    },
    {
      key: "status",
      kind: "status",
      filter: {
        options: STATUSES.map((value) => ({
          value,
          label: t(`runStatus.${value}`),
          icon: (
            <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", RUN_DOT[value])} />
          ),
        })),
        value: status === null ? [] : [status],
        onChange: narrow(setStatus),
      },
      header: t("runColumns.status"),
      className: NARROW_CELL,
      cell: (run) => (
        <span className="inline-flex items-center gap-2">
          <WorkflowRunStatusBadge status={run.status} />
          {run.retry_of_run_id !== null && (
            <span className="text-muted-foreground text-xs">{t("runRetryMark")}</span>
          )}
        </span>
      ),
    },
    {
      key: "mode",
      kind: "choice",
      filter: {
        options: MODES.map((value) => ({ value, label: t(MODE_LABEL[value]) })),
        value: version === undefined || mode === null ? [] : [mode],
        onChange: narrow(setMode),
      },
      header: t("runColumns.mode"),
      className: NARROW_CELL,
      cell: modeLabel,
    },
    {
      key: "trigger",
      kind: "choice",
      filter: {
        options: TRIGGERS.map((value) => ({ value, label: t(`trigger.${value}`) })),
        value: trigger === null ? [] : [trigger],
        onChange: narrow(setTrigger),
      },
      header: t("runColumns.trigger"),
      className: "@max-md/table:order-last @max-md/table:w-full @max-md/table:py-2",
      cell: (run) => <RunSource run={run} />,
    },
    {
      key: "started",
      kind: "date",
      filter: {
        options: Object.keys(SINCE_MS).map((value) => ({ value, label: t(`runSince.${value}`) })),
        value: reach === undefined || since === null ? [] : [since],
        onChange: (value) => {
          setAnchor(Date.now());
          narrow(setSince)(value);
        },
      },
      header: t("runColumns.started"),
      className: `${NARROW_CELL} @md/table:whitespace-nowrap`,
      cell: (run) => (run.started_at ? formatDateTime(run.started_at, locale) : "—"),
    },
    {
      key: "duration",
      kind: "duration",
      header: t("runColumns.duration"),
      className: "whitespace-nowrap @max-md/table:hidden",
      cell: (run) => formatRunDuration(run.started_at, run.ended_at, locale),
      hideBelow: "sm",
    },
    {
      key: "cost",
      kind: "number",
      header: t("runColumns.cost"),
      className: "@max-md/table:hidden",
      align: "right",
      cell: (run) => money.runCost(run.spent_cost, run.cost_is_partial, locale),
      hideBelow: "md",
    },
    {
      key: "actions",
      header: null,
      align: "right",
      // Rows kept on screen while another filter or page loads belong to the
      // previous selection: no cancelling from them until the new rows arrive.
      cell: (run) => (isPlaceholderData ? null : <CancelRunButton run={run} />),
    },
  ];

  const filtered =
    status !== null || version !== undefined || trigger !== null || reach !== undefined;
  return (
    <ListCard
      fill
      aria-label={t("runsTitle")}
      namedByPage
      title={t("runsTitle")}
      // No runs and no filter: the empty state says so without a filter button over it.
      empty={!isLoading && !error && total === 0 && !filtered}
      data-tour={workflowId === undefined ? "workflows-runs" : "workflow-run-history"}
    >
      <DataTable
        fillHeight
        phoneRow={(run) => (
          <div
            className={
              workflowId === undefined
                ? "border-b py-2"
                : "bg-card border-border mb-3 rounded-2xl border px-4 py-3"
            }
          >
            <Link
              href={ROUTES.WORKFLOW_RUN_DETAIL(run.workflow_id, run.id)}
              prefetch={false}
              className="active:bg-accent/60 flex min-h-11 items-center gap-2 rounded-lg"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">
                  {workflowId === undefined
                    ? (names.get(run.workflow_id) ?? t("runTitle", { id: shortRunId(run.id) }))
                    : run.started_at
                      ? formatDateTime(run.started_at, locale)
                      : t("runTitle", { id: shortRunId(run.id) })}
                </span>
                <span className="text-muted-foreground block text-xs wrap-anywhere">
                  {modeLabel(run)}
                  {workflowId === undefined ? (
                    run.started_at && <> · {formatDateTime(run.started_at, locale)}</>
                  ) : (
                    <>
                      {" "}
                      · {formatRunDuration(run.started_at, run.ended_at, locale)} ·{" "}
                      {money.runCost(run.spent_cost, run.cost_is_partial, locale)}
                    </>
                  )}
                </span>
              </span>
              <WorkflowRunStatusBadge status={run.status} />
            </Link>
            <div className="text-muted-foreground flex flex-wrap items-center gap-x-2 text-xs">
              <RunIdentity runId={run.id} workflowId={run.workflow_id} />
              {run.retry_of_run_id !== null && <span>{t("runRetryMark")}</span>}
              <span className="min-w-0 wrap-anywhere">
                <RunSource run={run} />
              </span>
            </div>
          </div>
        )}
        // A phone gave five columns a third of their width each and cut the
        // start time mid-date; stacked, each run is a labelled block.
        stackOnNarrow
        columns={columns}
        rows={runs}
        getRowKey={(run) => run.id}
        loading={isLoading}
        error={
          error ? (
            <ErrorState cta={{ label: tc("retry"), onClick: () => void refetch() }} />
          ) : undefined
        }
        onRowClick={(run) => router.push(ROUTES.WORKFLOW_RUN_DETAIL(run.workflow_id, run.id))}
        empty={<EmptyState title={t("runsEmpty")} description={t("runsEmptyDetail")} />}
      />
      <div className="mt-auto shrink-0 pt-4">
        <PaginationBar
          page={page}
          pageSize={RUN_HISTORY_PAGE}
          total={total}
          isLoading={isLoading}
          onPage={(next) => setPage(next === 0 ? null : String(next))}
        />
      </div>
    </ListCard>
  );
}
