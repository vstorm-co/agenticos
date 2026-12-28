"use client";

import { RefreshCw, TriangleAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { useState } from "react";
import { Button, Input, Label } from "@/components/ui";
import { useAppTaskActions } from "@/hooks/use-app-tasks";
import { getErrorMessage } from "@/lib/api-error";
import type { AppTask } from "@/types/app-task";

/**
 * The runs whose results could not be saved, each with why (#3712). Whoever may
 * continue the task saves them again as themselves: the run does not run again, and
 * the person who started it may since have lost access or left.
 */
export function AppTaskUnsaved({ task }: { task: AppTask }) {
  const t = useTranslations("artifacts.tasks");
  const tErrors = useTranslations("errors");
  const { redeliver } = useAppTaskActions();
  const [group, setGroup] = useState("");
  const unsaved = task.runs.filter((run) => run.delivery === "failed");
  if (unsaved.length === 0) return null;

  return (
    <ul className="space-y-2">
      {unsaved.map((run) => {
        const saving = redeliver.isPending && redeliver.variables?.runId === run.id;
        return (
          <li
            key={run.id}
            className="border-destructive/30 bg-destructive/5 flex flex-wrap items-center gap-2 rounded-xl border p-2.5 text-sm"
          >
            <TriangleAlert className="text-destructive h-4 w-4 shrink-0" aria-hidden />
            <span className="min-w-0 flex-1">
              {t("notSaved", { workflow: run.workflow_name ?? t("aWorkflow") })}
              {run.delivery_error && (
                <span className="text-muted-foreground block text-xs break-words">
                  {run.delivery_error}
                </span>
              )}
            </span>
            {task.can_continue && task.pending_group && (
              <Label className="w-full">
                {task.pending_group}
                <Input
                  value={group}
                  maxLength={144}
                  onChange={(event) => setGroup(event.target.value)}
                  placeholder={t("folder")}
                />
              </Label>
            )}
            {task.can_continue && (
              <Button
                size="sm"
                variant="outline"
                disabled={redeliver.isPending}
                onClick={() =>
                  redeliver.mutate(
                    {
                      taskId: task.id,
                      runId: run.id,
                      ...(task.pending_group && group.trim() ? { groupName: group.trim() } : {}),
                    },
                    { onError: (failure) => toast.error(getErrorMessage(failure, tErrors)) },
                  )
                }
              >
                <RefreshCw className={saving ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} />
                {saving ? t("savingAgain") : t("saveAgain")}
              </Button>
            )}
          </li>
        );
      })}
    </ul>
  );
}
