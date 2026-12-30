"use client";

import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  CircleDashed,
  PanelRightClose,
  PanelRightOpen,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { Button } from "@/components/ui";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { useDraftProblems } from "@/components/workflows/canvas/use-draft-problems";
import { nodeNames } from "@/components/workflows/property-panel/problems";
import { RUN_DOT } from "@/components/workflows/runs/run-status";
import type { ValidationProblem } from "@/components/workflows/validation";
import { useWorkflowRuns } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { cn, timeAgo } from "@/lib/utils";
import { TRIGGER_IDS } from "@/lib/workflows/triggers";
import type { NodeDefinition, WorkflowDetail } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { useLiveChanges } from "./workflow-status";

interface SummaryPanelState {
  collapsed: boolean;
  setCollapsed: (collapsed: boolean) => void;
}

/** Whether the summary is folded away - a person's layout choice, kept in this browser. */
export const useSummaryPanelStore = create<SummaryPanelState>()(
  persist(
    (set) => ({
      collapsed: false,
      setCollapsed: (collapsed) => set({ collapsed }),
    }),
    { name: "workflow-summary-panel" },
  ),
);

interface WorkflowSummaryProps {
  workflow: WorkflowDetail;
  catalog: NodeDefinition[];
  /** Whether the draft is being edited: only then does it have a checklist to keep. */
  editing: boolean;
}

/**
 * The workflow at a glance, beside the canvas while no step is selected: its name
 * and description, a checklist of what stands between the draft and a publish, and
 * its details - where it stands, what starts it, its steps and its runs.
 *
 * A card in a column of the editor rather than a layer over the canvas, so the canvas
 * narrows for it and nothing on the canvas - the zoom bar included - goes under it. Wide
 * screens only; folded to a rail, it stays folded in this browser.
 */
export function WorkflowSummary({ workflow, catalog, editing }: WorkflowSummaryProps) {
  const t = useTranslations("workflows");
  const selection = useWorkflowEditorStore((state) => state.selection);
  const collapsed = useSummaryPanelStore((state) => state.collapsed);
  const setCollapsed = useSummaryPanelStore((state) => state.setCollapsed);

  if (selection.nodeIds.length > 0 || selection.edgeIds.length > 0) return null;

  if (collapsed) {
    return (
      <aside aria-label={t("summaryLabel")} className="mt-20 mr-4 hidden shrink-0 xl:block">
        <Button
          size="icon"
          variant="ghost"
          aria-label={t("summaryExpand")}
          title={t("summaryExpand")}
          className="size-8 rounded-lg"
          onClick={() => setCollapsed(false)}
        >
          <PanelRightOpen className="size-4" />
        </Button>
      </aside>
    );
  }

  return (
    <aside
      aria-label={t("summaryLabel")}
      className="bg-card mt-20 mr-4 mb-4 hidden w-80 shrink-0 flex-col gap-6 self-start overflow-y-auto rounded-2xl border p-4 text-sm xl:flex xl:max-h-[calc(100%-6rem)]"
    >
      <header className="space-y-2">
        <div className="flex items-center gap-2">
          <ResourceIcon
            kind="workflow"
            icon={workflow.icon}
            className="size-8 rounded-lg sm:size-8"
          />
          <h2 className="min-w-0 flex-1 truncate text-sm font-medium">{workflow.name}</h2>
          <Button
            size="icon"
            variant="ghost"
            aria-label={t("summaryCollapse")}
            title={t("summaryCollapse")}
            className="text-muted-foreground size-8 shrink-0 rounded-lg"
            onClick={() => setCollapsed(true)}
          >
            <PanelRightClose className="size-4" />
          </Button>
        </div>
        {workflow.description && (
          <p className="text-muted-foreground leading-5">{workflow.description}</p>
        )}
      </header>
      {editing && <Checklist workflow={workflow} catalog={catalog} />}
      <Details workflow={workflow} catalog={catalog} />
    </aside>
  );
}

/** The ids and names of the draft's triggers, the steps a run starts from. */
function useTriggers(catalog: NodeDefinition[]) {
  const graph = useWorkflowEditorStore((state) => state.graph);
  const names = nodeNames(graph, { items: catalog, total: catalog.length });
  const ids = (graph?.nodes ?? [])
    .filter((node) => TRIGGER_IDS.has(node.definition_id))
    .map((node) => node.id);
  return { ids: new Set(ids), names: ids.map((id) => names.get(id) ?? id), all: names };
}

function Checklist({ workflow, catalog }: { workflow: WorkflowDetail; catalog: NodeDefinition[] }) {
  const t = useTranslations("workflows");
  const tStatus = useTranslations("pages.workflows");
  const draft = useWorkflowEditorStore((state) => state.graph);
  const focusNode = useWorkflowEditorStore((state) => state.focusNode);
  const editNode = useWorkflowEditorStore((state) => state.editNode);
  const revealed = useWorkflowEditorStore((state) => state.problemsRevealed);
  const problems = useDraftProblems(catalog, false);
  const triggers = useTriggers(catalog);
  const { live, changed } = useLiveChanges(workflow, draft);

  const onTrigger = problems.filter(
    (problem) => problem.nodeId !== null && triggers.ids.has(problem.nodeId),
  );
  const elsewhere = problems.filter(
    (problem) => problem.nodeId === null || !triggers.ids.has(problem.nodeId),
  );
  const open = (nodeId: string) => {
    focusNode(nodeId);
    editNode(nodeId);
  };
  const problemRow = ({ problem, count }: StepProblems, index: number) => (
    <ProblemRow
      key={`${problem.code}-${problem.nodeId}-${index}`}
      problem={problem}
      count={count}
      name={problem.nodeId === null ? null : (triggers.all.get(problem.nodeId) ?? null)}
      revealed={revealed}
      onOpen={open}
    />
  );

  return (
    <section aria-labelledby="workflow-summary-checklist" className="space-y-2">
      <div>
        <h3 id="workflow-summary-checklist" className="flex items-center gap-2 font-medium">
          {t("summaryChecklist")}{" "}
          {problems.length > 0 && (
            <span
              className={cn(
                "rounded px-1.5 text-xs leading-4 font-medium",
                revealed ? "bg-warning/15 text-warning" : "bg-muted text-muted-foreground",
              )}
            >
              {problems.length}
            </span>
          )}
        </h3>
        <p className="text-muted-foreground text-xs">
          {t(problems.length === 0 ? "summaryChecklistReady" : "summaryChecklistFix")}
        </p>
      </div>
      <ul className="bg-card divide-border/70 divide-y overflow-hidden rounded-xl border">
        {triggers.names.length > 0 && onTrigger.length === 0 && (
          <ReadyRow>{t("summaryStartsWith", { trigger: triggers.names.join(", ") })}</ReadyRow>
        )}
        {byStep(onTrigger).map(problemRow)}
        {elsewhere.length === 0 ? (
          <ReadyRow>{t("summaryStepsReady")}</ReadyRow>
        ) : (
          byStep(elsewhere).map(problemRow)
        )}
        {workflow.current_version_id === null ? (
          <PendingRow>{tStatus("statusNeverPublished")}</PendingRow>
        ) : changed ? (
          <PendingRow>{tStatus("statusUnpublishedChanges")}</PendingRow>
        ) : (
          <ReadyRow>
            {live === null
              ? tStatus("statusLive")
              : tStatus("statusLiveVersion", { version: live })}
          </ReadyRow>
        )}
      </ul>
    </section>
  );
}

interface StepProblems {
  problem: ValidationProblem;
  count: number;
}

/** One row per step, its first problem speaking for the rest: opening the step shows them all. */
function byStep(problems: ValidationProblem[]): StepProblems[] {
  const rows: StepProblems[] = [];
  for (const problem of problems) {
    const same = rows.find(
      (row) => problem.nodeId !== null && row.problem.nodeId === problem.nodeId,
    );
    if (same) same.count += 1;
    else rows.push({ problem, count: 1 });
  }
  return rows;
}

const ROW = "flex items-start gap-2 px-3 py-3 leading-5";

function ReadyRow({ children }: { children: ReactNode }) {
  return (
    <li data-check="ready" className={ROW}>
      <CheckCircle2 aria-hidden="true" className="text-success mt-0.5 size-4 shrink-0" />
      <span className="min-w-0">{children}</span>
    </li>
  );
}

/** Not a problem, only not done yet: publishing, which the header's own control does. */
function PendingRow({ children }: { children: ReactNode }) {
  return (
    <li data-check="pending" className={cn(ROW, "text-muted-foreground")}>
      <Circle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0">{children}</span>
    </li>
  );
}

function ProblemRow({
  problem,
  count,
  name,
  revealed,
  onOpen,
}: {
  problem: ValidationProblem;
  /** How many problems the step has, this one among them. */
  count: number;
  name: string | null;
  /**
   * Whether a run or a publish has been tried. Until then a problem is setup still
   * to do, in the same quiet tone the toolbar and the step's settings give it.
   */
  revealed: boolean;
  onOpen: (nodeId: string) => void;
}) {
  const content = (
    <>
      {revealed ? (
        <AlertTriangle aria-hidden="true" className="text-warning mt-0.5 size-4 shrink-0" />
      ) : (
        <CircleDashed aria-hidden="true" className="text-muted-foreground mt-0.5 size-4 shrink-0" />
      )}
      <span className="min-w-0">
        {name !== null && (
          <>
            <span className="font-medium">{name}:</span>{" "}
          </>
        )}
        <span className="text-muted-foreground">{problem.message}</span>
      </span>
      {count > 1 && (
        <span className="text-muted-foreground ms-auto shrink-0 ps-2 text-xs leading-5 tabular-nums">
          {count}
        </span>
      )}
    </>
  );
  const { nodeId } = problem;
  return (
    <li data-check="problem">
      {nodeId === null ? (
        <div className={ROW}>{content}</div>
      ) : (
        <button
          type="button"
          onClick={() => onOpen(nodeId)}
          className={cn(
            ROW,
            "hover:bg-accent/60 focus-visible:ring-ring w-full text-left outline-none focus-visible:ring-2 focus-visible:ring-inset",
          )}
        >
          {content}
        </button>
      )}
    </li>
  );
}

function Details({ workflow, catalog }: { workflow: WorkflowDetail; catalog: NodeDefinition[] }) {
  const t = useTranslations("workflows");
  const tStatus = useTranslations("pages.workflows");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const draft = useWorkflowEditorStore((state) => state.graph);
  const triggers = useTriggers(catalog);
  // The same list the run button and the step data feed read: no request of its own.
  const { runs, total, isLoading } = useWorkflowRuns(workflow.id);
  const last = runs[0];

  const [statusTone, status] =
    workflow.status === "archived"
      ? ["bg-muted-foreground/50", tStatus("statusArchived")]
      : workflow.current_version_id === null
        ? ["bg-warning", tStatus("statusDraft")]
        : workflow.trigger_active === false
          ? ["bg-muted-foreground/50", tStatus("activeOff")]
          : workflow.trigger_active === true
            ? ["bg-success", tStatus("activeOn")]
            : ["bg-success", tStatus("statusLive")];
  const when = last?.created_at ?? last?.started_at ?? null;

  return (
    <section aria-labelledby="workflow-summary-details" className="space-y-2">
      <h3 id="workflow-summary-details" className="font-medium">
        {t("summaryDetails")}
      </h3>
      <dl className="grid grid-cols-[7rem_minmax(0,1fr)] gap-x-3 gap-y-2.5 leading-5">
        <Detail term={t("summaryStatus")}>
          <span className="inline-flex items-center gap-2">
            <span aria-hidden="true" className={cn("size-1.5 rounded-full", statusTone)} />
            {status}
          </span>
        </Detail>
        {triggers.names.length > 0 && (
          <Detail term={t("summaryStartsWhen")}>{triggers.names.join(", ")}</Detail>
        )}
        <Detail term={t("summarySteps")}>{draft?.nodes.length ?? workflow.step_count}</Detail>
        <Detail term={t("summaryLastRun")}>
          {last === undefined ? (
            <span className="text-muted-foreground">{isLoading ? "…" : t("summaryNoRuns")}</span>
          ) : (
            <Link
              href={ROUTES.WORKFLOW_RUN_DETAIL(workflow.id, last.id)}
              className="hover:text-foreground inline-flex items-center gap-2 underline-offset-2 hover:underline"
            >
              <span
                aria-hidden="true"
                className={cn("size-1.5 rounded-full", RUN_DOT[last.status])}
              />
              {when === null ? t("summaryRunOpen") : timeAgo(when, tTime, locale)}
            </Link>
          )}
        </Detail>
        {!isLoading && <Detail term={t("summaryRuns")}>{total}</Detail>}
      </dl>
    </section>
  );
}

function Detail({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="min-w-0 truncate">{children}</dd>
    </>
  );
}
