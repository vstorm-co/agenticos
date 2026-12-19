"use client";

import { useState } from "react";
import { FolderOpen, Lock } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Spinner,
} from "@/components/ui";
import { useAppTaskActions } from "@/hooks/use-app-tasks";
import { useProjects } from "@/hooks/use-projects";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { AppTask } from "@/types/app-task";

/** The most projects offered at once; a person who uses more searches Projects for one. */
const PROJECT_CHOICES = 100;

/** A folder name for `words`: no slashes, so the default folder stays two levels deep. */
function segment(words: string): string {
  return words
    .replace(/[/\\]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 120);
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  artifactId: string;
  appTitle: string;
  /** A Project to suggest first: the one the App was opened from. */
  suggestedProjectId?: string | null;
  onCreated: (task: AppTask) => void;
}

/**
 * Start a task in an App (#3712): its name and where its files are kept, said
 * before anything is uploaded - a Project's folder its members see, or a task
 * of the person's own. Personal is never assumed: it is chosen here.
 */
export function NewAppTaskDialog({
  open,
  onOpenChange,
  artifactId,
  appTitle,
  suggestedProjectId = null,
  onCreated,
}: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <NewTaskForm
          artifactId={artifactId}
          appTitle={appTitle}
          suggestedProjectId={suggestedProjectId}
          onCreated={(task) => {
            onOpenChange(false);
            onCreated(task);
          }}
          onCancel={() => onOpenChange(false)}
        />
      )}
    </Dialog>
  );
}

function NewTaskForm({
  artifactId,
  appTitle,
  suggestedProjectId,
  onCreated,
  onCancel,
}: {
  artifactId: string;
  appTitle: string;
  suggestedProjectId: string | null;
  onCreated: (task: AppTask) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("artifacts.tasks");
  const tErrors = useTranslations("errors");
  const tui = useTranslations("ui");
  const { create } = useAppTaskActions();
  const { projects, isLoading } = useProjects({ limit: PROJECT_CHOICES });
  const usable = projects.filter((project) => project.can_use);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<"project" | "personal" | null>(null);
  const [projectId, setProjectId] = useState<string | null>(suggestedProjectId);
  const [folder, setFolder] = useState<string | null>(null);
  const chosenProject = usable.find((project) => project.id === projectId) ?? null;
  // Until the person writes their own, the folder follows the App and the task's name.
  const shownFolder = folder ?? [segment(appTitle), segment(title)].filter(Boolean).join("/");
  const ready =
    title.trim() !== "" &&
    (kind === "personal" || (kind === "project" && chosenProject !== null && shownFolder !== ""));

  function submit() {
    if (!ready) return;
    create.mutate(
      {
        artifactId,
        title: title.trim(),
        destination:
          kind === "project" && chosenProject !== null
            ? { kind: "project", project_id: chosenProject.id, folder: shownFolder.trim() }
            : { kind: "personal" },
      },
      {
        onSuccess: onCreated,
        onError: (error) => toast.error(getErrorMessage(error, tErrors)),
      },
    );
  }

  return (
    <DialogContent className={DIALOG_FORM}>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <DialogHeader>
          <DialogTitle>{t("newTitle")}</DialogTitle>
          <DialogDescription>{t("newWhy", { app: appTitle })}</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="new-task-title">{t("name")}</Label>
          <Input
            id="new-task-title"
            value={title}
            maxLength={200}
            placeholder={t("namePlaceholder")}
            onChange={(event) => setTitle(event.target.value)}
          />
        </div>
        <fieldset className="space-y-2">
          <legend id="new-task-where" className="mb-1.5 text-sm font-medium">
            {t("whereKept")}
          </legend>
          <div
            role="radiogroup"
            aria-labelledby="new-task-where"
            className="grid gap-2 sm:grid-cols-2"
          >
            <DestinationChoice
              selected={kind === "project"}
              icon={FolderOpen}
              title={t("inProject")}
              hint={t("inProjectHint")}
              onSelect={() => setKind("project")}
            />
            <DestinationChoice
              selected={kind === "personal"}
              icon={Lock}
              title={t("personal")}
              hint={t("personalHint")}
              onSelect={() => setKind("personal")}
            />
          </div>
        </fieldset>
        {kind === "project" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="new-task-project">{t("project")}</Label>
              <Select value={projectId ?? ""} onValueChange={setProjectId}>
                <SelectTrigger id="new-task-project">
                  <SelectValue
                    placeholder={isLoading ? t("loadingProjects") : t("chooseProject")}
                  />
                </SelectTrigger>
                <SelectContent>
                  {usable.map((project) => (
                    <SelectItem key={project.id} value={project.id}>
                      {project.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {!isLoading && usable.length === 0 && (
                <p className="text-muted-foreground text-xs">{t("noUsableProjects")}</p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-task-folder">{t("folder")}</Label>
              <Input
                id="new-task-folder"
                value={shownFolder}
                maxLength={500}
                onChange={(event) => setFolder(event.target.value)}
              />
              <p className="text-muted-foreground text-xs">{t("folderHint")}</p>
            </div>
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            {tui("cancel")}
          </Button>
          <Button type="submit" disabled={!ready || create.isPending}>
            {create.isPending && <Spinner className="h-4 w-4" />}
            {t("start")}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}

function DestinationChoice({
  selected,
  icon: Icon,
  title,
  hint,
  onSelect,
}: {
  selected: boolean;
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  hint: string;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      className={cn(
        "flex items-start gap-2.5 rounded-xl border p-3 text-left transition-colors",
        selected ? "border-foreground/40 bg-foreground/5" : "hover:bg-foreground/3",
      )}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" />
      <span className="space-y-0.5">
        <span className="block text-sm font-medium">{title}</span>
        <span className="text-muted-foreground block text-xs">{hint}</span>
      </span>
    </button>
  );
}
