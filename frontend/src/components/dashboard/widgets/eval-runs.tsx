"use client";

import { EvalRunRow } from "@/components/evals/run-row";
import { useAgents } from "@/hooks";
import { useRecentEvalRuns } from "@/hooks/use-eval-runs";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** How many a card lists; each agent's Evals tab has the rest. */
const SHOWN = 4;

/** The statuses the breakdown counts, in the order a reader scans them. */

/**
 * The organization's latest eval runs: how many are running, finished or
 * stopped, and for each the agent, what was tested against what, its verdict
 * and its pass rate - one click from the run's own page.
 */
export function EvalRunsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const { can } = usePermissions();
  const { runs, isLoading, error, refetch } = useRecentEvalRuns(SHOWN);
  // Names need agents:view; without it a row starts at what was tested.
  const { agents } = useAgents({ enabled: can(Perm.agentsView) });
  const names = new Map(agents.map((agent) => [agent.id, agent.name]));

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : runs.length === 0 ? (
        <WidgetEmpty widget="eval-runs" />
      ) : (
        <ul>
          {runs.map((run) => (
            <EvalRunRow key={run.id} run={run} agentName={names.get(run.agent_id)} />
          ))}
        </ul>
      )}
    </WidgetFrame>
  );
}
