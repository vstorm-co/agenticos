"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { ChatPanel } from "./chat-panel";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetClose } from "@/components/ui";
import { Pin, Play } from "lucide-react";
import { pinEdited } from "@/lib/workflows/step-settings";
import { useTranslations } from "next-intl";

import { Button, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { StartRunDialog } from "@/components/workflows/runs/start-run-dialog";
import { testProblems } from "@/components/workflows/validation";
import { useWorkflowRuns } from "@/hooks";
import { keptInput, holdsFileRef, triggerPin } from "@/lib/workflows/test-input";
import {
  BY_HAND_TRIGGERS,
  declaredFields,
  declaredInputSchema,
  sampleRunInput,
  entryNodes,
  entryGraph,
  FORM_TRIGGER,
  CHAT_TRIGGER,
} from "@/lib/workflows/triggers";
import type { NodeDefinition } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

interface StartRequest {
  input: Record<string, unknown>;
  entry_node_id?: string;
  files?: Record<string, File[]>;
}

interface RunButtonProps {
  workflowId: string;
  catalog: NodeDefinition[];
  /** A test run was admitted: the editor shows it on the canvas. */
  onStarted: (runId: string) => void;
}

/**
 * **Run** - a test run of the draft, from the editor, the way a builder tries
 * what they just built. `Ctrl`/`Cmd` + `Enter` does the same.
 *
 * A draft with declared input fields asks for them first; any other starts at
 * once, with the input its trigger would hand on. It waits while an edit is
 * still saving - the run executes the saved draft - and says why it cannot run
 * while the draft has problems.
 *
 * The dialog can keep the input it was given: it is pinned on the trigger, and
 * Test draft then starts with it without asking. A pin replaces the trigger's
 * output in a test run, so it is written - and saved - before the run starts,
 * never read back from it.
 */
export function RunButton({ workflowId, catalog, onStarted }: RunButtonProps) {
  const router = useRouter();
  const [chatOpen, setChatOpen] = useState(false);
  const t = useTranslations("pages.workflows");
  const tw = useTranslations("workflows");
  const graph = useWorkflowEditorStore((state) => state.graph);
  const isDirty = useWorkflowEditorStore((state) => state.isDirty);
  const revealProblems = useWorkflowEditorStore((state) => state.revealProblems);
  const watchRun = useWorkflowEditorStore((state) => state.watchRun);
  const tableDrift = useWorkflowEditorStore((state) => state.tableDrift);
  const stepData = useWorkflowEditorStore((state) => state.stepData);
  const updateNodeDetails = useWorkflowEditorStore((state) => state.updateNodeDetails);
  const [asking, setAsking] = useState(false);
  // The entry the dialog opens on when it was opened to change one's kept input.
  const [focusEntry, setFocusEntry] = useState<string | undefined>(undefined);
  // A start that waits for the draft to be saved with the pin it just changed.
  const [pending, setPending] = useState<StartRequest | null>(null);
  const { start } = useWorkflowRuns(workflowId, asking, { startFeedback: "inline" });

  const problems = useMemo(() => {
    if (graph === null) return [];
    const index = { items: catalog, total: catalog.length };
    const entries = entryNodes(graph);
    if (!entries.length) return testProblems(graph, index, tableDrift, tw);
    // Let authors choose a working trigger even while another branch is incomplete.
    const all = entries.map((entry) =>
      testProblems(entryGraph(graph, entry.id), index, tableDrift, tw),
    );
    return all.some((branch) => branch.length === 0) ? [] : all.flat();
  }, [graph, catalog, tw, tableDrift]);
  const fields = declaredFields(graph);
  const inputSchema = declaredInputSchema(graph);
  const entries =
    graph === null
      ? []
      : entryNodes(graph).map((node) => {
          const branch = entryGraph(graph, node.id);
          return {
            id: node.id,
            triggerId: node.definition_id,
            // What a test last handed on from this trigger, or what is kept for it.
            ...(BY_HAND_TRIGGERS.has(node.definition_id)
              ? {
                  lastInput: keptInput(node.pinned_output) ?? keptInput(stepData[node.id]?.output),
                  kept: keptInput(node.pinned_output) !== null,
                }
              : {}),
            name:
              node.label ??
              catalog.find((definition) => definition.id === node.definition_id)?.name ??
              node.definition_id,
            fields: declaredFields(branch),
            inputSchema: declaredInputSchema(branch),
            sample: sampleRunInput(branch),
          };
        });
  // Steps with pinned test data hand on that data instead of running: the
  // builder should know before starting a test run that some will.
  const pinnedCount =
    graph?.nodes.filter((node) => !node.disabled && node.pinned_output != null).length ?? 0;
  const pinnedEdited = graph?.nodes.some((node) => pinEdited(graph, node)) ?? false;
  const empty = graph === null || graph.nodes.length === 0;
  const blocked = empty || problems.length > 0 || isDirty || start.isPending;

  const entryNode = graph?.nodes.find((node) => node.id === graph.entry_node_id);
  const single = entries.length === 1 ? (entries[0] ?? null) : null;
  // A trigger that takes its input by hand has a pin only if the input was kept - or typed in by hand.
  const handPinned = single?.kept !== undefined && entryNode?.pinned_output != null;

  const begin = (
    input: Record<string, unknown>,
    entry_node_id?: string,
    files?: Record<string, File[]>,
    onRefused?: () => void,
    onSettled?: () => void,
  ) =>
    start.mutate(
      {
        workflow_id: workflowId,
        mode: "test",
        input,
        files,
        ...(entry_node_id ? { entry_node_id } : {}),
      },
      {
        onSuccess: (run) => {
          setAsking(false);
          watchRun(run.id);
          onStarted(run.id);
        },
        ...(onRefused ? { onError: onRefused } : {}),
        ...(onSettled ? { onSettled } : {}),
      },
    );
  const close = (open: boolean) => {
    setAsking(open);
    if (!open) {
      setPending(null);
      setFocusEntry(undefined);
    }
  };
  // The dialog's start: the pin follows the box, and the run follows the saved pin.
  const submit = ({ input, entry_node_id, files, keep }: StartRequest & { keep?: boolean }) => {
    const target = graph?.nodes.find((node) => node.id === (entry_node_id ?? graph.entry_node_id));
    const current = target?.pinned_output ?? null;
    let changed = false;
    if (target !== undefined && keep === true) {
      const next = triggerPin(input);
      // Kept again, the input is current: a stale digest is re-stamped even if the data is the same.
      if (
        JSON.stringify(current) !== JSON.stringify(next) ||
        (graph !== null && pinEdited(graph, target))
      ) {
        updateNodeDetails(target.id, { pinned_output: next });
        changed = true;
      }
    } else if (target !== undefined && keep === false && keptInput(current) !== null) {
      updateNodeDetails(target.id, { pinned_output: null });
      changed = true;
    }
    if (changed) setPending({ input, entry_node_id, files });
    else begin(input, entry_node_id, files);
  };
  // The run executes the saved draft, so a changed pin has to be saved first. The
  // request is started once, however often this renders before the run settles.
  const started = useRef<StartRequest | null>(null);
  useEffect(() => {
    if (pending === null || isDirty || started.current === pending) return;
    started.current = pending;
    begin(pending.input, pending.entry_node_id, pending.files, undefined, () => setPending(null));
  });
  const run = () => {
    revealProblems();
    if (blocked) return;
    const entry = graph?.nodes.find((node) => node.id === graph.entry_node_id);
    if (entries.length === 1 && entry?.definition_id === FORM_TRIGGER) {
      router.push(`/workflows/${workflowId}/form-preview?entry=${encodeURIComponent(entry.id)}`);
      return;
    }
    if (entries.length === 1 && entry?.definition_id === CHAT_TRIGGER) {
      setChatOpen(true);
      return;
    }
    if (handPinned) {
      // A test run's pin replaces its trigger's output, so the kept input is what to send:
      // admission still checks it against the declared fields. Anything else asks.
      const kept = keptInput(entryNode?.pinned_output);
      if (kept !== null && !holdsFileRef(kept))
        begin(kept, undefined, undefined, () => setAsking(true));
      else setAsking(true);
      return;
    }
    if (fields.length > 0 || inputSchema !== null || entries.length > 1) setAsking(true);
    else begin(sampleRunInput(graph));
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // A field that answers Ctrl+Enter itself - saving what was typed in it -
      // has taken the key.
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.defaultPrevented) {
        event.preventDefault();
        run();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const reason = empty
    ? t("runNeedsSteps")
    : problems.length > 0
      ? t("runBlockedByProblems", { count: problems.length })
      : isDirty
        ? tw("publishSaving")
        : t("runHint");

  return (
    <>
      <Button variant="outline" onClick={run} disabled={blocked} title={reason}>
        <Play aria-hidden="true" className="h-4 w-4" />
        {t("runDraft")}
      </Button>
      {pinnedCount > 0 && (
        <Popover>
          <PopoverTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              className="text-muted-foreground h-8 gap-1.5 px-2 text-xs tabular-nums"
              aria-label={t("runPinnedCount", { count: pinnedCount })}
              data-pinned-steps
            >
              <Pin aria-hidden="true" className="size-3.5" />
              <span aria-hidden="true">{pinnedCount}</span>
            </Button>
          </PopoverTrigger>
          <PopoverContent align="end" className="w-72 space-y-1.5 text-sm">
            <p className="font-medium">{t("runPinnedCount", { count: pinnedCount })}</p>
            <p className="text-muted-foreground">{t("runPinnedHint")}</p>
            {pinnedEdited && (
              <p className="text-xs text-amber-600 dark:text-amber-400">{t("runPinnedEdited")}</p>
            )}
            {entries
              .filter((entry) => entry.kept === true)
              .map((entry) => (
                <Button
                  key={entry.id}
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={isDirty || start.isPending}
                  onClick={() => {
                    setFocusEntry(entry.id);
                    setAsking(true);
                  }}
                >
                  {t("runChangeTestInput")}
                  {entries.length > 1 && (
                    <span className="text-muted-foreground font-normal">{entry.name}</span>
                  )}
                </Button>
              ))}
          </PopoverContent>
        </Popover>
      )}
      <Sheet open={chatOpen} onOpenChange={setChatOpen}>
        <SheetContent
          data-workflow-fields
          side="right"
          className="flex w-full flex-col sm:max-w-xl"
        >
          <SheetHeader>
            <SheetTitle>{tw("chatPanelTitle")}</SheetTitle>
            <SheetClose onClick={() => setChatOpen(false)} />
          </SheetHeader>
          <div className="min-h-0 flex-1 p-4">
            <ChatPanel
              workflowId={workflowId}
              blocked={blocked ? reason : null}
              onStarted={onStarted}
            />
          </div>
        </SheetContent>
      </Sheet>
      {asking && (
        <StartRunDialog
          open
          onOpenChange={close}
          canRunLive={false}
          canTest
          busy={start.isPending}
          waiting={pending !== null && isDirty}
          error={start.error}
          onInputChange={start.reset}
          testFields={fields}
          testInputSchema={inputSchema}
          sampleInput={sampleRunInput(graph)}
          entries={entries.length > 1 ? entries : []}
          initialEntryId={focusEntry}
          lastInput={single?.lastInput ?? null}
          testTriggerId={single?.triggerId}
          offerKeep={single?.kept !== undefined}
          keepChecked={single?.kept === true}
          uploads
          onStart={submit}
        />
      )}
    </>
  );
}
