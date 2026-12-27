"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Check, Hourglass, Loader2, Minus, X, type LucideIcon } from "lucide-react";

import { WorkflowIcon } from "@/components/icons/product-icons";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge, Button } from "@/components/ui";
import { nodeNames } from "@/components/workflows/property-panel/problems";
import { useNodeCatalog, usePermissions, useWorkflow } from "@/hooks";
import { useWorkflowRun } from "@/hooks/use-workflow-runs";
import { ROUTES } from "@/lib/constants";
import { cn, formatRunDuration } from "@/lib/utils";
import {
  isRunRetryable,
  type NodeRunStatus,
  type WorkflowNodeRunRead,
  type WorkflowRunRead,
  type WorkflowRunStatus,
} from "@/lib/workflows/types";
import { Perm } from "@/types/permissions";
import { ResultCard, ResultFooter, ResultHeader, ResultMark } from "./result-card";
import { ResultGate } from "./result-gate";

const STEPS = 8;

const TONE: Partial<Record<WorkflowRunStatus, "success" | "destructive" | "warning">> = {
  succeeded: "success",
  failed: "destructive",
  waiting_approval: "warning",
  waiting_for_user: "warning",
  needs_attention: "warning",
  budget_exceeded: "warning",
};

const STEP: Record<NodeRunStatus, { icon: LucideIcon | null; className: string }> = {
  pending: { icon: null, className: "border border-dashed" },
  running: { icon: Loader2, className: "bg-muted [&_svg]:motion-safe:animate-spin" },
  waiting: { icon: Hourglass, className: "bg-warning/15 text-warning-ink" },
  needs_attention: { icon: Hourglass, className: "bg-warning/15 text-warning-ink" },
  succeeded: { icon: Check, className: "bg-success/15 text-success-ink" },
  failed: { icon: X, className: "bg-destructive/12 text-destructive-ink" },
  skipped: { icon: Minus, className: "bg-muted text-muted-foreground" },
  cancelled: { icon: Minus, className: "bg-muted text-muted-foreground" },
};

/** A workflow run the turn started or read: its steps as they went, and a way to go on. */
export function WorkflowRunResult({ id }: { id: string }) {
  const { run, nodes, graph, isLoading, runError, refetch, retry } = useWorkflowRun(id);
  const { nodes: definitions } = useNodeCatalog();
  const names = graph
    ? nodeNames(graph, { items: definitions, total: definitions.length })
    : new Map<string, string>();
  return (
    <ResultGate
      data={run ?? undefined}
      isLoading={isLoading}
      error={runError}
      retry={refetch}
      title={null}
    >
      {(loaded) => <RunCard run={loaded} steps={nodes} names={names} retry={retry} />}
    </ResultGate>
  );
}

function RunCard({
  run,
  steps,
  names,
  retry,
}: {
  run: WorkflowRunRead;
  steps: WorkflowNodeRunRead[];
  names: ReadonlyMap<string, string>;
  retry: ReturnType<typeof useWorkflowRun>["retry"];
}) {
  const t = useTranslations("chat.resultCards");
  const words = useTranslations("pages.workflows");
  const locale = useLocale();
  const money = useMoney();
  const router = useRouter();
  const { can } = usePermissions();
  const { workflow } = useWorkflow(run.workflow_id);
  const name = workflow?.name ?? t("untitled");
  const facts = [
    ...(run.ended_at ? [formatRunDuration(run.started_at, run.ended_at, locale)] : []),
    ...(run.spent_cost > 0 ? [money.cost(run.spent_cost, locale)] : []),
  ];
  // The run page's own rule for who may start it again from the step that failed.
  const mayRetry =
    isRunRetryable(run.status) &&
    can(Perm.workflowsRun) &&
    (run.mode === "real" || workflow?.can_edit === true) &&
    (run.status !== "cancelled" || run.can_cancel);
  return (
    <ResultCard label={name}>
      <ResultHeader
        mark={<ResultMark icon={WorkflowIcon} />}
        title={name}
        subtitle={facts.length > 0 ? facts.join(", ") : undefined}
        action={
          <Badge variant={TONE[run.status] ?? "secondary"}>
            {words(`runStatus.${run.status}`)}
          </Badge>
        }
      />
      {steps.length > 0 && (
        <ol className="border-t px-4 py-4">
          {steps.slice(0, STEPS).map((step, index) => (
            <RunStep
              key={step.id}
              step={step}
              name={names.get(step.node_instance_id) ?? t("untitled")}
              last={index === Math.min(steps.length, STEPS) - 1}
            />
          ))}
        </ol>
      )}
      <ResultFooter>
        {mayRetry && (
          <Button
            size="sm"
            disabled={retry.isPending}
            onClick={() =>
              retry.mutate(undefined, {
                onSuccess: (started) =>
                  router.push(ROUTES.WORKFLOW_RUN_DETAIL(run.workflow_id, started.id)),
              })
            }
          >
            {words("runRetry")}
          </Button>
        )}
        <Button asChild size="sm" variant="secondary">
          <Link href={ROUTES.WORKFLOW_RUN_DETAIL(run.workflow_id, run.id)}>{t("run.open")}</Link>
        </Button>
        {steps.length > STEPS && (
          <span className="text-muted-foreground ml-auto text-[13px]">
            {t("workflow.steps", { count: steps.length })}
          </span>
        )}
      </ResultFooter>
    </ResultCard>
  );
}

function RunStep({ step, name, last }: { step: WorkflowNodeRunRead; name: string; last: boolean }) {
  const t = useTranslations("pages.workflows.nodeStatus");
  const locale = useLocale();
  const { icon: Icon, className } = STEP[step.status];
  // The run's stored account of what went wrong, not a refusal caught here.
  const problem = step.error;
  return (
    <li className="relative flex min-w-0 gap-3 pb-4 last:pb-0">
      {!last && <span className="bg-border absolute top-6 bottom-0 left-3 w-px" aria-hidden />}
      <span className={cn("grid size-6 shrink-0 place-items-center rounded-full", className)}>
        {Icon && <Icon className="size-3.5" aria-hidden />}
        <span className="sr-only">{t(step.status)}</span>
      </span>
      <span className="min-w-0 flex-1 pt-0.5">
        <span
          className={cn(
            "block truncate text-sm",
            step.status === "pending" && "text-muted-foreground",
          )}
        >
          {name}
        </span>
        {problem && (
          <span className="text-destructive-ink mt-0.5 line-clamp-3 block text-[13px]">
            {problem.message}
          </span>
        )}
      </span>
      {step.ended_at && (
        <span className="text-muted-foreground pt-0.5 text-[13px] whitespace-nowrap tabular-nums">
          {formatRunDuration(step.started_at, step.ended_at, locale)}
        </span>
      )}
    </li>
  );
}
