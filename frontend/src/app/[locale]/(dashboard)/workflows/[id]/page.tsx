"use client";

import { use, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  Download,
  Eye,
  History,
  MoreHorizontal,
  Pencil,
  ScrollText,
  Settings2,
  Zap,
} from "lucide-react";
import { WorkflowIcon as Workflow } from "@/components/icons/product-icons";
import { ExportResourceDialog } from "@/components/portability/resource-export-dialog";
import { useTranslations } from "next-intl";

import { ErrorState } from "@/components/states";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ResourceIcon, ResourceIconPicker } from "@/components/ui/resource-icon";
import { PageHeader } from "@/components/dashboard/page-header";
import { FindingActions, FindingBadge, UsageCard } from "@/components/housekeeping";
import { SharingPanel } from "@/components/sharing/sharing-panel";
import { LiveRun, LiveRunStop, StaleRun, WorkflowCanvas } from "@/components/workflows/canvas";
import {
  ConflictBanner,
  DebugRun,
  DraftAutosave,
  PublishDialog,
  WorkflowSettingsForm,
  RunButton,
  VersionHistory,
  WorkflowSummary,
  useRestoreVersion,
} from "@/components/workflows/editor";
import { TriggerPanel } from "@/components/workflows/triggers";
import { NodeEditorDialog, StepDataFeed } from "@/components/workflows/node-editor";
import {
  Button,
  FormField,
  Input,
  Label,
  Textarea,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  ListCard,
  ListCardEmpty,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import {
  useNodeCatalog,
  useUrlState,
  useWorkflow,
  useWorkflowActions,
  useWorkflowExport,
  useWorkflowTableDrift,
} from "@/hooks";
import { TagsEditor } from "@/components/workflows/tags-editor";
import { ActiveSwitch } from "@/components/workflows/editor/active-switch";
import { WorkflowStatus } from "@/components/workflows/editor/workflow-status";
import {
  DeleteWorkflowDialog,
  useWorkflowReviewActions,
} from "@/components/workflows/workflow-review";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { stillApplies } from "@/lib/housekeeping-api";
import {
  WorkflowEditorLoading,
  WORKFLOW_EDITOR_CANVAS,
  WORKFLOW_EDITOR_LAYOUT,
} from "@/components/workflows/editor/editor-loading";
import { ROUTES } from "@/lib/constants";
import type { WorkflowGraph } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores";

interface PageProps {
  params: Promise<{ id: string }>;
}

const WORKFLOW_TYPES = ["workflow"] as const;

/** The graph a workflow nobody has edited starts from, since its `draft_graph` is null. */
const EMPTY_GRAPH: WorkflowGraph = {
  entry_node_id: "",
  nodes: [],
  edges: [],
  bindings: [],
  scopes: [],
};

/**
 * The workflow editor shell — the canvas across the page's whole width, a step's
 * settings in a dialog over it, the publish control, conflict banner and version
 * history.
 *
 * It loads the workflow (`WorkflowDetail`, carrying `draft_graph`/`draft_revision`)
 * and the node catalog into TanStack Query and hands the coordination facts
 * (`workflowId`, `draft_revision`) to the editor store; the graph itself lives in
 * the store, seeded once per workflow. The editor tree is keyed on the workflow id
 * so a switch remounts it, and the store bumps its generation on every `load`.
 *
 * The seed is deliberately once-per-id: autosave's own success invalidates the
 * detail query, and reseeding the store from that background refetch would throw
 * away edits made while the save was in flight. The store's revision is advanced
 * by autosave, not by the refetch.
 *
 * A caller who may not edit this workflow gets a read-only editor: the canvas
 * renders with `readOnly`, a step's dialog opens read-only, and the edit chrome —
 * **Add step**, the autosave/publish actions and the conflict banner — is not
 * rendered at all, so no autosave fires to 404. Whether they may is the workflow's own `can_edit`,
 * resolved server-side: a role's `workflows:edit` says nothing about *this*
 * workflow - a builder views every one and edits only their own and shared ones,
 * and a grant widens a role for one - and an archived workflow is read-only for
 * everybody. This is the "not rendered, then refused" rule: never show a control
 * the server would refuse. Every write is still re-checked server-side.
 *
 * An editor can switch to **View only** for the same read-only editor. Autosave,
 * the conflict banner and the step data feed stay mounted through it, so an edit
 * still being saved when the switch is made is not dropped.
 */
export default function WorkflowEditorPage({ params }: PageProps) {
  const { id } = use(params);
  const t = useTranslations("pages.workflows");
  const tSharing = useTranslations("sharing");
  const {
    workflow,
    isLoading,
    error: workflowError,
    refetch: refetchWorkflow,
    saveDraft,
    publish,
    restore,
  } = useWorkflow(id);
  const actions = useWorkflowActions();
  const exporting = useWorkflowExport();
  const router = useRouter();
  const reviewActions = useWorkflowReviewActions();
  const suggestions = useHousekeepingFindings(WORKFLOW_TYPES);
  const [deleting, setDeleting] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const tPortability = useTranslations("portability");
  const restoreVersion = useRestoreVersion(restore.mutateAsync);
  const {
    nodes,
    isLoading: catalogLoading,
    error: catalogError,
    refetch: refetchCatalog,
  } = useNodeCatalog();
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const readError = workflowError ?? catalogError;
  const retryRead = () => {
    void refetchWorkflow();
    void refetchCatalog();
  };
  const canEdit = workflow?.can_edit === true;
  // An editor can look without touching: the read-only editor a reader gets.
  const [viewing, setViewing] = useState(false);
  const editing = canEdit && !viewing;
  // A table whose schema moved on is settled here, before a run or a publish is refused for it.
  useWorkflowTableDrift(editing);
  const load = useWorkflowEditorStore((state) => state.load);
  const seedGraph = useWorkflowEditorStore((state) => state.seedGraph);
  const draft = useWorkflowEditorStore((state) => state.graph);
  const teardown = useWorkflowEditorStore((state) => state.teardown);
  const seededId = useRef<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [triggersOpen, setTriggersOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);
  // The test run started from Run, shown on the canvas until the next edit.
  const [liveRunId, setLiveRunId] = useState<string | null>(null);
  // That run once an edit ended its overlay: its page stays one click away.
  const [staleRunId, setStaleRunId] = useState<string | null>(null);
  const startedRun = (runId: string) => {
    setStaleRunId(null);
    setLiveRunId(runId);
  };
  // A past run whose data "Debug in editor" brings into the draft.
  const [debugRunId, setDebugRunId] = useUrlState("debug");

  useEffect(() => {
    if (workflow && seededId.current !== workflow.id) {
      seededId.current = workflow.id;
      load({ workflowId: workflow.id, expectedRevision: workflow.draft_revision });
      seedGraph(workflow.draft_graph ?? EMPTY_GRAPH);
    }
  }, [workflow, load, seedGraph]);

  // The store is torn down (not merely reset) on unmount, so no cross-workflow
  // or cross-organization state survives leaving the editor.
  useEffect(
    () => () => {
      teardown();
      seededId.current = null;
    },
    [teardown],
  );

  // The canvas waits for the catalog too: a card drawn without its definition
  // has no ports, and its connections cannot find where to attach (xyflow 008).
  if (isLoading || catalogLoading) {
    return <WorkflowEditorLoading />;
  }

  const unavailable =
    workflowError instanceof ApiError && [403, 404].includes(workflowError.status);
  if (readError && !unavailable && (!workflow || (catalogError && nodes.length === 0))) {
    return (
      <ErrorState
        description={getErrorMessage(readError, tErrors)}
        cta={{ label: tc("retry"), onClick: retryRead }}
      />
    );
  }

  if (!workflow || unavailable) {
    return (
      <div className="space-y-4">
        <PageHeader
          title={t("notFound")}
          breadcrumbs={[{ label: t("title"), href: ROUTES.WORKFLOWS }, { label: t("notFound") }]}
        />
        <ListCard title={t("notFound")} counted={null}>
          <ListCardEmpty icon={Workflow} title={t("notFound")} description={t("notFoundDetail")} />
        </ListCard>
      </div>
    );
  }

  const finding = canEdit ? suggestions.findingFor("workflow", workflow.id) : undefined;
  const review =
    finding &&
    stillApplies(finding, {
      active: true,
      archived: workflow.status === "archived",
      published: workflow.current_version_id !== null,
    })
      ? finding
      : undefined;
  const statusBadge = (
    <div className="flex flex-wrap items-center gap-2">
      <WorkflowStatus workflow={workflow} draft={draft} />
      {canEdit && <DraftAutosave saveDraft={saveDraft.mutateAsync} />}
      {review && (
        <>
          <FindingBadge finding={review} />
          <FindingActions
            finding={review}
            actions={reviewActions(review, {
              onArchive: () => actions.archive.mutate(workflow.id),
              onDelete: () => setDeleting(true),
            })}
          />
        </>
      )}
    </div>
  );

  return (
    // Fills what the shell's `main` leaves: the editor is a workspace, and a canvas
    // in a fixed-height box scrolls the page instead of the graph.
    <div key={workflow.id} className={WORKFLOW_EDITOR_LAYOUT}>
      {readError && (
        <Alert variant="destructive">
          <AlertDescription className="flex items-center justify-between gap-3">
            <span>{getErrorMessage(readError, tErrors)}</span>
            <Button variant="outline" size="sm" onClick={retryRead}>
              {tc("retry")}
            </Button>
          </AlertDescription>
        </Alert>
      )}
      <PageHeader
        // The canvas is the page: the header gives it the height a list page
        // would keep for breathing room.
        className="mb-0 md:mb-0"
        title={workflow.name}
        icon={
          editing ? (
            <ResourceIconPicker
              kind="workflow"
              icon={workflow.icon}
              disabled={actions.update.isPending}
              onChange={(icon) => actions.update.mutateAsync({ id: workflow.id, update: { icon } })}
            />
          ) : (
            <ResourceIcon kind="workflow" icon={workflow.icon} />
          )
        }
        breadcrumbs={[{ label: t("title"), href: ROUTES.WORKFLOWS }, { label: workflow.name }]}
        badges={statusBadge}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <ActiveSwitch
              workflow={workflow}
              canEdit={editing}
              pending={actions.setActive.isPending}
              onChange={(active) => actions.setActive.mutate({ id: workflow.id, active })}
            />

            {/* The run Run started, while it goes: one click stops it. */}
            {editing && liveRunId !== null && <LiveRunStop runId={liveRunId} />}
            {editing && (
              <RunButton workflowId={workflow.id} catalog={nodes} onStarted={startedRun} />
            )}
            {editing && (
              <PublishDialog workflow={workflow} catalog={nodes} publish={publish.mutateAsync} />
            )}
            {/* Looked at now and then, not on every visit: kept one click away, last
                in the row like every page's menu. */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="icon" aria-label={t("moreActions")}>
                  <MoreHorizontal className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem asChild>
                  <Link href={ROUTES.WORKFLOW_RUNS(workflow.id)}>
                    <Activity className="h-4 w-4" />
                    {t("runsTitle")}
                  </Link>
                </DropdownMenuItem>
                {canEdit && (
                  <DropdownMenuItem onClick={() => setViewing(!viewing)}>
                    {viewing ? <Pencil className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    {viewing ? t("editMode") : t("viewMode")}
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem onClick={() => setHistoryOpen(true)}>
                  <History className="h-4 w-4" />
                  {t("history")}
                </DropdownMenuItem>

                <DropdownMenuItem onSelect={() => setTriggersOpen(true)}>
                  <Zap className="h-4 w-4" />
                  {t("triggers")}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setSettingsOpen(true)}>
                  <Settings2 className="h-4 w-4" />
                  {t("settings")}
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <Link href={ROUTES.WORKFLOW_LOGS(workflow.id)}>
                    <ScrollText className="h-4 w-4" />
                    {t("logsTitle")}
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setExportOpen(true)}>
                  <Download className="h-4 w-4" />
                  {t("exportWorkflow")}
                </DropdownMenuItem>
                <DropdownMenuItem
                  disabled={exporting.isPending}
                  onSelect={() => exporting.mutate({ id: workflow.id, slug: workflow.slug })}
                >
                  <Download className="h-4 w-4" />
                  {tPortability("exportLegacy")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        }
      />
      {canEdit && <ConflictBanner workflowId={workflow.id} />}
      <div data-workflow-editor className={WORKFLOW_EDITOR_CANVAS}>
        <div className="relative min-w-0 flex-1">
          {liveRunId === null ? (
            <WorkflowCanvas workflow={workflow} catalog={nodes} readOnly={!editing} />
          ) : (
            <LiveRun
              workflowId={workflow.id}
              runId={liveRunId}
              onClose={() => setLiveRunId(null)}
              onStale={() => {
                setStaleRunId(liveRunId);
                setLiveRunId(null);
              }}
            >
              <WorkflowCanvas workflow={workflow} catalog={nodes} readOnly={!editing} />
            </LiveRun>
          )}
          {liveRunId === null && staleRunId !== null && (
            <StaleRun
              workflowId={workflow.id}
              runId={staleRunId}
              onClose={() => setStaleRunId(null)}
            />
          )}
        </div>
        <WorkflowSummary workflow={workflow} catalog={nodes} editing={editing} />
      </div>
      <NodeEditorDialog workflowId={workflow.id} catalog={nodes} readOnly={!editing} />
      {canEdit && <StepDataFeed workflowId={workflow.id} />}
      {canEdit && debugRunId !== null && (
        <DebugRun runId={debugRunId} catalog={nodes} onDone={() => setDebugRunId(null)} />
      )}
      <Sheet open={triggersOpen} onOpenChange={setTriggersOpen}>
        <SheetContent side="right" className="w-full max-w-lg overflow-y-auto">
          <SheetHeader>
            <SheetTitle>{t("triggers")}</SheetTitle>
            <SheetClose onClick={() => setTriggersOpen(false)} />
          </SheetHeader>
          <div className="p-4">
            {/* Mounted with the sheet, so its state is read only when someone looks. */}
            {triggersOpen && (
              <TriggerPanel workflow={workflow} draft={draft} catalog={nodes} canEdit={editing} />
            )}
          </div>
        </SheetContent>
      </Sheet>
      <Sheet open={settingsOpen} onOpenChange={setSettingsOpen}>
        <SheetContent side="right" className="w-full max-w-lg overflow-y-auto">
          <SheetHeader>
            <SheetTitle>{t("settings")}</SheetTitle>
            <SheetClose onClick={() => setSettingsOpen(false)} />
          </SheetHeader>
          <div className="space-y-6 p-5">
            <section className="space-y-4 border-b pb-6">
              <p className="text-muted-foreground text-xs">{t("detailsAutosave")}</p>
              <FormField
                htmlFor="workflow-name"
                label={t("detailsName")}
                error={nameError}
                required
              >
                <Input
                  defaultValue={workflow.name}
                  disabled={!editing}
                  maxLength={128}
                  onChange={() => setNameError(null)}
                  onBlur={(event) => {
                    const name = event.target.value.trim();
                    if (!name) {
                      setNameError(t("nameRequired"));
                      return;
                    }
                    if (name !== workflow.name)
                      actions.update.mutate(
                        { id: workflow.id, update: { name } },
                        {
                          onError: (error) => setNameError(getErrorMessage(error, tErrors)),
                        },
                      );
                  }}
                />
              </FormField>
              <div className="space-y-1.5">
                <Label htmlFor="workflow-description">{t("detailsDescription")}</Label>
                <Textarea
                  id="workflow-description"
                  defaultValue={workflow.description ?? ""}
                  disabled={!editing}
                  maxLength={2000}
                  onBlur={(event) => {
                    const description = event.target.value.trim() || null;
                    if (description !== workflow.description)
                      actions.update.mutate({ id: workflow.id, update: { description } });
                  }}
                />
              </div>
              <div className="space-y-2">
                <Label>{t("detailsTags")}</Label>
                <TagsEditor
                  tags={workflow.tags}
                  canEdit={editing}
                  onChange={(tags) => actions.update.mutate({ id: workflow.id, update: { tags } })}
                />
              </div>
            </section>
            {settingsOpen && (
              <>
                {canEdit && (
                  <UsageCard
                    resourceType="workflow"
                    resourceId={workflow.id}
                    review={
                      review && {
                        finding: review,
                        actions: reviewActions(review, {
                          onArchive: () => actions.archive.mutate(workflow.id),
                          onDelete: () => setDeleting(true),
                        }),
                      }
                    }
                  />
                )}
                <section
                  aria-labelledby="workflow-access-heading"
                  className="space-y-3 border-b pb-6"
                >
                  <h3 id="workflow-access-heading" className="text-sm font-medium">
                    {tSharing("access")}
                  </h3>
                  <SharingPanel
                    resourceType="workflow"
                    resourceId={workflow.id}
                    canManage={editing}
                  />
                </section>
                <WorkflowSettingsForm
                  workflow={workflow}
                  disabled={!editing}
                  saving={actions.saveSettings.isPending}
                  onSave={(settings) =>
                    actions.saveSettings.mutate(
                      { id: workflow.id, settings },
                      { onSuccess: () => setSettingsOpen(false) },
                    )
                  }
                />
              </>
            )}
          </div>
        </SheetContent>
      </Sheet>
      {deleting && (
        <DeleteWorkflowDialog
          name={workflow.name}
          pending={actions.remove.isPending}
          onClose={() => setDeleting(false)}
          onConfirm={() =>
            actions.remove.mutate(workflow.id, {
              onSuccess: () => router.push(ROUTES.WORKFLOWS),
              onSettled: () => setDeleting(false),
            })
          }
        />
      )}
      <ExportResourceDialog
        resourceId={workflow.id}
        rootKind="workflow"
        open={exportOpen}
        onOpenChange={setExportOpen}
      />
      <Sheet open={historyOpen} onOpenChange={setHistoryOpen}>
        <SheetContent side="right" className="w-full max-w-lg overflow-y-auto">
          <SheetHeader>
            <SheetTitle>{t("history")}</SheetTitle>
            <SheetClose onClick={() => setHistoryOpen(false)} />
          </SheetHeader>
          <div className="p-4">
            <VersionHistory
              workflowId={workflow.id}
              liveVersionId={workflow.current_version_id}
              catalog={nodes}
              onRestore={editing ? restoreVersion : undefined}
            />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
