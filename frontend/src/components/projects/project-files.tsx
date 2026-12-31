"use client";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { useMemo, useRef, useState } from "react";
import { FolderPlus, FolderUp, Plus, Upload, Laptop, Users, Settings2 } from "lucide-react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";

import { toast } from "sonner";
import { readProjectDrop } from "@/lib/project-drop";
import { ProjectFileEditor } from "./project-file-editor";
import { FileDropZone } from "@/components/rag/file-drop-zone";
import { UploadProgressList } from "@/components/rag/upload-progress-list";
import { FileExplorer, type FolderState } from "@/components/sandboxes/workspace-explorer";
import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  FormField,
  Input,
} from "@/components/ui";
import { useProjectFiles } from "@/hooks/use-projects";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import type { FileSource } from "@/lib/workspace-files";
import type { Project } from "@/types/projects";
import { useShell } from "@/hooks/use-shell";
import { isDesktopShell } from "@/lib/desktop/shell";
import { useProjectFolder } from "@/hooks/use-project-folder";
import { ProjectFolderChoice } from "./project-folder-choice";
import { ProjectFolderExplorer } from "./project-folder-explorer";

interface ProjectFilesProps {
  project: Project;
  folders?: FolderState;
  /** Where the page keeps its actions; without one they stand over the files. */
  actionsSlot?: HTMLElement | null;
}

/**
 * The project's container, browsable - and, for whoever may work in it, the
 * place to put files and folders every agent in the project then finds.
 */
export function ProjectFiles({ project, folders, actionsSlot = null }: ProjectFilesProps) {
  const shell = useShell();
  const local = useProjectFolder(project.id);
  if (!project.can_use || !isDesktopShell(shell) || !local.available) {
    return <SharedProjectFiles project={project} folders={folders} actionsSlot={actionsSlot} />;
  }
  return (
    <DesktopProjectFiles
      key={project.id}
      project={project}
      folders={folders}
      actionsSlot={actionsSlot}
    />
  );
}

function DesktopProjectFiles({ project, folders, actionsSlot = null }: ProjectFilesProps) {
  const t = useTranslations("projects.localFolder");
  const local = useProjectFolder(project.id);
  const [choice, setView] = useState<"local" | "shared" | null>(null);
  const view = choice ?? (local.target ? "local" : "shared");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const tw = useTranslations("chat.controls.workOn");
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          className="flex gap-1"
          data-tour="project-file-location"
          data-view-switch
          role="group"
          aria-label={t("fileLocation")}
        >
          <Button
            size="sm"
            variant={view === "shared" ? "secondary" : "ghost"}
            aria-pressed={view === "shared"}
            onClick={() => setView("shared")}
          >
            <Users className="size-4" aria-hidden />
            {t("sharedFiles")}
          </Button>
          <Button
            size="sm"
            variant={view === "local" ? "secondary" : "ghost"}
            aria-pressed={view === "local"}
            onClick={() => setView("local")}
          >
            <Laptop className="size-4" aria-hidden />
            {t("localFiles")}
          </Button>
        </div>
        {view === "local" && local.target && (
          <Button size="sm" variant="ghost" onClick={() => setSettingsOpen(true)}>
            <Settings2 className="size-4" aria-hidden />
            {t("manage")}
          </Button>
        )}
      </div>
      <p className="text-muted-foreground text-xs leading-relaxed">
        {view === "shared" ? t("sharedHint") : t("privateHint")}
      </p>
      {view === "shared" ? (
        <SharedProjectFiles project={project} folders={folders} actionsSlot={actionsSlot} />
      ) : local.target ? (
        <>
          <div className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            <span className="min-w-0 truncate font-mono" title={local.target.folder}>
              {local.target.folder}
            </span>
            <span>{tw(`mode.${local.target.mode}`)}</span>
          </div>
          <ProjectFolderExplorer root={local.target.folder} />
        </>
      ) : (
        <ProjectFolderChoice value={null} onChange={(target) => local.bind(project.id, target)} />
      )}
      <Dialog open={settingsOpen} onOpenChange={setSettingsOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{t("manage")}</DialogTitle>
          </DialogHeader>
          <ProjectFolderChoice
            value={local.target}
            onChange={(target) => {
              local.bind(project.id, target);
              setSettingsOpen(false);
            }}
          />
        </DialogContent>
      </Dialog>
    </div>
  );
}

function SharedProjectFiles({ project, folders, actionsSlot = null }: ProjectFilesProps) {
  const t = useTranslations("projects");
  const { files, isLoading, error, upload, uploads, addFolder, move, remove } = useProjectFiles(
    project.id,
  );
  const source = useMemo<FileSource>(() => ({ kind: "project", id: project.id }), [project.id]);
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const [folderOpen, setFolderOpen] = useState(false);
  const [folderName, setFolderName] = useState("");
  const [pendingRemove, setPendingRemove] = useState<string[] | null>(null);

  function picked(list: FileList | null) {
    const chosen = Array.from(list ?? []);
    if (chosen.length > 0) upload.mutate({ files: chosen, folder: "" });
  }

  const writable =
    project.can_use && !["queued", "running"].includes(project.workspace_move?.status ?? "");
  const toolbar = writable ? (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button data-phone-create data-tour="project-files-add" disabled={upload.isPending}>
          <Plus aria-hidden />
          <span className="max-md:sr-only">{t("addFiles")}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" data-phone-actions>
        <DropdownMenuItem onSelect={() => filesInput.current?.click()}>
          <Upload aria-hidden />
          {t("uploadFiles")}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => folderInput.current?.click()}>
          <FolderUp aria-hidden />
          {t("uploadFolder")}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => setFolderOpen(true)}>
          <FolderPlus aria-hidden />
          {t("newFolder")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  ) : undefined;
  const pickers = writable && (
    <>
      <input
        ref={filesInput}
        type="file"
        multiple
        hidden
        aria-label={t("uploadFiles")}
        onChange={(event) => {
          picked(event.target.files);
          event.target.value = "";
        }}
      />
      <input
        ref={folderInput}
        type="file"
        hidden
        aria-label={t("uploadFolder")}
        // A folder picker: each file carries its path inside the folder.
        {...{ webkitdirectory: "", directory: "" }}
        onChange={(event) => {
          picked(event.target.files);
          event.target.value = "";
        }}
      />
    </>
  );

  // A project with nothing in it is a place to put the first files, not two
  // empty panes - a folder tree saying it is empty beside a viewer with nothing
  // to show.
  const empty = files !== null && files.total === 0;

  const explorer = empty ? (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-4 px-3 py-12 text-center sm:px-6">
      <EmptyIllustration icon={Upload} />
      <div className="max-w-md space-y-1">
        <p className="text-foreground text-base font-semibold">{t("noFilesYet")}</p>
        <p className="text-muted-foreground text-sm">
          {writable ? (
            <>
              <span className="sm:hidden">{t("noFilesMobileHint")}</span>
              <span className="hidden sm:inline">{t("noFilesHint")}</span>
            </>
          ) : (
            t("noFilesViewer")
          )}
        </p>
      </div>
      {writable && (
        <div className="flex flex-wrap justify-center gap-2">
          <Button onClick={() => filesInput.current?.click()} disabled={upload.isPending}>
            <Upload aria-hidden />
            {t("uploadFiles")}
          </Button>
          <Button
            variant="outline"
            onClick={() => folderInput.current?.click()}
            disabled={upload.isPending}
          >
            <FolderUp aria-hidden />
            {t("uploadFolder")}
          </Button>
        </div>
      )}
      {toolbar && actionsSlot && createPortal(toolbar, actionsSlot)}
    </div>
  ) : (
    <div className="flex min-h-0 flex-1 flex-col">
      <FileExplorer
        folders={folders}
        key={project.id}
        source={source}
        files={files}
        isLoading={isLoading}
        error={error}
        toolbar={toolbar}
        actionsSlot={actionsSlot}
        onRemove={writable ? (path) => setPendingRemove([path]) : undefined}
        onRemoveMany={writable ? setPendingRemove : undefined}
        onUpload={writable ? (files, folder) => upload.mutate({ files, folder }) : undefined}
        onMove={
          writable
            ? async (source, destination) => {
                await move.mutateAsync({ source, destination });
              }
            : undefined
        }
        renderEditor={
          writable ? (path) => <ProjectFileEditor projectId={project.id} path={path} /> : undefined
        }
      />
    </div>
  );

  const content = (
    <>
      {pickers}
      <UploadProgressList uploads={uploads} limit={1} />
      {explorer}
    </>
  );

  return (
    // Down to the bottom of the screen, as the folder page's reader is: the files
    // are what the tab is for, and a fixed floor left half the screen empty.
    <div className="flex min-h-0 flex-1 flex-col">
      {project.can_use && !writable && (
        <p
          role="status"
          className="text-muted-foreground bg-muted/50 mb-3 rounded-xl px-4 py-3 text-sm"
        >
          {t("sandbox.paused")}
        </p>
      )}
      {/* A file dropped anywhere on the tab lands in the project, as one dropped
          on a knowledge base lands in it - for whoever may add files. */}
      {writable ? (
        <FileDropZone
          collectionName={project.name}
          onFiles={picked}
          onTransfer={(transfer) =>
            void readProjectDrop(
              transfer,
              (files) => upload.mutate({ files, folder: "" }),
              () => toast.error(t("fileManager.folderReadFailed")),
            )
          }

          className="flex min-h-0 flex-1 flex-col"
        >
          {content}
        </FileDropZone>
      ) : (
        content
      )}

      <Dialog open={folderOpen} onOpenChange={setFolderOpen}>
        <DialogContent className={DIALOG_CONFIRM}>
          <DialogHeader>
            <DialogTitle>{t("newFolder")}</DialogTitle>
          </DialogHeader>
          <FormField label={t("folderName")} htmlFor="project-folder-name">
            <Input
              id="project-folder-name"
              value={folderName}
              onChange={(event) => setFolderName(event.target.value)}
              placeholder={t("folderPlaceholder")}
            />
          </FormField>
          <DialogFooter>
            <Button variant="outline" onClick={() => setFolderOpen(false)}>
              {t("cancel")}
            </Button>
            <Button
              loading={addFolder.isPending}
              disabled={!folderName.trim()}
              onClick={async () => {
                await addFolder.mutateAsync(folderName.trim());
                setFolderName("");
                setFolderOpen(false);
              }}
            >
              {t("create")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {pendingRemove !== null && (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && setPendingRemove(null)}
          title={
            pendingRemove.length === 1
              ? t("removeTitle", { path: pendingRemove[0] ?? "" })
              : t("removeManyTitle", { count: pendingRemove.length })
          }
          description={t("removeBody")}
          confirmLabel={t("remove")}
          destructive
          loading={remove.isPending}
          onConfirm={async () => {
            for (const path of pendingRemove) await remove.mutateAsync(path);
            setPendingRemove(null);
          }}
        />
      )}
    </div>
  );
}
