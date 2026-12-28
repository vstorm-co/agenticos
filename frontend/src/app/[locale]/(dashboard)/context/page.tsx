"use client";

import { useState } from "react";
import type { ReactNode } from "react";
import { FileText, Lock, Plus, Trash2 } from "lucide-react";

import { toast } from "sonner";

import { useAudienceAccess } from "@/components/sharing/audience-chip";
import { ROUTES } from "@/lib/constants";
import { ListFilters } from "@/components/ui/list-filters";
import { AddToAgent } from "@/components/agents/add-to-agent";
import { useUrlOverlay } from "@/hooks/use-url-state";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { PageHeader } from "@/components/dashboard/page-header";
import { ContextCard } from "@/components/context/context-card";
import { ContextEditor } from "@/components/context/context-editor";
import { ProposedContextChanges } from "@/components/context/proposed-context-changes";
import { CreateContextDialog } from "@/components/context/create-context-dialog";
import {
  draftFromFilename,
  type ContextDraft,
  type ContextDraftFields,
} from "@/components/context/file-name";
import { FileDropOverlay } from "@/components/files";
import { EditorLoading } from "@/components/files/editor-loading";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { EmptyState, ErrorState } from "@/components/states";
import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  Pager,
  SearchInput,
  useDebounced,
} from "@/components/ui";
import { GroupFilter, NothingSharedWithGroup } from "@/components/groups/group-filter";
import { usePermissions, useUrlState } from "@/hooks";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { useFileDrop } from "@/hooks/use-file-drop";
import { useContextFile, useContextFiles } from "@/hooks/use-context";
import type { ContextEdit, ContextSort } from "@/hooks/use-context";
import { getErrorMessage } from "@/lib/api-error";
import { readsAsText, resolveFileKind } from "@/lib/file-kinds";
import { clientId } from "@/lib/ids";
import { cn, formatBytes } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import type { ContextFileSummary } from "@/types/providers";
import { useTranslations } from "next-intl";
import { DIALOG_BROAD, DIALOG_FILL } from "@/lib/dialog-sizes";

/** One pressed-or-not sort control. */
function Chip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "touch:min-h-10 touch-manipulation rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
        active
          ? "bg-primary text-primary-foreground border-transparent"
          : "text-muted-foreground hover:bg-accent hover:text-foreground border-border",
      )}
    >
      {children}
    </button>
  );
}

/**
 * A dropped file bigger than this is not a context file.
 *
 * An injected file is spliced into every run's prompt and a linked one is read
 * whole when the tool is called, so the interesting limit here is the model's
 * window rather than the disk's - a megabyte of text is a quarter of a million
 * tokens. The refusal points at the knowledge base, which is what a document
 * that large is for.
 */
const MAX_DROP_BYTES = 1024 * 1024;

export default function ContextPage() {
  const t = useTranslations("pages.context");
  const tCtx = useTranslations("context");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<ContextSort>("name");
  const [page, setPage] = useState(0);
  const search = useDebounced(query);
  // In the address, so a group's files are a link somebody can send.
  const [groupId, setGroupId] = useUrlState("group");
  const { files, total, isLoading, error, refetch, remove } = useContextFiles({
    search,
    sort,
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
    groupId,
  });
  const { can, isLoading: isLoadingPermissions } = usePermissions();

  const phone = usePhoneLayout();
  const [dialogFile, setDialogFile] = useState<ContextFileSummary | null>(null);
  const [fileId, detail] = useUrlOverlay("file");
  // Only a listed file supplies its access flag. Never infer edit access from a URL.
  const selected = dialogFile ?? files.find((entry) => entry.id === fileId) ?? null;
  const access = useAudienceAccess(selected?.visibility, selected?.shared_groups);
  const dismiss = () => (dialogFile ? setDialogFile(null) : detail.close());
  const [pendingDelete, setPendingDelete] = useState<ContextFileSummary | null>(null);
  const {
    file,
    error: fileError,
    refetch: refetchFile,
    save,
  } = useContextFile(selected?.id ?? null);
  const [createOpen, setCreateOpen] = useState(false);
  // Files somebody dropped, oldest first. Each one opens the create dialog
  // prefilled and is taken off the queue once it has been created, because the
  // decision the dialog exists to ask - inject or link - is per file and a drop
  // must not answer it for anybody.
  const [dropped, setDropped] = useState<ContextDraft[]>([]);

  const canCreate = can(Perm.contextCreate);
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const isSearching = search.trim() !== "";
  const isFiltering = isSearching || groupId !== null;

  const closeEditor = () => {
    useUnsavedChangesStore
      .getState()
      .leave(dismiss, selected ? [`context-editor:${selected.id}`] : []);
  };

  async function handleSave(edit: ContextEdit) {
    await save.mutateAsync(edit);
    dismiss();
  }

  /**
   * Files dropped on the page, as drafts for the dialog.
   *
   * Read here rather than uploaded: a context file is a body in a column, so
   * there is nothing to upload - the text becomes the field somebody is about to
   * edit. What is refused is refused with a reason, one toast per cause rather
   * than one per file, and whatever is left is still queued: dropping a folder
   * with a PDF in it should not throw away the three Markdown files beside it.
   */
  async function acceptDropped(files: File[]) {
    const text = files.filter((entry) => readsAsText(resolveFileKind(entry.name, entry.type)));
    // Text is not enough: `readsAsText` admits HTML and source files, and a
    // context file's format is one of five words. `page.html` would otherwise
    // become a file called `page` whose HTML body is labelled Markdown.
    const declarable = text
      .map((entry) => ({ entry, draft: draftFromFilename(entry.name) }))
      .filter(
        (candidate): candidate is { entry: File; draft: ContextDraftFields } =>
          candidate.draft !== null,
      );
    const small = declarable.filter((candidate) => candidate.entry.size <= MAX_DROP_BYTES);
    if (text.length < files.length) {
      toast.error(tCtx("droppedNotText", { count: files.length - text.length }));
    }
    if (declarable.length < text.length) {
      toast.error(tCtx("droppedUnknownFormat", { count: text.length - declarable.length }));
    }
    if (small.length < declarable.length) {
      toast.error(
        tCtx("droppedTooLarge", {
          count: declarable.length - small.length,
          max: formatBytes(MAX_DROP_BYTES),
        }),
      );
    }
    if (small.length === 0) return;
    const drafts = await Promise.all(
      small.map(async ({ entry, draft }) => ({
        key: clientId(),
        ...draft,
        content: await entry.text(),
      })),
    );
    setDropped(drafts);
  }

  const { isDragging } = useFileDrop({ onFiles: acceptDropped, disabled: !canCreate });
  const draft = dropped[0] ?? null;

  const isBusy = isLoading || isLoadingPermissions;

  const header = (
    <PageHeader
      title={t("context")}
      description={t("contextStandingKnowledge")}
      actions={
        canCreate ? (
          <Button data-phone-create data-tour="context-new" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            <span className="max-md:sr-only">{t("newContext")}</span>
          </Button>
        ) : undefined
      }
    />
  );

  if (!isBusy && !can(Perm.contextView)) {
    return (
      <div className="flex flex-1 flex-col space-y-4">
        {header}
        <EmptyState
          icon={Lock}
          title={t("youCannotSeeOrganization")}
          description={t("askAdministratorAccessContext")}
        />
      </div>
    );
  }

  if (isBusy) {
    return (
      <div className="flex flex-1 flex-col space-y-4">
        {header}
        <ListCard layout="grid" fill namedByPage title={t("contextFiles")} counted={null}>
          <CatalogLoading kind="document" />
        </ListCard>
      </div>
    );
  }

  const confirmDelete = pendingDelete !== null && (
    <ConfirmDialog
      open
      onOpenChange={() => setPendingDelete(null)}
      title={tc("deleteNamedConfirm", { name: pendingDelete.name })}
      description={t("agentsBoundContextWill")}
      confirmLabel={t("delete")}
      destructive
      loading={remove.isPending}
      onConfirm={async () => {
        await remove.mutateAsync(pendingDelete.id);
        if (selected?.id === pendingDelete.id) dismiss();
        setPendingDelete(null);
      }}
    />
  );
  const renderHeading =
    selected && !dialogFile
      ? (commands: ReactNode) => (
          <PageHeader
            breadcrumbs={[
              { label: t("contextFiles"), href: ROUTES.CONTEXT },
              { label: selected.name },
            ]}
            title={selected.name}
            phoneIcon={<FileText />}
            access={access}
            onPhoneBack={closeEditor}
            secondaryActions={
              <>
                <AddToAgent resource={{ kind: "context", id: selected.id }} name={selected.name} />
                {commands}
              </>
            }
            menu={[
              selected.can_edit === true && {
                kind: "item",
                icon: Trash2,
                label: tc("deleteNamed", { name: selected.name }),
                destructive: true,
                disabled: save.isPending,
                onSelect: () => setPendingDelete(selected),
              },
            ]}
          />
        )
      : undefined;
  const editor =
    selected &&
    (fileError ? (
      <ErrorState
        description={getErrorMessage(fileError, tErrors)}
        cta={{ label: tc("retry"), onClick: () => void refetchFile() }}
      />
    ) : file === undefined ? (
      <EditorLoading kind="context" canEdit={selected.can_edit === true} />
    ) : (
      <ContextEditor
        key={file.id}
        file={file}
        canEdit={selected.can_edit === true}
        isSaving={save.isPending}
        onSave={handleSave}
        onCancel={closeEditor}
        renderHeading={renderHeading}
        onDelete={() => setPendingDelete(selected)}
      />
    ));
  if (selected && !dialogFile) {
    return (
      <section className="flex min-h-0 flex-1 flex-col gap-3">
        {(fileError || file === undefined) && renderHeading?.(null)}
        {editor}
        {confirmDelete}
      </section>
    );
  }

  const controls =
    isFiltering || total > 0 ? (
      <div data-phone-search className="flex min-w-0 flex-wrap items-center gap-2">
        <SearchInput
          value={query}
          onChange={(next) => {
            setQuery(next);
            setPage(0);
          }}
          placeholder={t("searchContext")}
          className="min-w-0 flex-1 md:w-56 md:flex-none max-md:[&_input]:h-11"
        />
        <ListFilters
          compact
          mobilePopover
          active={Number(groupId !== null) + Number(sort !== "name")}
        >
          <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
            <GroupFilter
              value={groupId}
              onChange={(next) => {
                setGroupId(next);
                setPage(0);
              }}
            />
            <div className="flex flex-wrap items-center gap-1.5 sm:ml-auto">
              <span className="text-muted-foreground text-xs">{t("sort")}</span>
              <Chip
                active={sort === "name"}
                onClick={() => {
                  setSort("name");
                  setPage(0);
                }}
              >
                {t("name")}
              </Chip>
              <Chip
                active={sort === "updated"}
                onClick={() => {
                  setSort("updated");
                  setPage(0);
                }}
              >
                {t("recentlyUpdated")}
              </Chip>
            </div>
          </div>
        </ListFilters>
      </div>
    ) : undefined;

  return (
    <div className="flex flex-1 flex-col space-y-4">
      {header}

      <ProposedContextChanges canEdit={canCreate} />

      <ListCard
        layout="grid"
        fill
        data-tour="context-list"
        namedByPage
        title={t("contextFiles")}
        counted={error ? null : t("contextCount", { count: total })}
        empty={!error && !isFiltering && total === 0}
        controls={controls}
      >
        <div className="space-y-4">
          {error ? (
            <ErrorState
              description={getErrorMessage(error, tErrors)}
              cta={{ label: tc("retry"), onClick: () => void refetch() }}
            />
          ) : files.length === 0 && groupId !== null && !isSearching ? (
            <NothingSharedWithGroup groupId={groupId} />
          ) : files.length === 0 ? (
            <ListCardEmpty
              onClearFilters={
                isFiltering
                  ? () => {
                      setQuery("");
                      setGroupId(null);
                      setPage(0);
                    }
                  : undefined
              }
              icon={FileText}
              title={isFiltering ? t("noContextMatches") : t("noContextYet")}
              description={
                isFiltering
                  ? t("namesDescriptionsSearched")
                  : canCreate
                    ? t("addSomethingYourAgents")
                    : t("nobodyHasAddedContext")
              }
              cta={
                canCreate && !isFiltering
                  ? {
                      repeatsPageCreate: true,
                      label: (
                        <>
                          <Plus className="h-3.5 w-3.5" />
                          {t("newContext2")}
                        </>
                      ),
                      onClick: () => setCreateOpen(true),
                    }
                  : undefined
              }
            />
          ) : (
            <>
              <div className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                {files.map((entry) => (
                  <ContextCard
                    key={entry.id}
                    file={entry}
                    onOpen={() => (phone ? detail.open(entry.id) : setDialogFile(entry))}
                  />
                ))}
              </div>
              <Pager
                page={page}
                pageCount={pageCount}
                matched={total}
                total={total}
                onPage={setPage}
                counted={t("contextCount", { count: total })}
              />
            </>
          )}
        </div>
      </ListCard>

      <Dialog
        open={selected !== null}
        onOpenChange={(open) => {
          if (!open) closeEditor();
        }}
      >
        {selected !== null && (
          <DialogContent className={cn(DIALOG_FILL, DIALOG_BROAD)}>
            <DialogHeader>
              <DialogTitle className="font-mono">{selected.name}</DialogTitle>
              <DialogDescription className="max-md:sr-only">
                {t("nameHowItIsReferred")}
              </DialogDescription>
            </DialogHeader>
            {editor}
          </DialogContent>
        )}
      </Dialog>

      {/* Keyed on the draft, so a queued file seeds the fields on mount rather
          than being written into a form somebody may already be editing. */}
      <CreateContextDialog
        key={draft?.key ?? "blank"}
        open={createOpen || draft !== null}
        initial={draft ?? undefined}
        remaining={Math.max(0, dropped.length - 1)}
        onCreated={() => {
          setDropped((queue) => queue.slice(1));
          setCreateOpen(false);
        }}
        onOpenChange={(next) => {
          if (next) return;
          setCreateOpen(false);
          // Cancelling abandons the whole drop rather than advancing through it:
          // whoever closed the dialog closed it, and offering them the next file
          // of nine is a dialog that will not go away.
          setDropped([]);
        }}
      />

      {/* Only for somebody who could act on a drop - see `disabled` above. */}
      <FileDropOverlay
        active={isDragging}
        title={tCtx("dropToCreate")}
        hint={tCtx("dropWhatIsTaken", { max: formatBytes(MAX_DROP_BYTES) })}
      />

      {confirmDelete}
    </div>
  );
}
