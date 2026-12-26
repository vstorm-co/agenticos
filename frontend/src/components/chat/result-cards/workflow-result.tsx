"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { ChevronRight, Workflow } from "lucide-react";

import { Badge, Button } from "@/components/ui";
import { NodeTile } from "@/components/workflows/node-tile";
import { nodeNames } from "@/components/workflows/property-panel/problems";
import { useNodeCatalog, useWorkflow } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { NodeCatalog, WorkflowDetail, WorkflowGraph } from "@/lib/workflows/types";
import { ResultCard, ResultFooter, ResultHeader, ResultMark } from "./result-card";
import { ResultGate } from "./result-gate";

const STEPS = 5;

/** A workflow the turn drafted: its first steps in the order they run. */
export function WorkflowResult({ id, title }: { id: string; title: string | null }) {
  const { workflow, isLoading, error, refetch } = useWorkflow(id);
  return (
    <ResultGate
      data={workflow}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={title}
      href={ROUTES.WORKFLOW_DETAIL(id)}
    >
      {(loaded) => <WorkflowCard workflow={loaded} />}
    </ResultGate>
  );
}

function WorkflowCard({ workflow }: { workflow: WorkflowDetail }) {
  const t = useTranslations("chat.resultCards");
  const { nodes } = useNodeCatalog();
  const live = workflow.current_version_id !== null;
  const href = ROUTES.WORKFLOW_DETAIL(workflow.id);
  const steps =
    nodes.length > 0 ? firstSteps(workflow.draft_graph, { items: nodes, total: nodes.length }) : [];
  return (
    <ResultCard label={workflow.name}>
      <ResultHeader
        mark={<ResultMark icon={Workflow} />}
        title={workflow.name}
        subtitle={workflow.description || t("workflow.steps", { count: workflow.step_count })}
        action={
          <Badge variant={live ? "success" : "secondary"}>
            {live ? t("published") : t("draft")}
          </Badge>
        }
      />
      {steps.length > 0 && (
        <ol className="flex items-start gap-1 overflow-x-auto border-t px-4 py-4">
          {steps.map((step, index) => (
            <li key={step.id} className="flex min-w-0 flex-1 items-start gap-1">
              {index > 0 && (
                <ChevronRight
                  className="text-muted-foreground mt-2.5 size-4 shrink-0"
                  aria-hidden
                />
              )}
              <span className="flex min-w-16 flex-1 flex-col items-center gap-2 text-center">
                <NodeTile
                  definitionId={step.definitionId}
                  category={step.category}
                  className="size-9 rounded-lg"
                  iconClassName="size-4.5"
                />
                <span className="line-clamp-2 text-xs leading-4 [overflow-wrap:anywhere]">
                  {step.name}
                </span>
              </span>
            </li>
          ))}
        </ol>
      )}
      <ResultFooter>
        <Button asChild size="sm">
          <Link href={href}>{t("workflow.open")}</Link>
        </Button>
        {workflow.step_count > steps.length && steps.length > 0 && (
          <span className="text-muted-foreground ml-auto text-[13px]">
            {t("workflow.steps", { count: workflow.step_count })}
          </span>
        )}
      </ResultFooter>
    </ResultCard>
  );
}

/** The graph's steps breadth first from its entry, as many as one line holds. */
function firstSteps(graph: WorkflowGraph | null, catalog: NodeCatalog) {
  if (graph === null) return [];
  const names = nodeNames(graph, catalog);
  const met = [graph.entry_node_id];
  for (const id of met) {
    for (const edge of graph.edges)
      if (edge.source_node_id === id && !met.includes(edge.target_node_id))
        met.push(edge.target_node_id);
    if (met.length >= STEPS) break;
  }
  return met.slice(0, STEPS).flatMap((id) => {
    const node = graph.nodes.find((candidate) => candidate.id === id);
    if (!node) return [];
    const definition = catalog.items.find((item) => item.id === node.definition_id);
    return [
      {
        id,
        definitionId: node.definition_id,
        category: definition?.category ?? "",
        name: names.get(id) ?? node.definition_id,
      },
    ];
  });
}
