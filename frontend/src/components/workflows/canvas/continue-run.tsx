"use client";

import { useMemo } from "react";
import { CornerDownRight } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { validateGraph, withTableDrift } from "@/components/workflows/validation";
import { useWorkflowRuns } from "@/hooks";
import { continuePoint } from "@/lib/workflows/continue-run";
import type {
  NodeDefinition,
  Uuid,
  WorkflowGraph,
  WorkflowNodeRunRead,
  WorkflowRunRead,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

interface ContinueRunButtonProps {
  workflowId: string;
  run: WorkflowRunRead;
  rows: WorkflowNodeRunRead[];
  /** The graph the run ran. */
  runGraph: WorkflowGraph;
  catalog: NodeDefinition[];
  ignorePin: ReadonlySet<Uuid>;
  /** The new run was admitted: the editor shows it on the canvas. */
  onContinued: (runId: string) => void;
}

/**
 * **Continue** on a failed test run: a test run of the draft as it is now that
 * starts at the step that failed. The steps before it hand on what they output in
 * the failed run instead of running again. Not offered when the run cannot be
 * continued, and waits while the draft is saving or has problems, as **Run** does.
 */
export function ContinueRunButton({
  workflowId,
  run,
  rows,
  runGraph,
  catalog,
  ignorePin,
  onContinued,
}: ContinueRunButtonProps) {
  const t = useTranslations("pages.workflows");
  const tw = useTranslations("workflows");
  const graph = useWorkflowEditorStore((state) => state.graph);
  const isDirty = useWorkflowEditorStore((state) => state.isDirty);
  const tableDrift = useWorkflowEditorStore((state) => state.tableDrift);
  const revealProblems = useWorkflowEditorStore((state) => state.revealProblems);
  const watchRun = useWorkflowEditorStore((state) => state.watchRun);
  const { start } = useWorkflowRuns(workflowId, false, { startFeedback: "inline" });
  const point = useMemo(
    () =>
      graph === null
        ? null
        : continuePoint({
            graph,
            runGraph,
            rows,
            ignorePin,
            kindOf: (definitionId) => catalog.find((node) => node.id === definitionId)?.kind,
          }),
    [graph, runGraph, rows, ignorePin, catalog],
  );
  const problems = useMemo(
    () =>
      graph === null
        ? []
        : withTableDrift(
            validateGraph(graph, { items: catalog, total: catalog.length }, tw),
            tableDrift,
            tw,
          ),
    [graph, catalog, tw, tableDrift],
  );
  if (run.mode !== "test" || run.status !== "failed" || point === null) return null;

  const blocked = problems.length > 0 || isDirty || start.isPending;
  const go = () => {
    revealProblems();
    if (blocked) return;
    start.mutate(
      {
        workflow_id: workflowId,
        entry_node_id: point.entryId,
        mode: "test",
        input: point.input,
        step: { node_id: point.nodeId, outputs: point.outputs, onward: true },
      },
      {
        onSuccess: (started) => {
          watchRun(started.id);
          onContinued(started.id);
        },
      },
    );
  };
  return (
    <Button
      size="sm"
      variant="outline"
      className="shrink-0"
      disabled={blocked}
      title={isDirty ? tw("publishSaving") : t("liveRunContinueHint")}
      onClick={go}
    >
      <CornerDownRight aria-hidden="true" className="h-4 w-4" />
      {t("liveRunContinue")}
    </Button>
  );
}
