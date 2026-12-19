"use client";

import { useTranslations } from "next-intl";
import { useMemo } from "react";

import {
  type ValidationProblem,
  validateGraph,
  withTableDrift,
} from "@/components/workflows/validation";
import type { NodeDefinition } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

const NONE: readonly ValidationProblem[] = [];

/**
 * What stops the draft being published, worked out once over the whole graph -
 * each rule reads the graph around a node. A read-only view has none to show: a
 * published version was checked when it was published.
 */
export function useDraftProblems(
  catalog: NodeDefinition[],
  readOnly: boolean,
): readonly ValidationProblem[] {
  const t = useTranslations("workflows");
  const graph = useWorkflowEditorStore((state) => state.graph);
  const tableDrift = useWorkflowEditorStore((state) => state.tableDrift);
  return useMemo(
    () =>
      readOnly || graph === null
        ? NONE
        : withTableDrift(
            validateGraph(graph, { items: catalog, total: catalog.length }, t),
            tableDrift,
            t,
          ),
    [readOnly, graph, catalog, t, tableDrift],
  );
}
