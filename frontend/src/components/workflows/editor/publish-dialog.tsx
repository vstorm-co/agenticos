"use client";

import { useCallback, useMemo, useState } from "react";
import { UploadCloud } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Label,
  Textarea,
} from "@/components/ui";
import {
  nodeNames,
  problemFieldLabel,
  ProblemsFooter,
} from "@/components/workflows/property-panel/problems";
import type { ValidationProblem } from "@/components/workflows/validation";
import {
  fieldType,
  resolveFieldType,
  schemaTypeToken,
  graphWarnings,
  validateGraph,
  withTableDrift,
} from "@/components/workflows/validation";
import { ApiError, fieldProblems } from "@/lib/api-error";
import { PublishButton } from "@/components/ui/publish-button";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type {
  NodeCatalog,
  NodeDefinition,
  Uuid,
  WorkflowDetail,
  WorkflowGraph,
  WorkflowPublish,
  WorkflowPublished,
} from "@/lib/workflows/types";
import { useWorkflowVersions } from "@/hooks";
import { WebhookSecretDialog } from "@/components/workflows/triggers";
import { triggerNodeOf } from "@/lib/workflows/triggers";
import { deriveScopes, resolveDefinitions } from "@/components/workflows/validation/topology";
import { scopePathTo } from "@/components/workflows/canvas/scope-view";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import { isTableRefusalField } from "@/lib/workflows/table-drift";

import { useLiveChanges } from "./workflow-status";

/**
 * Turn a server field problem into the panel's problem shape.
 *
 * `GraphValidationError` scopes each problem to `nodes.<id>`, `edges.<id>` or
 * `bindings.<index>` - a node's own field after its id, as in
 * `nodes.<id>.config.table`. Resolve a binding against the submitted snapshot.
 */
function toValidationProblem(
  field: string,
  message: string,
  graph: WorkflowGraph | null,
): ValidationProblem {
  const [scope = "", ref = ""] = field.split(".");
  if (scope === "bindings" && /^\d+$/.test(ref)) {
    const binding = graph?.bindings[Number(ref)];
    if (binding && graph?.nodes.some((node) => node.id === binding.target_node_id)) {
      return {
        nodeId: binding.target_node_id,
        edgeId: null,
        field: binding.target_field,
        code: "server-binding",
        message,
      };
    }
  }
  if (scope === "nodes") return { nodeId: ref, edgeId: null, field: null, code: "server", message };
  if (scope === "edges") return { nodeId: null, edgeId: ref, field: null, code: "server", message };
  return { nodeId: null, edgeId: null, field: null, code: "server", message };
}

interface PublishDialogProps {
  /** The workflow being published: which version it makes, and what it changes. */
  workflow: WorkflowDetail;
  /** The node catalog, for the client-side validation mirror. */
  catalog: NodeDefinition[];
  /** `useWorkflow(id).publish.mutateAsync`. */
  publish: (input: WorkflowPublish) => Promise<WorkflowPublished>;
}

/**
 * The publish control.
 *
 * Publishing freezes the current draft as an immutable version. The client-side
 * validation mirror runs first and the confirm is blocked while any problem
 * stands, so an obviously invalid graph never reaches the server. A server
 * refusal — a rule the mirror does not carry, a resource that went away — comes
 * back scoped to a node or edge and is shown through the same problems display
 * the property panel uses; clicking one selects it on the canvas.
 *
 * Publishing is also what switches the draft's trigger on, so the dialog names
 * it; a webhook switched on for the first time comes back with its signing
 * secret, shown here once in the dialog the Trigger sheet's rotate uses.
 */
export function PublishDialog({ workflow, catalog, publish }: PublishDialogProps) {
  const t = useTranslations("workflows");
  // The version that has just gone live, while the button says so.
  const [released, setReleased] = useState<number | null>(null);
  const graph = useWorkflowEditorStore((state) => state.graph);
  const { live, changed } = useLiveChanges(workflow, graph);
  // Newest first: a publish makes the one after it, whichever version is live.
  const { versions } = useWorkflowVersions(workflow.id);
  const next = released ?? (versions[0]?.version ?? 0) + 1;
  const expectedRevision = useWorkflowEditorStore((state) => state.expectedRevision);
  const isDirty = useWorkflowEditorStore((state) => state.isDirty);
  const focusNode = useWorkflowEditorStore((state) => state.focusNode);
  const editNode = useWorkflowEditorStore((state) => state.editNode);
  const setScopePath = useWorkflowEditorStore((state) => state.setScopePath);
  const setConflict = useWorkflowEditorStore((state) => state.setConflict);
  const revealProblems = useWorkflowEditorStore((state) => state.revealProblems);
  const refreshTables = useWorkflowEditorStore((state) => state.refreshTables);
  const tableDrift = useWorkflowEditorStore((state) => state.tableDrift);

  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const finish = useCallback(() => {
    setReleased(null);
    setOpen(false);
  }, []);
  const [serverProblems, setServerProblems] = useState<ValidationProblem[]>([]);
  const [webhooks, setWebhooks] = useState<{ url: string; secret: string }[]>([]);
  const webhook = webhooks[0] ?? null;

  const nodeCatalog: NodeCatalog = useMemo(
    () => ({ items: catalog, total: catalog.length }),
    [catalog],
  );

  const clientProblems = useMemo(
    () =>
      graph === null ? [] : withTableDrift(validateGraph(graph, nodeCatalog, t), tableDrift, t),
    [graph, nodeCatalog, t, tableDrift],
  );

  const trigger = useMemo(() => {
    if (graph === null) return null;
    const node = triggerNodeOf(graph, resolveDefinitions(graph, nodeCatalog));
    return node === null
      ? null
      : (catalog.find((definition) => definition.id === node.definition_id)?.name ?? null);
  }, [graph, nodeCatalog, catalog]);

  const warnings = useMemo(
    () => (graph === null ? [] : graphWarnings(graph, nodeCatalog, t)),
    [graph, nodeCatalog, t],
  );

  const names = useMemo(() => nodeNames(graph, nodeCatalog), [graph, nodeCatalog]);
  const blocked = clientProblems.length > 0;
  const problems = useMemo(() => {
    const issues = blocked ? clientProblems : serverProblems;
    if (graph === null || issues.length === 0) return issues;
    const definitions = resolveDefinitions(graph, nodeCatalog);
    return issues.map((issue) => {
      if (issue.code !== "server-binding" && issue.code !== "binding-incompatible") return issue;
      const binding = graph.bindings.find(
        (item) => item.target_node_id === issue.nodeId && item.target_field === issue.field,
      );
      const ref = binding?.source;
      if (!binding || ref?.kind !== "node_output" || ref.expression != null) return issue;
      const source = definitions.get(ref.node_id);
      const target = definitions.get(binding.target_node_id);
      if (!source || !target) return issue;
      const path = [
        names.get(ref.node_id) ?? ref.node_id,
        ...(ref.field_path.length ? ref.field_path : [ref.port]),
      ].join(" › ");
      const detail = t("bindingTypes", {
        field: problemFieldLabel(target, binding.target_field, t),
        path,
        source: schemaTypeToken(resolveFieldType(source, ref.port, ref.field_path)),
        target: schemaTypeToken(fieldType(target, binding.target_field)),
      });
      return { ...issue, message: [issue.message, detail].join(" ") };
    });
  }, [blocked, clientProblems, serverProblems, graph, nodeCatalog, names, t]);

  // A warning is read where the step is set up: in its loop, with its settings open.
  const openStep = (nodeId: Uuid) => {
    // The loops as the draft holds them now: the graph's stored scopes are the ones
    // last loaded, and a step moved into a loop since would open outside it.
    if (graph !== null) {
      const live = {
        ...graph,
        scopes: deriveScopes(graph, resolveDefinitions(graph, nodeCatalog)),
      };
      setScopePath(scopePathTo(live, nodeId));
    }
    focusNode(nodeId);
    editNode(nodeId, [], graph !== null && problems.length ? { graph, problems } : null);
    setOpen(false);
  };

  const confirm = async () => {
    // Publishing freezes the server's stored draft. While `isDirty` stands, the
    // canvas holds edits the last PATCH has not persisted (an autosave still in
    // its debounce or in flight), so the server draft is older than what the user
    // sees. `markSaved` clears `isDirty` only after a successful save, so
    // `!isDirty` guarantees the stored draft equals the current canvas.
    if (expectedRevision === null || isDirty) return;
    setSubmitting(true);
    setServerProblems([]);
    try {
      const published = await publish({
        note: note.trim() || null,
        expected_revision: expectedRevision,
      });
      setReleased(published.version);
      setNote("");
      const revealed = (published.exposures ?? []).flatMap((exposure) => {
        const secret = published.trigger_secrets?.[exposure.node_instance_id];
        return secret && exposure.webhook_url ? [{ url: exposure.webhook_url, secret }] : [];
      });
      const url = published.exposure?.webhook_url;
      setWebhooks(
        revealed.length
          ? revealed
          : published.webhook_secret && url
            ? [{ url, secret: published.webhook_secret }]
            : [],
      );
    } catch (error) {
      // A `REVISION_CONFLICT` (`409`) means the draft moved on since this editor
      // read it — publishing into a stale revision. It carries the current
      // revision but no field problems, so it would otherwise vanish. Hand it to
      // the shared conflict banner (Keep my changes / Load their version) and close the dialog.
      if (error instanceof ApiError && error.status === 409) {
        const current = error.details?.current_revision;
        if (typeof current === "number") {
          setConflict(current);
          setOpen(false);
          return;
        }
      }
      const problems = fieldProblems(error);
      // A table changed or went away since the editor last read it: read it
      // again, so the steps it safely can are updated and the rest show why.
      const tables = problems.some(({ field }) => isTableRefusalField(field, graph));
      if (tables) refreshTables();
      setServerProblems(
        problems.map((problem) => toValidationProblem(problem.field, problem.message, graph)),
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          // Trying to publish is when every missing value is worth saying.
          if (next) revealProblems();
          setOpen(next);
        }}
      >
        <DialogTrigger asChild>
          <Button size="sm" disabled={isDirty}>
            <UploadCloud className="h-4 w-4" aria-hidden />
            {t("publish")}
          </Button>
        </DialogTrigger>
        <DialogContent data-workflow-fields className={cn(DIALOG_FORM, DIALOG_SCROLL)}>
          <DialogHeader>
            <DialogTitle>{t("publishTitleVersion", { version: next })}</DialogTitle>
            <DialogDescription>{t("publishDescription")}</DialogDescription>
          </DialogHeader>

          <div className="space-y-2">
            <Label htmlFor="workflow-publish-note">{t("publishNoteLabel")}</Label>
            <Textarea
              id="workflow-publish-note"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder={t("publishNotePlaceholder")}
              rows={3}
            />
          </div>

          <p className="text-muted-foreground text-xs">
            {trigger === null ? t("publishStartsByHand") : t("publishTrigger", { trigger })}
          </p>
          {live !== null && !changed && released === null && (
            <p className="bg-muted text-muted-foreground rounded-md px-3 py-2 text-xs">
              {t("publishNothingChanged", { version: live })}
            </p>
          )}
          {clientProblems.length > 0 && (
            <p className="text-muted-foreground text-xs">{t("publishBlocked")}</p>
          )}
          {isDirty && <p className="text-muted-foreground text-xs">{t("publishSaving")}</p>}
          {!blocked && warnings.length > 0 && (
            <div className="text-warning space-y-1 text-xs">
              <p>{t("publishWarnings")}</p>
              <ul className="space-y-1">
                {warnings.map((warning, index) => (
                  <li key={index}>
                    <button
                      type="button"
                      className="text-left underline-offset-2 hover:underline"
                      onClick={() => openStep(warning.nodeId!)}
                    >
                      {t("publishWarningAt", {
                        step: names.get(warning.nodeId!) ?? "",
                        warning: warning.message,
                      })}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <ProblemsFooter problems={problems} names={names} onSelectNode={openStep} defaultOpen />

          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setOpen(false)}
              disabled={submitting || released !== null}
            >
              {t("publishCancel")}
            </Button>
            <PublishButton
              publishing={submitting}
              live={released}
              onSettled={finish}
              onClick={() => void confirm()}
              disabled={blocked || isDirty}
            >
              {t("publishConfirm")}
            </PublishButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {webhook !== null && released === null && (
        <WebhookSecretDialog
          url={webhook.url}
          secret={webhook.secret}
          onClose={() => setWebhooks((current) => current.slice(1))}
        />
      )}
    </>
  );
}
