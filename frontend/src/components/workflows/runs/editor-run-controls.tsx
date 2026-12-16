"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button, PaginationBar, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { useRunHistory } from "@/hooks/use-workflow-runs";
import { RUN_HISTORY_PAGE } from "@/lib/workflows/runs-api";
import { isRunTerminal, type WorkflowRunStatus } from "@/lib/workflows/types";

import { CancelRunButton } from "./cancel-run-button";
import { RunIdentity, RunSource } from "./run-reference";

const ACTIVE_STATUSES = [
  "queued",
  "running",
  "waiting_approval",
  "waiting_for_user",
  "waiting_retry",
  "needs_attention",
] as const satisfies readonly WorkflowRunStatus[];

/** Discover active runs independently of the run watched on the canvas. */
export function EditorRunControls({ workflowId }: { workflowId: string }) {
  const t = useTranslations("pages.workflows");
  const tc = useTranslations("common");
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState(false);
  const { runs, total, isLoading, isPlaceholderData } = useRunHistory(
    { workflowId, status: ACTIVE_STATUSES, page },
    { pollWhenEmpty: true },
  );
  const eligible = runs.filter((run) => run.can_cancel && !isRunTerminal(run.status));
  const only = eligible.length === 1 ? eligible[0] : undefined;
  const hasOtherPages = page > 0 || total > RUN_HISTORY_PAGE;
  const loadingPage = isLoading || isPlaceholderData;

  if (!open && !hasOtherPages) {
    if (only) return <CancelRunButton key={only.id} run={only} />;
    if (eligible.length === 0) return null;
  }

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setPage(0);
      }}
    >
      <PopoverTrigger asChild>
        <Button size="sm" variant="outline">
          {t("activeRuns")}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80" aria-label={t("activeRuns")}>
        {loadingPage ? (
          <p role="status" className="text-muted-foreground text-sm">
            {tc("loading")}
          </p>
        ) : eligible.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("noCancellableRunsOnPage")}</p>
        ) : (
          <ul className="max-h-72 space-y-2 overflow-y-auto">
            {eligible.map((run) => (
              <li key={run.id} className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 flex-col text-sm">
                  <RunIdentity runId={run.id} workflowId={run.workflow_id} />
                  <span className="text-muted-foreground text-xs">
                    <RunSource run={run} />
                  </span>
                </div>
                <CancelRunButton run={run} />
              </li>
            ))}
          </ul>
        )}
        <PaginationBar
          page={page}
          pageSize={RUN_HISTORY_PAGE}
          total={total}
          isLoading={loadingPage}
          onPage={setPage}
        />
      </PopoverContent>
    </Popover>
  );
}
