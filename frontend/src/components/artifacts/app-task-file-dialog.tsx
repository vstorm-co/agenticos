"use client";

import { useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FolderOpen, Monitor, Paperclip, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { FileIcon } from "@/components/files/file-icon";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Spinner,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import type { ChooseRequest } from "@/hooks/use-app-task-bridge";
import { useAppTaskActions } from "@/hooks/use-app-tasks";
import { getErrorMessage } from "@/lib/api-error";
import { APP_TASK_ACCEPT } from "@/lib/app-tasks-api";
import { DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { formatBytes } from "@/lib/utils";
import { listProjectFiles } from "@/lib/projects-api";
import { qk } from "@/lib/query-keys";
import type { AppTaskFile } from "@/types/app-task";

/** The most files one `files` field takes - `MAX_FIELD_FILES`. */
const MAX_FILES = 20;

interface Props {
  request: ChooseRequest | null;
  /** The files added, in the order chosen; null when the person closed the dialog. */
  onDone: (files: AppTaskFile[] | null) => void;
}

/**
 * Files a page asked the person for (#3712): from their computer, or from the
 * task's Project as each file is now. Whatever is added becomes the task's own
 * input - the page hears the names and ids, never a path or a byte it was not given.
 */
export function AppTaskFileDialog({ request, onDone }: Props) {
  return (
    <Dialog open={request !== null} onOpenChange={(open) => !open && onDone(null)}>
      {request !== null && (
        <FileDialogContent
          key={`${request.task ? request.task.id : request.requestId}-${request.field}`}
          request={request}
          onDone={onDone}
        />
      )}
    </Dialog>
  );
}

function FileDialogContent({
  request,
  onDone,
}: {
  request: ChooseRequest;
  onDone: Props["onDone"];
}) {
  const t = useTranslations("artifacts.tasks");
  const tErrors = useTranslations("errors");
  const tui = useTranslations("ui");
  const { upload, choose } = useAppTaskActions();
  const projectId = request.task ? request.task.project_id : request.destination.project_id;
  const [tab, setTab] = useState<"computer" | "project">("computer");
  const [local, setLocal] = useState<File[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const limit = request.multiple ? MAX_FILES : 1;

  const listing = useQuery({
    queryKey: qk.projects.files(projectId ?? ""),
    queryFn: () => listProjectFiles(projectId ?? ""),
    enabled: projectId !== null && tab === "project",
    retry: false,
  });
  const projectFiles = useMemo(() => {
    const wanted = filter.trim().toLowerCase();
    return (listing.data?.items ?? []).filter(
      (item) => !item.is_dir && (wanted === "" || item.path.toLowerCase().includes(wanted)),
    );
  }, [listing.data, filter]);

  const chosen = tab === "computer" ? local.length : picked.length;

  async function add() {
    setBusy(true);
    const added: AppTaskFile[] = [];
    try {
      const task = request.task ?? (await request.start());
      if (task === null) return; // The frame reloaded while creating the task.
      if (tab === "computer") {
        for (const file of local) {
          added.push(await upload.mutateAsync({ task, field: request.field, file }));
        }
      } else if (projectId !== null) {
        for (const path of picked) {
          added.push(await choose.mutateAsync({ task, field: request.field, projectId, path }));
        }
      }
      onDone(added);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      // What was added before the refusal stays the task's: the page hears of it.
      if (added.length > 0) onDone(added);
    } finally {
      setBusy(false);
    }
  }

  return (
    <DialogContent className={`${DIALOG_FORM} ${DIALOG_COLUMN}`}>
      <DialogHeader>
        <DialogTitle>{request.multiple ? t("chooseFiles") : t("chooseFile")}</DialogTitle>
        <DialogDescription>
          {request.task ? t("chooseWhy", { task: request.task.title }) : t("automaticWhy")}
        </DialogDescription>
        {!request.task && (
          <div className="bg-muted/40 space-y-1 rounded-xl border px-3 py-3 text-left text-sm">
            <div className="flex items-center gap-2 font-medium">
              <FolderOpen className="size-4 shrink-0" aria-hidden />
              {request.projectName}
            </div>
            <div className="font-mono text-xs break-all">
              {request.destination.root}
              {request.destination.group_by && (
                <span className="text-muted-foreground">{`/{${request.destination.group_by}}`}</span>
              )}
            </div>
            <div className="text-muted-foreground text-xs">
              {request.destination.layout === "flat" ? t("flatFiles") : t("separateFiles")} ·{" "}
              {request.destination.collision === "timestamp" ? t("timestamp") : t("stopCollision")}
            </div>
          </div>
        )}
      </DialogHeader>
      <Tabs
        value={tab}
        onValueChange={(value) => setTab(value === "project" ? "project" : "computer")}
        className="min-h-0 flex-1"
      >
        <TabsList>
          <TabsTrigger value="computer">
            <Monitor className="h-4 w-4" aria-hidden />
            {t("fromComputer")}
          </TabsTrigger>
          {projectId !== null && (
            <TabsTrigger value="project">
              <FolderOpen className="h-4 w-4" aria-hidden />
              {t("fromProject")}
            </TabsTrigger>
          )}
        </TabsList>
        <TabsContent value="computer" className="space-y-3 pt-3">
          <input
            ref={input}
            type="file"
            className="sr-only"
            tabIndex={-1}
            aria-hidden
            accept={APP_TASK_ACCEPT}
            multiple={request.multiple}
            onChange={(event) => {
              const files = Array.from(event.target.files ?? []);
              setLocal((before) =>
                (request.multiple ? [...before, ...files] : files).slice(0, limit),
              );
              event.target.value = "";
            }}
          />
          <Button variant="outline" onClick={() => input.current?.click()} disabled={busy}>
            <Paperclip className="h-4 w-4" aria-hidden />
            {request.multiple ? t("browseFiles") : t("browseFile")}
          </Button>
          <p className="text-muted-foreground text-xs">{t("acceptedTypes")}</p>
          <ul className="space-y-2">
            {local.map((file, index) => (
              <li
                key={`${index}-${file.name}`}
                className="flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm"
              >
                <FileIcon name={file.name} className="h-4 w-4 shrink-0" />
                <span className="min-w-0 flex-1 truncate">{file.name}</span>
                <span className="text-muted-foreground text-xs tabular-nums">
                  {formatBytes(file.size)}
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7"
                  aria-label={t("removeChosen", { name: file.name })}
                  disabled={busy}
                  onClick={() => setLocal((before) => before.filter((_, i) => i !== index))}
                >
                  <X className="h-3.5 w-3.5" />
                </Button>
              </li>
            ))}
          </ul>
        </TabsContent>
        {projectId !== null && (
          <TabsContent value="project" className="flex min-h-0 flex-col gap-3 pt-3">
            <Input
              value={filter}
              placeholder={t("searchProjectFiles")}
              aria-label={t("searchProjectFiles")}
              onChange={(event) => setFilter(event.target.value)}
            />
            {listing.isLoading ? (
              <Spinner />
            ) : listing.isError ? (
              <p className="text-destructive-ink text-sm">
                {getErrorMessage(listing.error, tErrors)}
              </p>
            ) : projectFiles.length === 0 ? (
              <p className="text-muted-foreground text-sm">{t("noProjectFiles")}</p>
            ) : (
              <ul className="max-h-72 space-y-1 overflow-y-auto">
                {projectFiles.map((item) => {
                  const checked = picked.includes(item.path);
                  const id = `task-pick-${item.path}`;
                  return (
                    <li key={item.path} className="flex items-center gap-2 rounded-md px-1.5 py-1">
                      <Checkbox
                        id={id}
                        checked={checked}
                        disabled={busy || (!checked && picked.length >= limit && request.multiple)}
                        onCheckedChange={(value) =>
                          setPicked((before) =>
                            value === true
                              ? request.multiple
                                ? [...before, item.path]
                                : [item.path]
                              : before.filter((path) => path !== item.path),
                          )
                        }
                      />
                      <label
                        htmlFor={id}
                        className="flex min-w-0 flex-1 items-center gap-2 text-sm"
                      >
                        <FileIcon name={item.path} className="h-4 w-4 shrink-0" />
                        <span className="truncate">{item.path}</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
          </TabsContent>
        )}
      </Tabs>
      <DialogFooter>
        <Button variant="outline" onClick={() => onDone(null)} disabled={busy}>
          {tui("cancel")}
        </Button>
        <Button onClick={() => void add()} disabled={busy || chosen === 0}>
          {busy && <Spinner className="h-4 w-4" />}
          {t("addFiles", { count: chosen })}
        </Button>
      </DialogFooter>
    </DialogContent>
  );
}
