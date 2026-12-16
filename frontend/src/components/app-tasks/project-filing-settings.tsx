"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FolderCog } from "lucide-react";
import { toast } from "sonner";
import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  Input,
  Label,
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui";
import { useProjects } from "@/hooks/use-projects";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import type { ArtifactActionView, ProjectFiling } from "@/types/artifact";

type Workflow = ArtifactActionView & { workflow_id: string };

export function ProjectFilingSettings({
  artifactId,
  actions,
}: {
  artifactId: string;
  actions: ArtifactActionView[];
}) {
  const t = useTranslations("artifacts.tasks");
  const workflows = actions.filter(
    (action): action is Workflow =>
      !!action.workflow_id &&
      action.fields.some((field) => field.type === "file" || field.type === "files"),
  );
  const [editing, setEditing] = useState<string | null>(null);
  const chosen = workflows.find((action) => action.workflow_id === editing);
  if (!workflows.length) return null;
  return (
    <>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => setEditing(workflows[0]?.workflow_id ?? null)}
      >
        <FolderCog className="size-4" aria-hidden />
        {t("filing")}
      </Button>
      <Dialog
        open={!!chosen}
        onOpenChange={(open) => {
          if (!open) setEditing(null);
        }}
      >
        {chosen && (
          <FilingForm
            key={chosen.workflow_id}
            artifactId={artifactId}
            workflow={chosen}
            actions={workflows}
            select={setEditing}
            close={() => setEditing(null)}
          />
        )}
      </Dialog>
    </>
  );
}

function FilingForm({
  artifactId,
  workflow,
  actions,
  select,
  close,
}: {
  artifactId: string;
  workflow: Workflow;
  actions: Workflow[];
  select: (id: string) => void;
  close: () => void;
}) {
  const t = useTranslations("artifacts.tasks");
  const tui = useTranslations("ui");
  const errors = useTranslations("errors");
  const query = useQueryClient();
  const { projects } = useProjects({ limit: 100 });
  const [rule, setRule] = useState<ProjectFiling>(
    workflow.destination ?? {
      project_id: "",
      root: "",
      group_by: null,
      layout: "flat",
      collision: "timestamp",
    },
  );
  const save = useMutation({
    mutationFn: () =>
      apiClient.patch(`/apps/${artifactId}`, {
        filing: { workflow_id: workflow.workflow_id, destination: rule.project_id ? rule : null },
      }),
    onSuccess: async () => {
      await query.invalidateQueries({ queryKey: qk.artifacts.view(artifactId, null, true) });
      close();
    },
    onError: (error) => toast.error(getErrorMessage(error, errors)),
  });
  return (
    <DialogContent className={DIALOG_FORM}>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate();
        }}
      >
        <DialogHeader>
          <DialogTitle>{t("filing")}</DialogTitle>
          <DialogDescription>{t("filingWhy")}</DialogDescription>
        </DialogHeader>
        <Select value={workflow.workflow_id} onValueChange={select}>
          <SelectTrigger aria-label={t("aWorkflow")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {actions.map((action) => (
              <SelectItem key={action.workflow_id} value={action.workflow_id}>
                {action.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="space-y-1.5">
          <Label htmlFor="filing-project">{t("project")}</Label>
          <Select
            value={rule.project_id || "manual"}
            onValueChange={(id) => setRule({ ...rule, project_id: id === "manual" ? "" : id })}
          >
            <SelectTrigger id="filing-project">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="manual">{t("manual")}</SelectItem>
              {projects
                .filter((project) => project.can_use)
                .map((project) => (
                  <SelectItem key={project.id} value={project.id}>
                    {project.name}
                  </SelectItem>
                ))}
            </SelectContent>
          </Select>
        </div>
        {rule.project_id && (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="filing-root">{t("folder")}</Label>
                <Input
                  id="filing-root"
                  value={rule.root}
                  maxLength={280}
                  required
                  onChange={(event) => setRule({ ...rule, root: event.target.value })}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="filing-group">{t("groupBy")}</Label>
                <Input
                  id="filing-group"
                  value={rule.group_by ?? ""}
                  maxLength={64}
                  pattern="[a-zA-Z_][a-zA-Z0-9_]*"
                  onChange={(event) => setRule({ ...rule, group_by: event.target.value || null })}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="filing-layout">{t("layout")}</Label>
              <Select
                value={rule.layout}
                onValueChange={(value) =>
                  setRule({ ...rule, layout: value === "flat" ? "flat" : "separate" })
                }
              >
                <SelectTrigger id="filing-layout">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="flat">{t("flatFiles")}</SelectItem>
                  <SelectItem value="separate">{t("separateFiles")}</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="filing-collision">{t("collision")}</Label>
              <Select
                value={rule.collision}
                onValueChange={(value) =>
                  setRule({ ...rule, collision: value === "timestamp" ? "timestamp" : "fail" })
                }
              >
                <SelectTrigger id="filing-collision">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="timestamp">{t("timestamp")}</SelectItem>
                  <SelectItem value="fail">{t("stopCollision")}</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={close}>
            {tui("cancel")}
          </Button>
          <Button disabled={save.isPending} type="submit">
            {t("saveFiling")}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
