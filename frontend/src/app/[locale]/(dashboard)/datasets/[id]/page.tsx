"use client";

import { use, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { ArrowLeft, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { CaseEditorDialog, type CaseCopy } from "@/components/datasets/case-editor-dialog";
import { draftOf, EMPTY_DRAFT, type CaseDraft } from "@/components/datasets/case-form";
import { CaseAnswer } from "@/components/datasets/case-answer";
import { CaseList } from "@/components/datasets/case-list";
import { CasesToolbar } from "@/components/datasets/cases-toolbar";
import {
  DatasetHeader,
  datasetViewLabel,
  type DatasetView,
} from "@/components/datasets/dataset-header";
import { CaseSourceChip } from "@/components/datasets/dataset-chip";
import { DatasetShareDialog } from "@/components/datasets/dataset-share-dialog";
import { EditDatasetDialog } from "@/components/datasets/edit-dataset-dialog";
import { EmptyCases } from "@/components/datasets/empty-cases";
import { ConversationPicker, ConversationQuestion } from "@/components/datasets/from-conversations";
import { HelperSettings } from "@/components/datasets/helper-settings";
import { GenerateCasesDialog } from "@/components/datasets/generate-cases-dialog";
import { GeneratePanel } from "@/components/datasets/generate-panel";
import { KeyCoveragePanel } from "@/components/datasets/key-coverage-panel";
import { ReviewPanel } from "@/components/datasets/review-panel";
import { GradingPanel, type GradingCopy } from "@/components/datasets/grading-panel";
import { UnsavedCopiesBanner } from "@/components/datasets/unsaved-copies-banner";
import { VersionResults } from "@/components/datasets/version-results";
import { VersionSelect } from "@/components/datasets/version-select";
import { DatasetEvalsPanel, DatasetRunEvalsButton } from "@/components/evals/dataset-evals-panel";
import { LiveCheck } from "@/components/evals/live-check";
import { StartEvalDialog } from "@/components/evals/start-eval-dialog";
import { versionSteps } from "@/components/evals/version-steps";
import { CaseLoading, DatasetLoading } from "@/components/datasets/dataset-loading";
import { ErrorState } from "@/components/states";
import { SplitView, useStackedLayout } from "@/components/ui/side-panel";
import {
  Button,
  ConfirmDialog,
  ListCard,
  PAGE_SIZE,
  Pager,
  Tabs,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import {
  useDataset,
  useDatasetCase,
  useDatasetCases,
  useDatasetVersions,
} from "@/hooks/use-datasets";
import { useAgents } from "@/hooks/use-agents";
import { isLive, useDatasetEvalRuns } from "@/hooks/use-eval-runs";
import { askedOne, useLatestAnswers } from "@/hooks/use-latest-answers";
import { usePermissions } from "@/hooks/use-permissions";
import { useUrlOverlay, useUrlState } from "@/hooks/use-url-state";
import { ResourceUnavailable } from "@/components/states/resource-unavailable";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { copyKey, readCopies, removeCopy, type UnsavedCopy } from "@/lib/unsaved-copies";
import { useOrgStore } from "@/stores/org-store";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { Conversation } from "@/types/conversation";
import type { DatasetCase, DatasetCaseContent } from "@/types/datasets";
import { Perm } from "@/types/permissions";

interface PageProps {
  params: Promise<{ id: string }>;
}

/** What `?tab=` may name: a view of its own, or a part of one that a link opens. */
const TABS = [
  "cases",
  "versions",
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
 * The case being written or opened: a new one, or one from the list - picked up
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
  // Counts what was finished with, so the next case opened starts afresh.
  const [round, setRound] = useState(0);
  // The question last opened: it is what stands beside the list once nothing is.
  const [rested, setRested] = useState<string | null>(null);
  // From the window of a new question to the conversations it may come from; beside
  // the list they are on the page already.
  const [browsing, setBrowsing] = useState(false);
  const [chat, setChat] = useState<Conversation | null>(null);
  const [askingAgain, setAskingAgain] = useState<DatasetCase | null>(null);
  const stacked = useStackedLayout();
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
  const startOver = (next: Editing) => {
    setRound((count) => count + 1);
    setChat(null);
    setBrowsing(false);
    setEditing(next);
  };
  const openCase = (item: DatasetCase) => {
    setOpened(item.case_id);
    setRested(item.case_id);
    startOver({ draft: draftOf(item), item });
    caseView.open(item.case_id);
  };
  // Beside the list an edit is not in the way of the next question, so it is asked about.
  const visit = (item: DatasetCase) => leave(() => openCase(item));
  const addCase = () => leave(() => startOver({ draft: EMPTY_DRAFT, item: null }));
  if (restoring !== null && restoringCase.kase !== undefined) {
    setRestoring(null);
    setRested(restoringCase.kase.case_id);
    // The question may stand open beside the list already, being read: the edit
    // needs a fresh panel to start from.
    startOver({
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
    { enabled: canViewRuns, caseCount: dataset?.case_count },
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
  // One question asked again says nothing about the dataset, nor about a version.
  const whole = runs.filter((run) => !askedOne(run, dataset.case_count));
  const steps = versionSteps(whole);
  const byVersion = shown === "versions" && steps.length > 1;
  const newest = whole.find((run) => run.status === "completed");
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
      startOver({ draft: EMPTY_DRAFT, item: null, startFrom: copy.value as CaseCopy });
    } else {
      setRestoring(copy);
    }
  };
  const save = (content: DatasetCaseContent) =>
    editing?.item
      ? cases.update.mutateAsync({ caseId: editing.item.case_id, content })
      : cases.add.mutateAsync(content);

  const listed = view === null && shown !== "generated";
  const filled = listed && !cases.isLoading && !cases.error && cases.cases.length > 0;
  const adding = editing !== null && editing.item === null;
  // With room beside the list a question always stands open there, except where
  // the versions take that room.
  const resting =
    filled && !stacked && !byVersion && editing === null
      ? (cases.cases.find((item) => item.case_id === rested) ?? cases.cases[0])
      : undefined;
  const current: Editing =
    editing ?? (resting === undefined ? null : { draft: draftOf(resting), item: resting });
  const beside = filled && current !== null && !(adding && stacked);
  const picking = adding && listed && (beside || browsing);
  const place = cases.cases.findIndex((item) => item.case_id === current?.item?.case_id);
  const neighbour = (step: number) => {
    const item = place < 0 ? undefined : cases.cases[place + step];
    return item && (() => visit(item));
  };
  const answered = current?.item ? answers.get(current.item.case_id) : undefined;
  // Two columns of the same weight: choosing a source, and what comes of it.
  const half = adding ? "w-[55%] xl:w-[55%] 2xl:w-[55%]" : "w-[55%] xl:w-[58%] 2xl:w-[58%]";
  const caseEditor = current !== null && !browsing && chat === null && (
    <CaseEditorDialog
      key={`${current.item?.id ?? "new"}:${round}`}
      open
      onOpenChange={(open) => {
        if (open) return;
        // The question stays where it is read once an edit of it is over.
        if (current.item && linked !== null && (!beside || stacked || byVersion)) caseView.close();
        startOver(null);
      }}
      initial={current.draft}
      viewing={current.item ?? undefined}
      beside={
        beside
          ? {
              className: byVersion ? undefined : half,
              resting: !byVersion,
              onEdit: () => {
                setRested(current.item?.case_id ?? null);
                setEditing(current);
              },
              source: current.item && !current.item.masked && (
                <CaseSourceChip source={current.item.source} />
              ),
              onAskAgain:
                current.item &&
                version === null &&
                canRunAgents &&
                dataset.can_run &&
                !current.item.masked &&
                !current.item.anonymised_at
                  ? () => setAskingAgain(current.item)
                  : undefined,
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
      title={current.item === null ? t("addCase") : t("case")}
      nextVersion={dataset.latest_version + 1}
      scoring={dataset.scoring}
      knownTools={[
        ...new Set(cases.cases.flatMap((item) => item.expected_tool_calls.map((c) => c.tool))),
      ]}
      onSave={editable && !current.item?.masked ? save : undefined}
      keyDraft={
        editable && canRunAgents && current.item && !current.item.masked
          ? { datasetId: id, caseId: current.item.case_id }
          : undefined
      }
      startFrom={current.startFrom}
      remote={
        current.item && version === null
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
      onFromConversation={adding && !beside ? () => leave(() => setBrowsing(true)) : undefined}
      localCopy={
        editable && !current.item?.masked
          ? keep(current.item === null ? "case:new" : `case:${current.item.case_id}`)
          : undefined
      }
      twins={
        current.item === null
          ? {
              find: cases.findTwin,
              open: openCase,
            }
          : undefined
      }
    />
  );

  const panel =
    picking && chat !== null ? (
      <ConversationQuestion
        key={chat.id}
        conversation={chat}
        datasetId={id}
        datasetName={dataset.name}
        className={half}
        onClose={() => setChat(null)}
        onKept={() => startOver(null)}
        onCorrect={(taken) => startOver({ draft: { ...EMPTY_DRAFT, ...taken }, item: null })}
      />
    ) : beside ? (
      caseEditor
    ) : undefined;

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
              (cases.cases.length > 0 || cases.isLoading || version !== null || adding) && (
                <CasesToolbar
                  disabled={!editable}
                  onAdd={addCase}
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
                  steps.length > 1 ||
                  pickingVersion ||
                  version !== null ||
                  (editable && dataset.pending_proposals > 0) ? (
                    <div data-case-controls className="flex min-w-0 flex-wrap items-center gap-2">
                      {steps.length > 1 && !picking && (
                        <Tabs
                          value={byVersion ? "versions" : "cases"}
                          onValueChange={(next) =>
                            leave(() => {
                              startOver(null);
                              setTab(next);
                            })
                          }
                        >
                          <TabsList>
                            <TabsTrigger value="cases">{t("versions.questions")}</TabsTrigger>
                            <TabsTrigger value="versions">{t("versions.byVersion")}</TabsTrigger>
                          </TabsList>
                        </Tabs>
                      )}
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
                {picking ? (
                  <SplitView panel={panel}>
                    <ConversationPicker
                      picked={chat}
                      onPick={(next) => leave(() => setChat(next))}
                      onScratch={
                        browsing || chat !== null
                          ? () => startOver({ draft: EMPTY_DRAFT, item: null })
                          : undefined
                      }
                    />
                  </SplitView>
                ) : cases.isLoading ? (
                  <SplitView panel={!stacked && !byVersion && <CaseLoading className={half} />}>
                    <CaseList cases={[]} loading onOpen={openCase} />
                  </SplitView>
                ) : cases.error ? (
                  <ErrorState
                    description={getErrorMessage(cases.error, tErrors)}
                    cta={{ label: tc("retry"), onClick: () => void cases.refetch() }}
                  />
                ) : cases.cases.length === 0 ? (
                  <EmptyCases
                    datasetId={id}
                    importMaxBytes={dataset.import_max_bytes}
                    onAddCase={editable ? addCase : undefined}
                    onImport={editable ? (file) => cases.importFile.mutateAsync(file) : undefined}
                    onGenerate={editable ? () => setGenerating(true) : undefined}
                  />
                ) : (
                  <div className="flex min-h-0 flex-1 flex-col gap-4">
                    <SplitView panel={panel}>
                      {byVersion ? (
                        <VersionResults
                          cases={cases.cases}
                          steps={steps}
                          onOpen={visit}
                          onAdd={editable ? addCase : undefined}
                        />
                      ) : (
                        <CaseList
                          cases={cases.cases}
                          offset={page * PAGE_SIZE}
                          activeCaseId={current?.item?.case_id}
                          answers={answers}
                          onOpen={visit}
                          onRemove={
                            editable ? (item) => cases.remove.mutate(item.case_id) : undefined
                          }
                          onAdd={editable ? addCase : undefined}
                        />
                      )}
                    </SplitView>
                    <Pager
                      page={page}
                      pageCount={pageCount}
                      matched={cases.total}
                      total={cases.total}
                      onPage={(next) =>
                        leave(() => {
                          startOver(null);
                          setPage(next);
                        })
                      }
                      counted={t("caseCount", { count: cases.total })}
                    />
                  </div>
                )}
              </ListCard>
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

      {askingAgain && (
        <StartEvalDialog
          agentId={null}
          datasetId={id}
          caseIds={[askingAgain.case_id]}
          onOpenChange={() => setAskingAgain(null)}
        />
      )}
      {!beside && caseEditor}
    </div>
  );
}
