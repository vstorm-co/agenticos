"use client";

import { useMemo, useState } from "react";
import { placeholderText } from "@/lib/workflows/template-text";
import { FlaskConical, GripVertical, Pencil, Pin, PinOff, Unplug } from "lucide-react";
import { pinEdited } from "@/lib/workflows/step-settings";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { LiveSample, PasteSample } from "@/components/event-sources/live-sample";
import {
  Badge,
  Button,
  ConfirmDialog,
  MoreOptions,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  Spinner,
  Textarea,
} from "@/components/ui";
import { JsonFormatButton, JsonProblemMessage } from "@/components/ui/json-problem-message";
import { nodeNames } from "@/components/workflows/property-panel/problems";
import { NodeTile } from "@/components/workflows/node-tile";
import { StartRunDialog } from "@/components/workflows/runs/start-run-dialog";
import { availableSourceNodes, testProblems } from "@/components/workflows/validation";
import { useWorkflowRuns, useWorkflowTable } from "@/hooks";
import type { EventSample } from "@/lib/event-sources-api";
import {
  MAX_PINNED_BYTES,
  earlierSteps,
  isInsideALoop,
  jsonBytes,
  knownInput,
  stepTestOutputs,
  stepDataAt,
  testEntryGraph,
} from "@/lib/workflows/step-data";
import { effectiveDefinition } from "@/lib/workflows/ports";
import {
  WEBHOOK_TRIGGER,
  declaredFields,
  declaredInputSchema,
  sampleRunInput,
} from "@/lib/workflows/triggers";
import type { NodeDefinition, NodeInstance, WorkflowGraph } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { ApprovalVerdict } from "./approval-verdict";
import { DataView, DeclaredOutput, fieldDrag } from "./data-view";
import { StepTestRun } from "./step-test-run";
import { WebhookListener } from "./webhook-listener";

function Pane({
  title,
  whole,
  actions,
  children,
}: {
  title: string;
  whole?: { id: string; names: ReadonlyMap<string, string> };
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const t = useTranslations("workflows");
  return (
    <section aria-label={title} className="flex min-h-0 flex-col">
      <div className="flex min-h-8 items-center justify-between gap-2 pb-2">
        <h3
          {...(whole &&
            fieldDrag(whole.id, [], "object", placeholderText(whole.id, [], whole.names)))}
          title={whole && t("dataWholeOutput")}
          className="text-muted-foreground flex items-center gap-1 text-xs font-medium tracking-wide uppercase [&[draggable=true]]:cursor-grab"
        >
          {whole && <GripVertical className="size-3.5" aria-hidden />}
          {title}
        </h3>
        {actions}
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">{children}</div>
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return (
    <p className="border-border text-muted-foreground rounded-lg border border-dashed px-3 py-6 text-center text-xs">
      {children}
    </p>
  );
}

/**
 * What a step reads: the data a step before it handed on the last time a test
 * run reached it - the step just before it at first, and any earlier one it may
 * read from picked above, as n8n's Input pane does. A field of any of them can
 * be dragged onto a parameter.
 */
export function InputPane({
  graph,
  catalog,
  node,
  names,
  readOnly = false,
}: {
  graph: WorkflowGraph;
  /** Where a step with no data yet finds the fields it declares. */
  catalog: NodeDefinition[];
  node: NodeInstance;
  names: Map<string, string>;
  /** A run's view: what that run's steps handed on, whatever is pinned on them. */
  readOnly?: boolean;
}) {
  const t = useTranslations("workflows");
  const stepData = useWorkflowEditorStore((state) => state.stepData);
  const iterationData = useWorkflowEditorStore((state) => state.iterationData);
  const iteration = useWorkflowEditorStore((state) => state.editingIteration);
  const steps = useMemo(
    () =>
      earlierSteps(
        graph,
        node.id,
        availableSourceNodes(graph, { items: catalog, total: catalog.length }, node.id),
      ),
    [graph, catalog, node.id],
  );
  const [picked, setPicked] = useState<string | null>(null);
  // A pick another step was shown with does not carry over: the nearest one does.
  const source = picked !== null && steps.includes(picked) ? picked : steps[0];
  /** The step's catalog entry, with the ports this instance has. */
  const declared = (id: string) => {
    const instance = graph.nodes.find((candidate) => candidate.id === id);
    const definition = catalog.find(
      (entry) =>
        entry.id === instance?.definition_id && entry.version === instance.definition_version,
    );
    return instance && definition ? effectiveDefinition(instance, definition) : null;
  };
  /** A step as the picker and the heading draw it: its tile and its name. */
  const stepLabel = (id: string, draggable = false) => {
    const instance = graph.nodes.find((candidate) => candidate.id === id);
    return (
      // `!flex`: inside a Select's trigger, its `[&>span]:line-clamp-1` would
      // stack the tile over the name.
      <span
        {...(draggable && fieldDrag(id, [], "object", placeholderText(id, [], names)))}
        className="!flex min-w-0 items-center gap-2 text-sm font-medium [&[draggable=true]]:cursor-grab"
      >
        <NodeTile
          definitionId={instance?.definition_id ?? ""}
          category={declared(id)?.category ?? ""}
          className="size-6 rounded-md"
          iconClassName="size-3.5"
        />
        <span className="truncate">{names.get(id) ?? id}</span>
      </span>
    );
  };

  if (source === undefined) {
    return (
      <Pane title={t("stepInput")}>
        <div className="border-border flex flex-col items-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center">
          <Unplug aria-hidden="true" className="text-muted-foreground size-5" />
          <p className="text-sm font-medium">{t("stepInputUnconnected")}</p>
          <p className="text-muted-foreground text-xs">{t("stepInputUnconnectedHint")}</p>
        </div>
      </Pane>
    );
  }

  const instance = graph.nodes.find((candidate) => candidate.id === source);
  const pinned = readOnly ? null : instance?.pinned_output;
  const output = pinned ?? stepDataAt(stepData, iterationData, source, iteration)?.output ?? null;
  const definition = declared(source);
  const known = output !== null || (definition?.ports ?? []).some((port) => port.kind === "output");

  return (
    <Pane title={t("stepInput")} whole={readOnly || !known ? undefined : { id: source, names }}>
      {/* A run's view has no parameters to drag onto. */}
      {!readOnly && known && <p className="text-muted-foreground text-xs">{t("dataDragHint")}</p>}
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          {steps.length > 1 ? (
            <Select value={source} onValueChange={setPicked}>
              <SelectTrigger aria-label={t("stepInputSource")} className="h-9 min-w-0 flex-1">
                {stepLabel(source)}
              </SelectTrigger>
              <SelectContent>
                {steps.map((id) => (
                  <SelectItem key={id} value={id}>
                    {stepLabel(id)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            stepLabel(source, !readOnly && known)
          )}
          {pinned != null && <Badge variant="outline">{t("stepPinned")}</Badge>}
        </div>
        {output === null ? (
          <DeclaredOutput
            definition={definition}
            source={source}
            names={names}
            intro={t("dataDeclared")}
            fallback={<Empty>{t("stepNoDataYet")}</Empty>}
          />
        ) : (
          <StepDataView node={instance} value={output} source={source} names={names} />
        )}
      </div>
    </Pane>
  );
}

/** The table a step reads or writes, from its `table` setting. */
function tableIdOf(node: NodeInstance | undefined): string | null {
  const ref = node?.config.table;
  return typeof ref === "object" &&
    ref !== null &&
    "table_id" in ref &&
    typeof ref.table_id === "string"
    ? ref.table_id
    : null;
}

/** A step's data, a table step's in its table's column order. */
function StepDataView({
  node,
  value,
  source,
  names,
}: {
  node: NodeInstance | undefined;
  value: Record<string, unknown>;
  source: string;
  names: ReadonlyMap<string, string>;
}) {
  const { table } = useWorkflowTable(tableIdOf(node));
  const order = useMemo(
    () => table?.columns.flatMap((column) => [column.label, column.id]) ?? [],
    [table],
  );
  return <DataView value={value} source={source} names={names} order={order} />;
}

/**
 * What a step hands on: its pinned data, or what it handed on the last time a
 * test run reached it - with **Test step** to run it alone on what the steps
 * before it are known to hand on, and pinning, so a test run uses the data
 * instead of calling the step again.
 */
export function OutputPane({
  workflowId,
  catalog,
  graph,
  node,
  definition,
  readOnly = false,
}: {
  /** A run's view: what the step handed on in that run, with nothing to test or pin. */
  readOnly?: boolean;
  workflowId: string;
  catalog: NodeDefinition[];
  graph: WorkflowGraph;
  node: NodeInstance;
  definition: NodeDefinition;
}) {
  const t = useTranslations("workflows");
  const tp = useTranslations("pages.workflows");
  const names = useMemo(
    () => nodeNames(graph, { items: catalog, total: catalog.length }),
    [graph, catalog],
  );
  const tableDrift = useWorkflowEditorStore((state) => state.tableDrift);
  const stepData = useWorkflowEditorStore((state) => state.stepData);
  const iterationData = useWorkflowEditorStore((state) => state.iterationData);
  const iteration = useWorkflowEditorStore((state) => state.editingIteration);
  const isDirty = useWorkflowEditorStore((state) => state.isDirty);
  const testingNodeId = useWorkflowEditorStore((state) => state.testingNodeId);
  const lastStepTest = useWorkflowEditorStore((state) => state.lastStepTest);
  const watchRun = useWorkflowEditorStore((state) => state.watchRun);
  const revealProblems = useWorkflowEditorStore((state) => state.revealProblems);
  const editNode = useWorkflowEditorStore((state) => state.editNode);
  const updateNodeDetails = useWorkflowEditorStore((state) => state.updateNodeDetails);
  const [confirming, setConfirming] = useState(false);
  const [asking, setAsking] = useState(false);
  const { start } = useWorkflowRuns(workflowId, asking, { startFeedback: "inline" });
  const [draft, setDraft] = useState<string | null>(null);
  // Why the editor's text cannot be saved: not JSON (said with its position as typed), or a rule it breaks.
  const [draftProblem, setDraftProblem] = useState<{ json: true } | { text: string } | null>(null);
  // The start a test admits from: the first entry (default first) whose branch
  // reaches this step, matching the backend's choice when no entry is named.
  const branch = useMemo(() => testEntryGraph(graph, node.id), [graph, node.id]);

  const problems = useMemo(
    () =>
      branch === null
        ? []
        : testProblems(branch, { items: catalog, total: catalog.length }, tableDrift, t),
    [branch, catalog, t, tableDrift],
  );
  const { outputs, rerun } = useMemo(
    () =>
      branch === null || readOnly
        ? { outputs: {}, rerun: [] }
        : stepTestOutputs(branch, node.id, stepData),
    [branch, node.id, readOnly, stepData],
  );
  const data = stepDataAt(stepData, iterationData, node.id, iteration);
  const pinned = readOnly ? null : (node.pinned_output ?? null);
  const testing = testingNodeId === node.id || start.isPending;
  const canPin = !readOnly && definition.kind !== "control";
  const blocked = isInsideALoop(graph, node.id)
    ? t("stepTestInsideALoop")
    : branch === null
      ? t("stepTestNotReachable")
      : problems.length > 0
        ? tp("runBlockedByProblems", { count: problems.length })
        : isDirty
          ? t("publishSaving")
          : null;

  const test = (input: Record<string, unknown>) => {
    // A parked step can be valid without an entry reaching it. Keep this guard
    // as well as the disabled button if the graph changes during confirmation.
    if (branch === null) return;
    start.mutate(
      {
        workflow_id: workflowId,
        entry_node_id: branch.entry_node_id,
        mode: "test",
        input,
        step: { node_id: node.id, outputs },
      },
      {
        onSuccess: (run) => {
          setAsking(false);
          watchRun(run.id, node.id);
        },
      },
    );
  };
  const begin = () => {
    if (branch === null) return;
    const input = knownInput(branch, stepData);
    if (input !== null) test(input);
    else if (declaredFields(branch).length > 0 || declaredInputSchema(branch) !== null)
      setAsking(true);
    else test(sampleRunInput(branch));
  };
  const writes = definition.effect_kind === "write";
  const ask = () => (writes || rerun.length > 0 ? setConfirming(true) : begin());
  const pinWebhookSample = (delivery: EventSample) => {
    updateNodeDetails(node.id, {
      pinned_output: { body: delivery.body, delivery_id: delivery.delivery_id },
    });
    toast.success(t("webhookTestCaught"));
  };

  const save = () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(draft as string);
    } catch {
      setDraftProblem({ json: true });
      return;
    }
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      setDraftProblem({ text: t("stepPinNotObject") });
      return;
    }
    if (jsonBytes(parsed) > MAX_PINNED_BYTES) {
      setDraftProblem({ text: t("stepPinTooLarge", { limit: MAX_PINNED_BYTES }) });
      return;
    }
    updateNodeDetails(node.id, { pinned_output: parsed as Record<string, unknown> });
    setDraft(null);
  };
  const edit = (value: Record<string, unknown> | null) => {
    setDraftProblem(null);
    setDraft(JSON.stringify(value ?? {}, null, 2));
  };

  const shown = pinned ?? data?.output ?? null;
  // How the step failed in the last run: a node's own failure, not a refusal.
  const failed = data?.error;
  return (
    <Pane
      title={t("stepOutput")}
      whole={readOnly ? undefined : { id: node.id, names }}
      actions={
        readOnly ? undefined : (
          <div className="flex items-center gap-1.5">
            {lastStepTest?.nodeId === node.id && (
              <StepTestRun runId={lastStepTest.runId} nodeId={node.id} />
            )}
            <Button
              size="sm"
              // The one thing to do while nothing has been seen yet.
              variant={shown === null && failed == null ? "default" : "outline"}
              disabled={blocked !== null || testing}
              title={blocked ?? t("stepTestHint")}
              onClick={ask}
            >
              {testing ? <Spinner className="size-3.5" /> : <FlaskConical className="size-3.5" />}
              {t("stepTest")}
            </Button>
          </div>
        )
      }
    >
      {draft !== null ? (
        <div className="space-y-2">
          <Textarea
            aria-label={t("stepPinEditor")}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            className="min-h-60 font-mono text-base md:text-xs"
          />
          {draftProblem !== null && "json" in draftProblem && <JsonProblemMessage text={draft} />}
          {draftProblem !== null && "text" in draftProblem && (
            <p className="text-destructive text-xs">{draftProblem.text}</p>
          )}
          <div className="flex justify-end gap-2">
            <JsonFormatButton text={draft} onFormat={setDraft} />
            <Button size="sm" variant="ghost" onClick={() => setDraft(null)}>
              {t("stepPinCancel")}
            </Button>
            <Button size="sm" onClick={save}>
              {t("stepPinSave")}
            </Button>
          </div>
        </div>
      ) : (
        <>
          {!readOnly &&
            definition.id === WEBHOOK_TRIGGER &&
            (typeof node.config.source_id === "string" ? (
              <LiveSample
                key={`${node.id}:${node.config.source_id}`}
                sourceId={node.config.source_id}
                onSample={pinWebhookSample}
              />
            ) : node.config.require_source === true ? (
              <PasteSample onSample={pinWebhookSample} />
            ) : (
              <WebhookListener
                workflowId={workflowId}
                onCaught={(delivery) => {
                  updateNodeDetails(node.id, { pinned_output: delivery });
                  toast.success(t("webhookTestCaught"));
                }}
              />
            ))}
          {pinned !== null && (
            <p className="bg-muted text-muted-foreground rounded-md px-2.5 py-1.5 text-xs">
              {t("stepPinnedHint")}
            </p>
          )}
          {pinned === null && failed != null && (
            <div className="border-destructive/30 bg-destructive/5 text-destructive rounded-md border px-2.5 py-1.5 text-xs">
              {failed.code}: {failed.message}
            </div>
          )}
          {!readOnly && problems.length > 0 && (
            <Button
              variant="link"
              size="sm"
              className="h-auto px-0 text-xs"
              onClick={() => {
                revealProblems();
                const first =
                  problems.find((problem) => problem.nodeId === node.id) ??
                  problems.find((problem) => problem.nodeId !== null);
                if (first?.nodeId) editNode(first.nodeId);
              }}
            >
              {t("stepReviewSetup")}
            </Button>
          )}
          {readOnly && data?.approval !== undefined && (
            <ApprovalVerdict approval={data.approval} output={data.output} />
          )}
          {shown === null ? (
            failed == null && (
              <MoreOptions label={t("stepOutputFields")}>
                <DeclaredOutput
                  definition={effectiveDefinition(node, definition)}
                  source={node.id}
                  names={names}
                  intro={t("stepOutputDeclared")}
                  fallback={<Empty>{t("stepOutputNone")}</Empty>}
                />
              </MoreOptions>
            )
          ) : (
            <StepDataView node={node} value={shown} source={node.id} names={names} />
          )}
          {canPin && (
            <div className="flex flex-wrap gap-2">
              {pinned !== null ? (
                <>
                  {pinEdited(graph, node) && (
                    <p className="text-xs text-amber-600 dark:text-amber-400">
                      {t("stepPinEdited")}
                    </p>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => edit(pinned)}>
                    <Pencil className="size-3.5" />
                    {t("stepPinEdit")}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => updateNodeDetails(node.id, { pinned_output: null })}
                  >
                    <PinOff className="size-3.5" />
                    {t("stepUnpin")}
                  </Button>
                </>
              ) : (
                <>
                  {data?.output != null && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        updateNodeDetails(node.id, {
                          pinned_output: data.output,
                          ...(data.settings ? { pin_digest: data.settings } : {}),
                        })
                      }
                    >
                      <Pin className="size-3.5" />
                      {t("stepPin")}
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => edit(data?.output ?? null)}>
                    <Pencil className="size-3.5" />
                    {t("stepPinWrite")}
                  </Button>
                </>
              )}
            </div>
          )}
        </>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={writes ? t("stepTestWriteTitle") : t("stepTest")}
        description={[
          writes && t("stepTestWriteDescription"),
          rerun.length > 0 &&
            t("stepTestRerun", { steps: rerun.map((id) => names.get(id) ?? id).join(", ") }),
        ]
          .filter(Boolean)
          .join(" ")}
        confirmLabel={t("stepTest")}
        onConfirm={() => {
          setConfirming(false);
          begin();
        }}
      />
      {asking && (
        <StartRunDialog
          open
          onOpenChange={setAsking}
          canRunLive={false}
          canTest
          busy={start.isPending}
          error={start.error}
          onInputChange={start.reset}
          testFields={declaredFields(branch)}
          testInputSchema={declaredInputSchema(branch)}
          onStart={({ input }) => test(input)}
        />
      )}
    </Pane>
  );
}
