"use client";

import { type ReactNode, useMemo } from "react";
import Link from "next/link";
import { ExternalLink, PencilLine, Square, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { WorkflowRunStatusBadge } from "@/components/workflows/runs/run-status";
import { useWorkflowRun } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { draftChanges, pinnedByTheRun } from "@/lib/workflows/continue-run";
import { entryGraph } from "@/lib/workflows/triggers";
import { isRunTerminal, type NodeDefinition } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { ContinueRunButton } from "./continue-run";
import { NodeRunOverlayProvider, summarizeNodeRuns } from "./run-overlay";

interface LiveRunProps {
  workflowId: string;
  runId: string;
  catalog: NodeDefinition[];
  /** Closed from its bar. */
  onClose: () => void;
  /** A run continued from this one was admitted: the editor shows it instead. */
  onContinued: (runId: string) => void;
  children: ReactNode;
}

/**
 * A test run shown on the canvas as it happens: every step's card takes its
 * status, tries and error from the run, read again every couple of seconds
 * until the run ends, with a bar saying how the run stands.
 *
 * The states stay through edits. A step whose settings, inputs, switch or pinned
 * data differ from the graph the run ran shows no state, nor does a step added
 * since, and the bar says the draft changed. A failed run can be continued from
 * the step that failed.
 */
export function LiveRun({
  workflowId,
  runId,
  catalog,
  onClose,
  onContinued,
  children,
}: LiveRunProps) {
  const t = useTranslations("pages.workflows");
  const { run, nodes, graph: runGraph } = useWorkflowRun(runId);
  const summaries = useMemo(() => summarizeNodeRuns(nodes), [nodes]);
  const live = run !== null && !isRunTerminal(run.status);
  const graph = useWorkflowEditorStore((state) => state.graph);
  const ignorePin = useMemo(
    () => pinnedByTheRun(run?.tested_step?.node_id ?? null, nodes),
    [run?.tested_step?.node_id, nodes],
  );
  const drift = useMemo(
    () => (runGraph === null || graph === null ? null : draftChanges(runGraph, graph, ignorePin)),
    [runGraph, graph, ignorePin],
  );
  const hidden = useMemo(
    () => new Set([...(drift?.changed ?? []), ...(drift?.added ?? [])]),
    [drift],
  );
  // A step test keeps only part of the draft, so what it left out is not a change.
  // Another trigger's steps were never part of this run either.
  const addedInBranch = useMemo(() => {
    if (drift === null || runGraph === null || graph === null) return 0;
    const branch = new Set(entryGraph(graph, runGraph.entry_node_id).nodes.map((n) => n.id));
    return [...drift.added].filter((id) => branch.has(id)).length;
  }, [drift, runGraph, graph]);
  const changed =
    drift !== null &&
    (drift.changed.size > 0 || drift.removed || (run?.tested_step == null && addedInBranch > 0));
  // Started from the editor and watched as it goes.
  const overlay = useMemo(
    () => ({ summaries, live, watched: true, hidden }),
    [summaries, live, hidden],
  );

  const done = [...summaries.values()].reduce((count, summary) => count + summary.succeeded, 0);

  return (
    <NodeRunOverlayProvider value={overlay}>
      {children}
      <div
        role="status"
        className="bg-background/95 border-border absolute bottom-16 left-1/2 z-20 w-max max-w-[calc(100%-2rem)] -translate-x-1/2 rounded-xl border px-3 py-2 shadow-md backdrop-blur"
      >
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="text-sm font-medium">{t("liveRunTitle")}</span>
          {run !== null && <WorkflowRunStatusBadge status={run.status} />}
          <span className="text-muted-foreground text-xs tabular-nums">
            {t("liveRunSteps", { count: done })}
          </span>
          {run !== null && runGraph !== null && (
            <ContinueRunButton
              workflowId={workflowId}
              run={run}
              rows={nodes}
              runGraph={runGraph}
              catalog={catalog}
              ignorePin={ignorePin}
              onContinued={onContinued}
            />
          )}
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
        {changed && (
          // Its own line, under the rest: the run's figures no longer match the draft.
          <p className="border-border mt-2 flex items-center gap-1.5 border-t pt-2 text-xs text-amber-700 dark:text-amber-400">
            <PencilLine aria-hidden="true" className="size-3.5 shrink-0" />
            {t("liveRunChanged")}
          </p>
        )}
      </div>
    </NodeRunOverlayProvider>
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
