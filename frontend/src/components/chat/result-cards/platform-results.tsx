"use client";

import type { SharedResource } from "@/lib/shared-resources";
import type { TurnReadings } from "@/lib/turn-readings";
import type { DurableTask } from "@/lib/tasks-api";
import { AccessResult } from "./access-result";
import { AgentPeek } from "./agent-peek";
import { AgentResult } from "./agent-result";
import { EvalResult } from "./eval-result";
import { KnowledgeResult } from "./knowledge-result";
import { PlatformTiles, type PlatformObject } from "./platform-tiles";
import { ProjectResult } from "./project-result";
import { RecordResult, type RecordChange } from "./record-result";
import { SkillResult } from "./skill-result";
import { SpendResult } from "./spend-result";
import { TableResult } from "./table-result";
import { TaskResult } from "./task-result";
import { WorkflowRunResult } from "./workflow-run-result";
import { WorkflowResult } from "./workflow-result";

function group<T>(entries: [string, T][]): [string, T[]][] {
  const groups = new Map<string, T[]>();
  for (const [key, value] of entries) groups.set(key, [...(groups.get(key) ?? []), value]);
  return [...groups];
}

/**
 * Every object a turn wrote, one card each - except tasks and records, which a turn
 * writes by the dozen and which read as one list per table.
 */
export function PlatformResults({
  items,
  access,
  readings,
}: {
  items: PlatformObject[];
  access: SharedResource[];
  readings: TurnReadings;
}) {
  const made = new Set(items.filter(({ kind }) => kind === "table").map(({ id }) => id));
  const tasks = group<DurableTask>(
    items.flatMap(({ tableId, task }) => (tableId && task ? [[tableId, task]] : [])),
  );
  const records = group<RecordChange>(
    items.flatMap(({ kind, id, tableId, revisions }) =>
      // The rows of a table made in this turn are already on that table's card.
      kind === "record" && tableId && revisions && !made.has(tableId)
        ? [[tableId, { id, ...revisions }]]
        : [],
    ),
  );
  // What has no card of its own, or came back without what its card needs.
  const tiles = items.filter(
    ({ kind, task, revisions }) =>
      kind === "context" || (kind === "task" && !task) || (kind === "record" && !revisions),
  );
  const { workflowRuns, evalRuns, spend } = readings;
  if (![items, access, workflowRuns, evalRuns].some((list) => list.length > 0) && !spend)
    return null;
  return (
    <div className="relative isolate mt-1 flex w-full flex-col gap-3 has-[[data-agent-peek]]:mt-6">
      <AgentPeek />
      {items.map(({ kind, id, title }) => {
        switch (kind) {
          case "agent":
            return <AgentResult key={id} id={id} title={title} />;
          case "workflow":
            return <WorkflowResult key={id} id={id} title={title} />;
          case "project":
            return <ProjectResult key={id} id={id} title={title} />;
          case "table":
            return <TableResult key={id} id={id} title={title} />;
          case "skill":
            return <SkillResult key={id} id={id} title={title} />;
          case "knowledge":
            return <KnowledgeResult key={id} id={id} title={title} />;
          default:
            return null;
        }
      })}
      {records.map(([tableId, changes]) => (
        <RecordResult key={tableId} tableId={tableId} changes={changes} />
      ))}
      {tasks.map(([tableId, written]) => (
        <TaskResult key={tableId} tableId={tableId} tasks={written} />
      ))}
      {access.map((resource) => (
        <AccessResult key={`${resource.type}:${resource.id}`} resource={resource} />
      ))}
      {workflowRuns.map((id) => (
        <WorkflowRunResult key={id} id={id} />
      ))}
      {evalRuns.map((id) => (
        <EvalResult key={id} id={id} />
      ))}
      {spend && <SpendResult />}
      <PlatformTiles items={tiles} />
    </div>
  );
}
