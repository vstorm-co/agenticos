"use client";

import { Archive, ListChecks, RefreshCw, SearchX } from "lucide-react";
import { DocumentIcon as Files } from "@/components/icons/product-icons";

import { use, useEffect, useRef, useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";

import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  ConfirmDialog,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { SyncSourceWizard } from "@/components/rag/sync-source-wizard";
import { ErrorState } from "@/components/states";
import { KBDetailSkeleton } from "@/components/rag/kb-detail-skeleton";
import { KBDetailHeader } from "@/components/rag/kb-detail-header";
import { KBStatsStrip } from "@/components/rag/kb-stats-strip";
import { FileDropZone } from "@/components/rag/file-drop-zone";
import { UploadProgressList } from "@/components/rag/upload-progress-list";
import { DocumentsTable } from "@/components/rag/documents-table";
import { SyncSourcesSection } from "@/components/rag/sync-sources-section";
import { FileViewer } from "@/components/kb/file-viewer";
import { EmbeddingDialog } from "@/components/kb/embedding-dialog";
import { EditKBDetailsDialog } from "@/components/kb/edit-kb-details-dialog";
import { IngestionDialog } from "@/components/kb/ingestion-dialog";
import { IngestionPanel } from "@/components/kb/ingestion-panel";
import { UploadOverrideDialog } from "@/components/kb/upload-override-dialog";
import { ArchiveKBDialog } from "@/components/kb/archive-kb-dialog";
import { KBReview } from "@/components/kb/kb-review";
import { KnowledgeGapsPanel } from "@/components/knowledge-gaps/knowledge-gaps-panel";
import { gapStatus } from "@/lib/knowledge-gap-status";
import { useKBDetail, usePermissions, usePollWhileIngesting, useUrlState } from "@/hooks";
import { useUrlOverlay } from "@/hooks/use-url-state";
import { overrideSize } from "@/lib/ingestion-config";
import type { SyncSourceRead } from "@/lib/rag-api";
import type { IngestionOverride, KBDocument } from "@/types";
import { useTranslations } from "next-intl";
import { useKBArchive } from "@/hooks/use-kb-archive";

interface KBDetailPageProps {
  params: Promise<{ id: string }>;
}

/** Which section of a knowledge base is on screen. `?tab=` from the start (#939). */
type KBTab = "documents" | "ingestion" | "sync" | "gaps";

/** `gaps` only for a caller who may see it: a link naming it otherwise opens the documents. */
function parseTab(value: string | null, maySeeGaps: boolean): KBTab {
  if (value === "gaps") return maySeeGaps ? value : "documents";
  return value === "ingestion" || value === "sync" ? value : "documents";
}

export default function KBDetailPage({ params }: KBDetailPageProps) {
  const t = useTranslations("pages.kb");
  const tGaps = useTranslations("knowledgeGaps");
  const router = useRouter();
  const { id } = use(params);

  // Three sections that used to stack: the documents table, the parser panel and
  // the sync sources. Each carried a comment explaining why it sat under the one
  // above, and each argument was about *reading order on a first visit* - which is
  // not where somebody returns to. Adjusting a parser meant scrolling past every
  // document to reach it (#939).
  //
  // Addressable, so a link can name a section and a reload keeps it - the same
  // reason `/rag`'s own tabs are in the URL.
  //
  // Through `useUrlState`, not a `useState` initializer reading `window`: that
  // renders one value on the server and another in the browser, which costs a
  // hydration mismatch and flashes the documents before the named section
  // appears.
  const [tabParam, setTabParam] = useUrlState("tab");
  // A run in Activity links to the gap topic it drafted.
  const [topicParam, topicView] = useUrlOverlay("topic");
  const [gapStatusParam, setGapStatusParam] = useUrlState("status");
  const setTab = (next: KBTab) => setTabParam(next === "documents" ? null : next);
  const {
    kb,
    documents,
    documentsTotal,
    hasMoreDocuments,
    ingestion,
    ingestionPending,
    syncSources,
    orgIntegrations,
    connectors,
    sectionFailures,
    isLoading,
    loadFailed,
    isLoadingMoreDocs,
    isUploading,
    uploadProgress,
    error,
    refresh,
    refreshIngestion,
    loadMoreDocuments,
    updateDetails,
    updateIngestion,
    updateEmbeddings,
    uploadDocument,
    deleteDocument,
    retryDocument,
    deleteCollection,
    createSyncSource,
    checkSyncSource,
    updateSyncSource,
    resumeSyncSource,
    cloneSyncSource,
    triggerSyncSource,
    deleteSyncSource,
  } = useKBDetail(id);

  // The same per-resource decision as the write routes, including grants. An
  // archived base keeps it for Restore and Delete; everything else is read-only.
  const mayManage = kb?.can_edit === true;
  const archived = kb?.archived_at != null;
  const mayEdit = mayManage && !archived;
  const [archiving, setArchiving] = useState(false);
  const { restore } = useKBArchive();
  // A topic is made of people's questions, which the server shows only to a
  // member who reads every run.
  const { can } = usePermissions();
  const maySeeGaps = can(Perm.runsView);
  const tab = parseTab(tabParam, maySeeGaps);

  const [wizardOpen, setWizardOpen] = useState(false);
  const [creatingSource, setCreatingSource] = useState(false);
  // Kept after the wizard closes, so it does not turn back into the create
  // form while it animates out; opening it to connect is what clears it.
  const [editingSource, setEditingSource] = useState<SyncSourceRead | null>(null);
  // Bumped each time the wizard opens, so a save that finishes after it was
  // dismissed and reopened does not close the newer one.
  const wizardSession = useRef(0);
  const [viewerDoc, setViewerDoc] = useState<KBDocument | null>(null);
  const [ingestionOpen, setIngestionOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [embeddingOpen, setEmbeddingOpen] = useState(false);
  const [overrideOpen, setOverrideOpen] = useState(false);
  /**
   * What a destructive control has asked for and not yet been granted.
   *
   * Three of them, each held on the page rather than beside its button: the
   * document one is raised from a `DataTable` cell and the sync-source one from
   * a row component, and a dialog rendered inside either is a dialog inside a
   * subtree that re-renders on every poll. These were `window.confirm` calls
   * carrying hardcoded English, which no locale could reach and no guard reported
   * either, until #395 started reading a call's arguments.
   */
  const [deletingCollection, setDeletingCollection] = useState(false);
  const [removingDocument, setRemovingDocument] = useState<KBDocument | null>(null);
  const [disconnectingSource, setDisconnectingSource] = useState<SyncSourceRead | null>(null);
  /**
   * Whether a granted one is still in the air. One flag for all three, because
   * only one of these dialogs can be open at a time - and without it the confirm
   * button stays live through the request, so a second click sends a second
   * DELETE and the 404 it earns is toasted over a removal that worked.
   */
  const [confirmBusy, setConfirmBusy] = useState(false);
  /**
   * How the next files added here are to be read, where that is not how the
   * collection reads them.
   *
   * Held on the page rather than inside a dialog because a file arrives three
   * ways - the button, the file dialog, a drag onto anywhere on this page - and
   * all three have to carry it. Kept until it is cleared, since a drag can be a
   * batch; the banner below is what stops that from being a surprise.
   */
  const [uploadOverride, setUploadOverride] = useState<IngestionOverride>({});
  const overrideCount = overrideSize(uploadOverride);
  /**
   * Which part of the organization the next files added here belong to.
   *
   * Held beside the parse departures, for the same reason and with the same
   * lifetime: a file arrives three ways, all three have to carry it, and the
   * banner below is what keeps a value set twenty minutes ago from being a
   * surprise. `""` is none, which is what every upload carried before (#1777).
   */
  const [uploadUnit, setUploadUnit] = useState("");
  /**
   * Chunks across the documents this page has actually fetched.
   *
   * Not the collection's total, and it cannot be: no response this page makes
   * carries one. The strip below says which of the two it is showing.
   */
  const loadedVectors = documents.reduce((sum, doc) => sum + doc.chunk_count, 0);

  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // The loaded documents alone stop the poll as soon as their page has settled,
  // which a large batch does long before the rest of it (#2486).
  usePollWhileIngesting(documents, refreshIngestion, ingestionPending);

  const handleFiles = async (files: FileList | null) => {
    if (!mayEdit || !files || files.length === 0) return;
    for (const file of Array.from(files)) {
      try {
        await uploadDocument(file, uploadOverride, uploadUnit);
      } catch {
        /* toast handled in hook */
      }
    }
  };

  if (isLoading && !kb) return <KBDetailSkeleton tab={tab} showGaps={maySeeGaps} />;
  // A cold failure of a load-bearing read - the collection or its documents -
  // takes the whole page. A failed *refresh* does not reach here: it keeps `kb`
  // and shows the "may be stale" banner below instead.
  if (loadFailed) {
    return (
      <ErrorState
        description={error ?? undefined}
        cta={{ label: t("retry"), onClick: () => refresh() }}
      />
    );
  }
  if (!kb) return null;

  return (
    <FileDropZone
      collectionName={kb.name}
      onFiles={handleFiles}
      className="flex min-h-0 flex-1 flex-col"
    >
      <input
        ref={fileInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={(e) => handleFiles(e.target.files)}
        disabled={isUploading}
      />

      <div data-tour="kb-header">
        <KBDetailHeader
          kb={kb}
          mayEdit={mayManage}
          isLoading={isLoading}
          isUploading={isUploading}
          onRefresh={() => refresh()}
          onEditDetails={() => setDetailsOpen(true)}
          onUploadWithSettings={() => setOverrideOpen(true)}
          onChooseFiles={() => fileInputRef.current?.click()}
          onDelete={() => setDeletingCollection(true)}
          onArchive={() => setArchiving(true)}
          onRestore={() => restore.mutate(kb.id)}
        />
      </div>

      <KBStatsStrip
        scope={kb.scope}
        isDefault={kb.is_default}
        documentsTotal={documentsTotal}
        loadedVectors={loadedVectors}
        hasMoreDocuments={hasMoreDocuments}
        ingestion={ingestion}
      />

      {archived && (
        <Alert className="mb-6">
          <Archive className="h-4 w-4" aria-hidden />
          <AlertTitle>{t("archivedTitle")}</AlertTitle>
          <AlertDescription>{t("archivedDescription")}</AlertDescription>
        </Alert>
      )}
      <ArchiveKBDialog kb={kb} open={archiving} onOpenChange={setArchiving} />

      {mayManage && (
        <KBReview
          kb={kb}
          sources={syncSources}
          onArchive={() => setArchiving(true)}
          onDelete={() => setDeletingCollection(true)}
          onUpdateSource={updateSyncSource}
        />
      )}

      {/* Reached only with a `kb` in hand, so this is a refresh that failed, with
          the sections below still showing the last good answer. */}
      {error && (
        <Alert
          variant="destructive"
          className="mb-6 flex flex-wrap items-center justify-between gap-3"
        >
          <div>
            <AlertTitle>{t("refreshFailedTitle")}</AlertTitle>
            <AlertDescription className="text-destructive/80">
              {t("refreshFailedDescription")}
              <p className="mt-1 text-xs opacity-75">{error}</p>
            </AlertDescription>
          </div>
          <Button variant="outline" size="sm" onClick={() => refresh()} disabled={isLoading}>
            {t("retry")}
          </Button>
        </Alert>
      )}

      {/*
        Loud on purpose, and it stays until it is dismissed. A departure that
        applies to whatever is dropped next, remembered quietly, is how somebody
        re-parses a batch with settings they set twenty minutes ago.
      */}
      {(overrideCount > 0 || uploadUnit !== "") && (
        <div className="border-brand-line bg-brand-subtle mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3">
          <div className="text-foreground space-y-1 text-sm">
            {overrideCount > 0 && (
              <p>
                {t.rich("parsedWithOverrides", {
                  count: overrideCount,
                  strong: (chunks) => <span className="font-medium">{chunks}</span>,
                })}{" "}
                <span className="text-muted-foreground">{t("collectionItselfUnchanged")}</span>
              </p>
            )}
            {uploadUnit !== "" && (
              <p>
                {t.rich("filedUnderNext", {
                  unit: uploadUnit,
                  strong: (chunks) => <span className="font-medium">{chunks}</span>,
                })}
              </p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => setOverrideOpen(true)}>
              {t("review")}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setUploadOverride({});
                setUploadUnit("");
              }}
            >
              {t("revertPendingChanges")}
            </Button>
          </div>
        </div>
      )}

      <UploadProgressList uploads={uploadProgress} />

      {/* Under the stats strip and the override banner, which describe the
          collection rather than any one section and stay above it (#939).

          One `Tabs` root around the strip *and* the panels: a trigger points at
          its panel with `aria-controls`, so a root that closed after the list
          left those references dangling and the visible section with no
          `role="tabpanel"` and no relationship to the tab that chose it. */}
      <Tabs
        value={tab}
        onValueChange={(next) => setTab(next as KBTab)}
        className="flex min-h-0 flex-1 flex-col"
      >
        <TabsList
          className="max-md:gap-0 max-md:[&_svg]:hidden max-md:[&>button]:min-h-11 max-md:[&>button]:min-w-0 max-md:[&>button]:flex-1 max-md:[&>button]:px-1 max-md:[&>button]:text-xs max-md:[&>button]:leading-tight max-md:[&>button]:whitespace-normal max-md:[&>button:nth-child(2)]:flex-[1.6]"
          data-tour="kb-tabs"
        >
          <TabsTrigger value="documents" data-tour="kb-tab-documents">
            <Files className="size-4 shrink-0" aria-hidden />
            {t("documents")}
          </TabsTrigger>
          <TabsTrigger value="ingestion" data-tour="kb-tab-ingestion">
            <ListChecks className="size-4 shrink-0" aria-hidden />
            {t("howDocumentsAreRead")}
          </TabsTrigger>
          <TabsTrigger value="sync" data-tour="kb-tab-sync">
            <RefreshCw className="size-4 shrink-0" aria-hidden />
            {t("syncSources")}
          </TabsTrigger>
          {maySeeGaps && (
            <TabsTrigger value="gaps" data-tour="kb-tab-gaps">
              <SearchX className="size-4 shrink-0" aria-hidden />
              {tGaps("tab")}
            </TabsTrigger>
          )}
        </TabsList>

        <TabsContent value="documents" className="flex min-h-0 flex-1 flex-col">
          <DocumentsTable
            kbId={id}
            documents={documents}
            documentsTotal={documentsTotal}
            hasMoreDocuments={hasMoreDocuments}
            isLoading={isLoading}
            isLoadingMoreDocs={isLoadingMoreDocs}
            mayEdit={mayEdit}
            onLoadMore={() => loadMoreDocuments()}
            onPreview={setViewerDoc}
            onRemove={setRemovingDocument}
            onRetry={(doc) => retryDocument(doc.id, uploadOverride)}
            onChooseFiles={() => fileInputRef.current?.click()}
          />
        </TabsContent>

        <TabsContent value="ingestion" className="flex min-h-0 flex-1 flex-col">
          <div className="flex min-h-0 flex-1 flex-col" data-tour="kb-ingestion">
            <IngestionPanel
              kb={kb}
              onEdit={mayEdit ? () => setIngestionOpen(true) : undefined}
              onEditEmbeddings={mayEdit ? () => setEmbeddingOpen(true) : undefined}
            />
          </div>
        </TabsContent>

        <TabsContent value="sync" className="flex min-h-0 flex-1 flex-col">
          <SyncSourcesSection
            kbId={id}
            syncSources={syncSources}
            connectors={connectors}
            syncSourcesFailed={sectionFailures.syncSources}
            connectorsFailed={sectionFailures.connectors}
            mayEdit={mayEdit}
            onConnect={() => {
              wizardSession.current += 1;
              setEditingSource(null);
              setWizardOpen(true);
            }}
            onEdit={(source) => {
              wizardSession.current += 1;
              setEditingSource(source);
              setWizardOpen(true);
            }}
            onTrigger={(sourceId) => triggerSyncSource(sourceId)}
            onResume={(sourceId) => resumeSyncSource(sourceId)}
            onDisconnect={setDisconnectingSource}
            onRetry={() => refresh()}
          />
        </TabsContent>

        {maySeeGaps && (
          <TabsContent value="gaps" className="flex min-h-0 flex-1 flex-col">
            <div className="flex min-h-0 flex-1 flex-col" data-tour="kb-gaps">
              <KnowledgeGapsPanel
                scope={{ kind: "collection", id }}
                topicId={topicParam}
                onTopicChange={(topic) =>
                  topic === null ? topicView.close() : topicView.open(topic)
                }
                status={gapStatus(gapStatusParam)}
                onStatusChange={(next) => setGapStatusParam(next === "open" ? null : next)}
              />
            </div>
          </TabsContent>
        )}
      </Tabs>

      {/* The count is the collection's, not the table's. Documents page in
          twenty at a time, so `documents.length` would promise to destroy far
          less than the confirm button actually does. */}
      <ConfirmDialog
        open={deletingCollection}
        onOpenChange={setDeletingCollection}
        title={t("deleteCollectionTitle", { name: kb.name })}
        description={t("deleteCollectionWarning", { count: documentsTotal })}
        confirmLabel={t("delete")}
        destructive
        loading={confirmBusy}
        onConfirm={async () => {
          setConfirmBusy(true);
          try {
            await deleteCollection();
          } catch {
            // The hook has already said why. The collection is still there, so
            // this page is still the right one to be on.
            setConfirmBusy(false);
            return;
          }
          // Closed before the navigation rather than left to the unmount: a
          // client route change is not instant, and a modal frozen on its busy
          // label with Cancel disabled is the last thing this page would say.
          setConfirmBusy(false);
          setDeletingCollection(false);
          router.push(ROUTES.RAG);
        }}
      />

      {removingDocument && (
        <ConfirmDialog
          open
          onOpenChange={() => setRemovingDocument(null)}
          title={t("removeDocumentTitle", { filename: removingDocument.filename })}
          description={t("removeDocumentWarning")}
          confirmLabel={t("remove")}
          destructive
          loading={confirmBusy}
          onConfirm={async () => {
            setConfirmBusy(true);
            // `finally`, though `deleteDocument` toasts rather than throwing:
            // the day it stops swallowing, the alternative is a dialog with
            // both buttons dead and an unhandled rejection behind it.
            try {
              await deleteDocument(removingDocument.id);
            } finally {
              setConfirmBusy(false);
              setRemovingDocument(null);
            }
          }}
        />
      )}

      {disconnectingSource && (
        <ConfirmDialog
          open
          onOpenChange={() => setDisconnectingSource(null)}
          title={t("disconnectSourceTitle", { name: disconnectingSource.name })}
          description={t("disconnectSourceWarning")}
          confirmLabel={t("disconnect")}
          destructive
          loading={confirmBusy}
          onConfirm={async () => {
            setConfirmBusy(true);
            try {
              await deleteSyncSource(disconnectingSource.id);
            } finally {
              setConfirmBusy(false);
              setDisconnectingSource(null);
            }
          }}
        />
      )}

      <FileViewer
        kbId={id}
        doc={viewerDoc}
        open={viewerDoc !== null}
        onClose={() => setViewerDoc(null)}
      />

      {detailsOpen && (
        <EditKBDetailsDialog kb={kb} onOpenChange={setDetailsOpen} onSave={updateDetails} />
      )}

      <IngestionDialog
        open={ingestionOpen}
        onOpenChange={setIngestionOpen}
        config={kb.ingestion_config}
        knowledgeBaseName={kb.name}
        deploymentOnly={kb.scope === "app"}
        onSave={updateIngestion}
      />

      <EmbeddingDialog
        open={embeddingOpen}
        onOpenChange={setEmbeddingOpen}
        kb={kb}
        onSave={updateEmbeddings}
      />

      <UploadOverrideDialog
        open={overrideOpen}
        onOpenChange={setOverrideOpen}
        config={kb.ingestion_config}
        override={uploadOverride}
        organizationalUnit={uploadUnit}
        onApply={(next, unit) => {
          setUploadOverride(next);
          setUploadUnit(unit);
        }}
      />

      <SyncSourceWizard
        open={wizardOpen}
        onOpenChange={setWizardOpen}
        connectors={connectors}
        collections={[{ name: kb.collection_name, scope: kb.scope }]}
        defaultCollection={kb.collection_name}
        orgIntegrations={orgIntegrations}
        connectorsFailed={sectionFailures.connectors}
        orgIntegrationsFailed={sectionFailures.orgIntegrations}
        submitting={creatingSource}
        editing={editingSource}
        onUpdate={async (sourceId, data) => {
          const session = wizardSession.current;
          setCreatingSource(true);
          try {
            await updateSyncSource(sourceId, data);
            if (wizardSession.current === session) setWizardOpen(false);
          } finally {
            setCreatingSource(false);
          }
        }}
        onCheck={checkSyncSource}
        onSubmit={async (data) => {
          setCreatingSource(true);
          try {
            await createSyncSource(data);
            setWizardOpen(false);
          } finally {
            setCreatingSource(false);
          }
        }}
        onClone={async (sourceId, collectionName, name) => {
          setCreatingSource(true);
          try {
            await cloneSyncSource(sourceId, collectionName, name);
            setWizardOpen(false);
          } catch {
            /* toast handled in hook */
          } finally {
            setCreatingSource(false);
          }
        }}
      />
    </FileDropZone>
  );
}
