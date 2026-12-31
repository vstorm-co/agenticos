"use client";

import { use, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { ArrowLeft, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { CaseEditorDialog, type CaseCopy } from "@/components/datasets/case-editor-dialog";
import { draftOf, EMPTY_DRAFT, type CaseDraft } from "@/components/datasets/case-form";
import { CaseAnswer } from "@/components/datasets/case-answer";
import { CasesTable } from "@/components/datasets/cases-table";
import { CasesToolbar } from "@/components/datasets/cases-toolbar";
import {
  DatasetHeader,
  datasetViewLabel,
  type DatasetView,
} from "@/components/datasets/dataset-header";
import { DatasetShareDialog } from "@/components/datasets/dataset-share-dialog";
import { EditDatasetDialog } from "@/components/datasets/edit-dataset-dialog";
import { EmptyCases } from "@/components/datasets/empty-cases";
import { HelperSettings } from "@/components/datasets/helper-settings";
import { GenerateCasesDialog } from "@/components/datasets/generate-cases-dialog";
import { GeneratePanel } from "@/components/datasets/generate-panel";
import { KeyCoveragePanel } from "@/components/datasets/key-coverage-panel";
import { ReviewPanel } from "@/components/datasets/review-panel";
import { GradingPanel, type GradingCopy } from "@/components/datasets/grading-panel";
import { UnsavedCopiesBanner } from "@/components/datasets/unsaved-copies-banner";
import { VersionSelect } from "@/components/datasets/version-select";
import { DatasetEvalsPanel, DatasetRunEvalsButton } from "@/components/evals/dataset-evals-panel";
import { LiveCheck } from "@/components/evals/live-check";
import { VersionSteps } from "@/components/evals/version-steps";
import { DatasetLoading } from "@/components/datasets/dataset-loading";
import { ErrorState } from "@/components/states";
import { SplitView } from "@/components/ui/side-panel";
import { Button, ConfirmDialog, ListCard, PAGE_SIZE, Pager } from "@/components/ui";
import {
  useDataset,
  useDatasetCase,
  useDatasetCases,
  useDatasetVersions,
} from "@/hooks/use-datasets";
import { useAgents } from "@/hooks/use-agents";
import { isLive, useDatasetEvalRuns } from "@/hooks/use-eval-runs";
import { useLatestAnswers } from "@/hooks/use-latest-answers";
import { usePermissions } from "@/hooks/use-permissions";
import { useUrlOverlay, useUrlState } from "@/hooks/use-url-state";
import { ResourceUnavailable } from "@/components/states/resource-unavailable";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { copyKey, readCopies, removeCopy, type UnsavedCopy } from "@/lib/unsaved-copies";
import { useOrgStore } from "@/stores/org-store";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { DatasetCase, DatasetCaseContent } from "@/types/datasets";
import { Perm } from "@/types/permissions";

interface PageProps {
  params: Promise<{ id: string }>;
}

/** What `?tab=` may name: a view of its own, or a part of one that a link opens. */
const TABS = [
  "cases",
  "generated",
  "grading",
  "evals",
  "review",
  "coverage",
  "settings",
  "results",
];

const VIEWS: readonly DatasetView[] = ["evals", "review", "coverage", "settings"];

/**
 * What the case dialog is showing: a new case, or one from the list - picked up
 * from an unsaved edit kept in this browser, when it is restored.
 */
type Editing = { draft: CaseDraft; item: DatasetCase | null; startFrom?: CaseCopy } | null;

/** Which of the header menu's dialogs is open. */
type Dialog = "details" | "share" | "delete" | null;

/**
 * One dataset: its cases at a version, and every way to change them.
 *
 * An older version is shown read-only - it is what an eval run answered, and it
 * does not change. Every change made from the newest one is a new version.
 */
export default function DatasetPage({ params }: PageProps) {
  const { id } = use(params);
  const t = useTranslations("datasets");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const tEvals = useTranslations("evals");
  const tUnsaved = useTranslations("unsaved");
  const router = useRouter();
  const [tabParam, setTabParam] = useUrlState("tab");
  const tab = tabParam !== null && TABS.includes(tabParam) ? tabParam : "cases";
  const setTab = (next: string) => setTabParam(next === "cases" ? null : next);
  const [versionParam, setVersionParam] = useUrlState("version");
  const version =
    versionParam !== null && Number.isInteger(Number(versionParam)) ? Number(versionParam) : null;
  const [linked, caseView] = useUrlOverlay("case");
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState<Editing>(null);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [pickingVersion, setPickingVersion] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [gradingUnsaved, setGradingUnsaved] = useState(false);
  const leave = useUnsavedChangesStore((state) => state.leave);
  const organization = useOrgStore((state) => state.activeOrgId) ?? "default";
  // Read once, when the dataset arrives: a change made since is on screen, not to restore.
  const [copies, setCopies] = useState<UnsavedCopy[] | null>(null);
  const [gradingRestore, setGradingRestore] = useState<{ value: GradingCopy; at: number }>();
  const [restoring, setRestoring] = useState<UnsavedCopy | null>(null);
  const restoringCase = useDatasetCase(id, restoring?.place.slice("case:".length) ?? null);
  const {
    dataset,
    fetchedAt,
    error: datasetError,
    refetch: refetchDataset,
    update,
    remove,
  } = useDataset(id);
  // Every read behind the Evals tab and the run it starts takes runs:view.
  const { can } = usePermissions();
  const canViewRuns = can(Perm.runsView);
  // The key extractor runs as the person who asks, so it needs `agents:run`.
  const canRunAgents = can(Perm.agentsRun);
  const { versions } = useDatasetVersions(id);
  const linkedCase = useDatasetCase(id, linked);
  // A link to one case opens it once it arrives, as reading it from the list would;
  // closing it leaves the page on the list rather than reopening it.
  const [opened, setOpened] = useState<string | null>(null);
  if (linked !== null && linkedCase.kase !== undefined && opened !== linked) {
    setOpened(linked);
    setEditing({ draft: draftOf(linkedCase.kase), item: linkedCase.kase });
  }
  // Back from an open case leaves its entry; the case closes with it.
  if (linked === null && opened !== null) {
    setOpened(null);
    if (editing?.item) setEditing(null);
  }
  const openCase = (item: DatasetCase) => {
    setOpened(item.case_id);
    setEditing({ draft: draftOf(item), item });
    caseView.open(item.case_id);
  };
  if (restoring !== null && restoringCase.kase !== undefined) {
    setRestoring(null);
    setEditing({
      draft: draftOf(restoringCase.kase),
      item: restoringCase.kase,
      startFrom: restoring.value as CaseCopy,
    });
  }
  if (restoring !== null && restoringCase.error) {
    setRestoring(null);
    removeCopy(restoring.key);
    toast.info(tUnsaved("caseGone"));
  }
  if (dataset !== undefined && copies === null) {
    // Only an editor's own edits are kept, and only an editor is offered them back.
    setCopies(dataset.can_edit ? readCopies(organization, id) : []);
  }
  const cases = useDatasetCases(id, { version, skip: page * PAGE_SIZE, limit: PAGE_SIZE });
  // The same page of runs `useLatestAnswers` reads, so it is asked for once.
  const { runs } = useDatasetEvalRuns(id, { limit: 10, enabled: canViewRuns });
  // A run seen answering stays on the page once it ends, to say how it came out.
  const [watched, setWatched] = useState<string | null>(null);
  const answering = runs.find((run) => isLive(run.status));
  if (answering !== undefined && answering.id !== watched) setWatched(answering.id);
  const checked = runs.find(
    (run) => run.id === watched && (isLive(run.status) || run.status === "completed"),
  );
  const answers = useLatestAnswers(
    id,
    cases.cases.map((item) => item.case_id),
    { enabled: canViewRuns },
  );
  const { agents } = useAgents();
  const agentNames = new Map(agents.map((agent) => [agent.id, agent.name]));
  const editedCase = useDatasetCase(id, version === null ? (editing?.item?.case_id ?? null) : null);
  const pageCount = Math.max(1, Math.ceil(cases.total / PAGE_SIZE));
  // Removing the last case of the last page leaves that page empty; step back to
  // the page that still exists, the adjust-state-while-rendering way.
  if (!cases.isLoading && page >= pageCount) setPage(pageCount - 1);

  if (datasetError instanceof ApiError && [403, 404].includes(datasetError.status)) {
    return <ResourceUnavailable back={ROUTES.DATASETS} label={tc("back")} />;
  }
  if (datasetError) {
    return (
      <ErrorState
        description={getErrorMessage(datasetError, tErrors)}
        cta={{ label: tc("retry"), onClick: () => void refetchDataset() }}
      />
    );
  }
  if (dataset === undefined) {
    return <DatasetLoading />;
  }

  const editable = dataset.can_edit && version === null;
  // A link reaches a reader too, who may have no such tab.
  const shown =
    (tab === "generated" && !dataset.can_edit) || (tab === "evals" && !canViewRuns)
      ? "cases"
      : tab === "results"
        ? "review"
        : tab;
  /** The view in place of the questions; the generated drafts are read among the questions. */
  const view: DatasetView | null =
    shown === "grading"
      ? "settings"
      : shown === "evals" || shown === "review" || shown === "coverage" || shown === "settings"
        ? shown
        : null;
  const newest = runs.find((run) => run.status === "completed");
  const result = newest?.arms.find((arm) => arm.role === "candidate")?.summary;
  const keep = (place: string) => ({
    key: copyKey(organization, id, place),
    base: dataset.latest_version,
  });
  const showTab = (next: string) => leave(() => setTab(next));
  const restoreCopy = (copy: UnsavedCopy) => {
    setCopies((kept) => kept?.filter((one) => one.key !== copy.key) ?? null);
    if (copy.place === "grading") {
      setGradingRestore({ value: copy.value as GradingCopy, at: Date.now() });
      setTab("grading");
    } else if (copy.place === "case:new") {
      setEditing({ draft: EMPTY_DRAFT, item: null, startFrom: copy.value as CaseCopy });
    } else {
      setRestoring(copy);
    }
  };
  const save = (content: DatasetCaseContent) =>
    editing?.item
      ? cases.update.mutateAsync({ caseId: editing.item.case_id, content })
      : cases.add.mutateAsync(content);

  const place = cases.cases.findIndex((item) => item.case_id === editing?.item?.case_id);
  const neighbour = (step: number) => {
    const item = place < 0 ? undefined : cases.cases[place + step];
    return item && (() => openCase(item));
  };
  // A case opened from the list is read beside it; anything else is a window of its own.
  const besideList =
    editing?.item != null &&
    view === null &&
    shown !== "generated" &&
    !cases.isLoading &&
    !cases.error &&
    cases.cases.length > 0;
  const answered = editing?.item ? answers.get(editing.item.case_id) : undefined;
  const caseEditor = editing !== null && (
    <CaseEditorDialog
      key={editing.item?.id ?? "new"}
      open
      onOpenChange={(open) => {
        if (open) return;
        if (editing.item && linked !== null) caseView.close();
        setEditing(null);
      }}
      initial={editing.draft}
      viewing={editing.item ?? undefined}
      beside={
        besideList
          ? {
              answer: answered && (
                <CaseAnswer
                  answer={answered}
                  agentName={agentNames.get(answered.agentId) ?? t("answer.theAgent")}
                />
              ),
              onPrevious: neighbour(-1),
              onNext: neighbour(1),
            }
          : undefined
      }
      title={editing.item === null ? t("addCase") : t("case")}
      nextVersion={dataset.latest_version + 1}
      scoring={dataset.scoring}
      knownTools={[
        ...new Set(cases.cases.flatMap((item) => item.expected_tool_calls.map((c) => c.tool))),
      ]}
      onSave={editable && !editing.item?.masked ? save : undefined}
      keyDraft={
        editable && canRunAgents && editing.item && !editing.item.masked
          ? { datasetId: id, caseId: editing.item.case_id }
          : undefined
      }
      startFrom={editing.startFrom}
      remote={
        editing.item && version === null
          ? {
              datasetId: id,
              stored: editedCase.kase && draftOf(editedCase.kase),
              fetchedAt: editedCase.fetchedAt,
              error: editedCase.error,
              retry: () => {
                void editedCase.refetch();
              },
            }
          : undefined
      }
      localCopy={
        editable && !editing.item?.masked
          ? keep(editing.item === null ? "case:new" : `case:${editing.item.case_id}`)
          : undefined
      }
      twins={
        editing.item === null
          ? {
              find: cases.findTwin,
              open: openCase,
            }
          : undefined
      }
    />
  );

  // Read off the whole dataset, so a page of cases never changes the columns.
  const caseColumns = {
    mixedSources: Object.values(dataset.stats?.by_source ?? {}).filter(Boolean).length > 1,
    tagged: (dataset.stats?.top_tags.length ?? 0) > 0,
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <DatasetHeader
        dataset={dataset}
        version={version}
        standing={
          newest && result && result.pass_rate !== null
            ? {
                agentName: agentNames.get(newest.agent_id) ?? tEvals("dataset.unnamedAgent"),
                rate: result.pass_rate,
                passed: result.passed,
                cases: result.cases,
              }
            : undefined
        }
        views={canViewRuns ? VIEWS : VIEWS.filter((name) => name !== "evals")}
        view={view}
        onView={showTab}
        unsaved={gradingUnsaved}
        onVersions={
          versions.length > 1
            ? () => {
                showTab("cases");
                setPickingVersion(true);
              }
            : undefined
        }
        onImport={editable ? (file) => cases.importFile.mutateAsync(file) : undefined}
        onEditDetails={() => setDialog("details")}
        onShare={() => setDialog("share")}
        onDelete={() => setDialog("delete")}
        actions={
          <>
            {view === null &&
              shown !== "generated" &&
              dataset.can_edit &&
              (cases.cases.length > 0 || cases.isLoading || version !== null) && (
                <CasesToolbar
                  disabled={!editable}
                  onAdd={() => setEditing({ draft: EMPTY_DRAFT, item: null })}
                  onGenerate={() => setGenerating(true)}
                />
              )}
            {/* The button decides for itself, so a reader missing only runs:view
                sees it disabled, saying why. */}
            {dataset.case_count > 0 && (
              <DatasetRunEvalsButton datasetId={id} again={newest !== undefined} />
            )}
          </>
        }
      />

      {copies !== null && copies.length > 0 && (
        <UnsavedCopiesBanner
          copies={copies}
          latest={dataset.latest_version}
          onRestore={restoreCopy}
          onDiscard={(copy) => {
            removeCopy(copy.key);
            setCopies(copies.filter((one) => one.key !== copy.key));
          }}
        />
      )}
      {(view !== null || shown === "generated") && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Button variant="ghost" size="sm" onClick={() => showTab("cases")}>
            <ArrowLeft className="size-4" aria-hidden />
            {t("workspace.backToCases")}
          </Button>
          <h2 className="text-sm font-medium">
            {view === null
              ? t("generatedTab", { count: dataset.pending_proposals })
              : t(datasetViewLabel(view))}
          </h2>
        </div>
      )}
      {view === null && (
        <section aria-label={t("cases")} className="flex min-h-0 min-w-0 flex-1 flex-col gap-4">
          {checked && <LiveCheck run={checked} className="px-1" />}
          {shown === "generated" ? (
            <GeneratePanel datasetId={id} />
          ) : (
            <>
              <ListCard
                fill
                namedByPage
                contentClassName="p-0"
                title={t("cases")}
                controls={
                  pickingVersion ||
                  version !== null ||
                  (editable && dataset.pending_proposals > 0) ? (
                    <div data-case-controls className="flex min-w-0 flex-wrap items-center gap-2">
                      {(pickingVersion || version !== null) && (
                        <VersionSelect
                          versions={versions}
                          latest={dataset.latest_version}
                          value={version}
                          onChange={(next) =>
                            leave(() => {
                              setVersionParam(next === null ? null : String(next));
                              setPage(0);
                            })
                          }
                        />
                      )}
                      {editable && dataset.pending_proposals > 0 && (
                        <Button variant="outline" size="sm" onClick={() => showTab("generated")}>
                          <Sparkles className="size-4" aria-hidden />
                          {t("generatedTab", { count: dataset.pending_proposals })}
                        </Button>
                      )}
                    </div>
                  ) : undefined
                }
              >
                {linkedCase.error instanceof ApiError && linkedCase.error.status === 404 ? (
                  <p role="alert" className="text-muted-foreground mb-3 text-sm">
                    {t("linkedCaseGone")}
                  </p>
                ) : linkedCase.error ? (
                  <div role="alert" className="mb-3 flex flex-wrap items-center gap-2">
                    <p className="text-destructive-ink min-w-0 flex-1 text-sm">
                      {t("linkedCaseUnread", {
                        reason: getErrorMessage(linkedCase.error, tErrors),
                      })}
                    </p>
                    <Button size="sm" variant="outline" onClick={() => void linkedCase.refetch()}>
                      {tc("retry")}
                    </Button>
                  </div>
                ) : null}
                {cases.isLoading ? (
                  <CasesTable cases={[]} loading onOpen={openCase} {...caseColumns} />
                ) : cases.error ? (
                  <ErrorState
                    description={getErrorMessage(cases.error, tErrors)}
                    cta={{ label: tc("retry"), onClick: () => void cases.refetch() }}
                  />
                ) : cases.cases.length === 0 ? (
                  <EmptyCases
                    datasetId={id}
                    importMaxBytes={dataset.import_max_bytes}
                    onAddCase={
                      editable ? () => setEditing({ draft: EMPTY_DRAFT, item: null }) : undefined
                    }
                    onImport={editable ? (file) => cases.importFile.mutateAsync(file) : undefined}
                    onGenerate={editable ? () => setGenerating(true) : undefined}
                  />
                ) : (
                  <div className="flex min-h-0 flex-1 flex-col gap-4">
                    <SplitView panel={besideList && caseEditor}>
                      <CasesTable
                        cases={cases.cases}
                        offset={page * PAGE_SIZE}
                        activeCaseId={editing?.item?.case_id}
                        onOpen={openCase}
                        onRemove={
                          editable ? (item) => cases.remove.mutate(item.case_id) : undefined
                        }
                        answers={answers}
                        compact={editing?.item != null}
                        {...caseColumns}
                      />
                    </SplitView>
                    <Pager
                      page={page}
                      pageCount={pageCount}
                      matched={cases.total}
                      total={cases.total}
                      onPage={setPage}
                      counted={t("caseCount", { count: cases.total })}
                    />
                  </div>
                )}
              </ListCard>
              {editing?.item == null && (
                <VersionSteps runs={runs} name={(run) => agentNames.get(run.agent_id)} />
              )}
            </>
          )}
        </section>
      )}
      {/* Kept mounted while another view is open, so a card's unsaved change
          survives looking at the cases it is about. */}
      <section
        hidden={view !== "settings"}
        aria-label={t("settingsTab")}
        className="flex w-full min-w-0 flex-1 flex-col gap-6 [&[hidden]]:hidden"
      >
        <section className="space-y-3" aria-labelledby="dataset-grading-heading">
          <h2 id="dataset-grading-heading" className="text-sm font-medium">
            {t("scoring.title")}
          </h2>
          <GradingPanel
            dataset={dataset}
            fetchedAt={fetchedAt}
            onContinue={canViewRuns && dataset.can_run ? () => showTab("evals") : undefined}
            onDirtyChange={setGradingUnsaved}
            localCopy={dataset.can_edit ? keep("grading") : undefined}
            restore={gradingRestore}
          />
        </section>
        {dataset.can_edit && (
          <section className="space-y-3 border-t pt-6">
            <div>
              <h2 className="text-sm font-medium">{t("workspace.helpers")}</h2>
              <p className="text-muted-foreground mt-1 text-sm">{t("workspace.helpersHint")}</p>
            </div>
            <div className="grid items-start gap-4 lg:grid-cols-2">
              <HelperSettings dataset={dataset} kind="generator" />
              <HelperSettings dataset={dataset} kind="improver" />
            </div>
          </section>
        )}
      </section>
      {view === "evals" && (
        <section aria-label={t("workspace.testRuns")} className="flex min-h-0 flex-1 flex-col">
          <DatasetEvalsPanel
            datasetId={id}
            title={t("workspace.testRuns")}
            onReview={() => showTab("review")}
          />
        </section>
      )}
      {view === "review" && (
        <section aria-label={t("workspace.reviewAnswers")} className="flex min-h-0 flex-1 flex-col">
          <ReviewPanel dataset={dataset} onClose={() => showTab("cases")} />
        </section>
      )}
      {view === "coverage" && (
        <section aria-label={t("workspace.keyCoverage")} className="flex min-h-0 flex-1 flex-col">
          <KeyCoveragePanel datasetId={id} />
        </section>
      )}

      {generating && editable && (
        <GenerateCasesDialog
          datasetId={id}
          open
          onOpenChange={setGenerating}
          onStarted={() => setTab("generated")}
        />
      )}
      {dialog === "details" && (
        <EditDatasetDialog dataset={dataset} onOpenChange={() => setDialog(null)} update={update} />
      )}
      {dialog === "share" && (
        <DatasetShareDialog dataset={dataset} onOpenChange={() => setDialog(null)} />
      )}
      {dialog === "delete" && (
        <ConfirmDialog
          open
          onOpenChange={() => setDialog(null)}
          title={tc("deleteNamedConfirm", { name: dataset.name })}
          description={t("deleteBody")}
          confirmLabel={tc("delete")}
          destructive
          loading={remove.isPending}
          onConfirm={async () => {
            await remove.mutateAsync();
            router.push(ROUTES.DATASETS);
          }}
        />
      )}

      {!besideList && caseEditor}
    </div>
  );
}
