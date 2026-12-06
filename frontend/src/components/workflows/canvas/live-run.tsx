"use client";

import { type ReactNode, useEffect, useMemo, useRef } from "react";
import Link from "next/link";
import { ExternalLink, Square, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { WorkflowRunStatusBadge } from "@/components/workflows/runs/run-status";
import { useWorkflowRun } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { isRunTerminal } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { NodeRunOverlayProvider, summarizeNodeRuns } from "./run-overlay";

interface LiveRunProps {
  workflowId: string;
  runId: string;
  /** Closed from its bar. */
  onClose: () => void;
  /** The graph was edited since the run started, so the cards no longer describe it. */
  onStale: () => void;
  children: ReactNode;
}

/**
 * A test run shown on the canvas as it happens: every step's card takes its
 * status, tries and error from the run, read again every couple of seconds
 * until the run ends, with a bar saying how the run stands.
 *
 * The overlay belongs to the graph that was run. The first edit after it
 * started ends it (`onStale`), since the cards would otherwise describe steps
 * that have since changed; `StaleRun` then keeps a way back to the run.
 */
export function LiveRun({ workflowId, runId, onClose, onStale, children }: LiveRunProps) {
  const t = useTranslations("pages.workflows");
  const { run, nodes } = useWorkflowRun(runId);
  const summaries = useMemo(() => summarizeNodeRuns(nodes), [nodes]);
  const live = run !== null && !isRunTerminal(run.status);
  // Started from the editor and watched as it goes.
  const overlay = useMemo(() => ({ summaries, live, watched: true }), [summaries, live]);
  const graph = useWorkflowEditorStore((state) => state.graph);
  const ran = useRef(graph);

  useEffect(() => {
    if (graph !== ran.current) onStale();
  }, [graph, onStale]);

  const done = [...summaries.values()].reduce((count, summary) => count + summary.succeeded, 0);

  return (
    <NodeRunOverlayProvider value={overlay}>
      {children}
      <div
        role="status"
        className="bg-background/95 border-border absolute bottom-16 left-1/2 z-20 flex w-max max-w-[calc(100%-2rem)] -translate-x-1/2 flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border px-3 py-2 shadow-md backdrop-blur"
      >
        <span className="text-sm font-medium">{t("liveRunTitle")}</span>
        {run !== null && <WorkflowRunStatusBadge status={run.status} />}
        <span className="text-muted-foreground text-xs tabular-nums">
          {t("liveRunSteps", { count: done })}
        </span>
        <Button asChild size="sm" variant="ghost" className="shrink-0">
          <Link href={ROUTES.WORKFLOW_RUN_DETAIL(workflowId, runId)}>
            <ExternalLink className="h-4 w-4" />
            {t("liveRunOpen")}
          </Link>
        </Button>
        <Button
          size="icon"
          variant="ghost"
          className="ml-auto shrink-0"
          aria-label={t("liveRunClose")}
          onClick={onClose}
        >
          <X className="h-4 w-4" />
        </Button>
      </div>
    </NodeRunOverlayProvider>
  );
}

/**
 * What is left of a test run once an edit ended its overlay: a bar saying the
 * graph has changed since, with the run's page one click away - never the old
 * statuses laid over steps that are no longer the ones it ran.
 */
export function StaleRun({
  workflowId,
  runId,
  onClose,
}: {
  workflowId: string;
  runId: string;
  onClose: () => void;
}) {
  const t = useTranslations("pages.workflows");
  return (
    <div
      role="status"
      className="bg-background/95 border-border absolute bottom-16 left-1/2 z-20 flex w-max max-w-[calc(100%-2rem)] -translate-x-1/2 flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border px-3 py-2 shadow-md backdrop-blur"
    >
      <span className="text-muted-foreground text-sm">{t("liveRunStale")}</span>
      <Button asChild size="sm" variant="ghost" className="shrink-0">
        <Link href={ROUTES.WORKFLOW_RUN_DETAIL(workflowId, runId)}>
          <ExternalLink className="h-4 w-4" />
          {t("liveRunOpen")}
        </Link>
      </Button>
      <Button
        size="icon"
        variant="ghost"
        className="ml-auto shrink-0"
        aria-label={t("liveRunClose")}
        onClick={onClose}
      >
        <X className="h-4 w-4" />
      </Button>
    </div>
  );
}

/**
 * Beside **Run** while the run it started is going: stop it - a click by
 * mistake, or a run taking longer than it is worth. Gone once the run has ended.
 */
export function LiveRunStop({ runId }: { runId: string }) {
  const t = useTranslations("pages.workflows");
  const { run, cancel } = useWorkflowRun(runId);
  if (run === null || isRunTerminal(run.status)) return null;
  return (
    <button
      type="button"
      aria-label={t("cancelRun")}
      title={t("cancelRun")}
      disabled={cancel.isPending}
      onClick={() => cancel.mutate()}
      className="text-destructive hover:bg-destructive/10 focus-visible:ring-ring flex size-9 items-center justify-center rounded-md outline-none focus-visible:ring-2 disabled:opacity-50"
    >
      <Square aria-hidden="true" className="size-4 fill-current" />
    </button>
  );
}
