"use client";

import { useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { FilePickArea } from "@/components/ui/file-pick-area";
import { useWorkflows } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import type { WorkflowImported } from "@/lib/workflows/types";

/**
 * **Import** on the workflows list: a `.workflow.json` file
 * made into a new draft. The server takes every id out of it, so the answer is
 * the draft and the pins its builder has to choose again, listed here before
 * the editor opens.
 */
export function ImportWorkflowDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("pages.workflows");
  const router = useRouter();
  const { importFile } = useWorkflows({ enabled: false });
  const [fileName, setFileName] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [imported, setImported] = useState<WorkflowImported | null>(null);

  const close = (next: boolean) => {
    if (!next) {
      setFileName(null);
      setText("");
      setProblem(null);
      setImported(null);
    }
    onOpenChange(next);
  };

  const readFile = async (chosen: File) => {
    try {
      setText(await chosen.text());
      setFileName(chosen.name);
      setProblem(null);
    } catch {
      setText("");
      setFileName(null);
      setProblem(t("importReadError"));
    }
  };

  const submit = () => {
    let file: unknown;
    try {
      file = JSON.parse(text);
    } catch {
      setProblem(t("importNotJson"));
      return;
    }
    importFile.mutate(file, { onSuccess: setImported });
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent data-workflow-fields className={`${DIALOG_FORM} ${DIALOG_COLUMN}`}>
        <DialogHeader>
          <DialogTitle>{t("importTitle")}</DialogTitle>
          <DialogDescription>
            {imported === null ? t("importDescription") : t("importDone")}
          </DialogDescription>
        </DialogHeader>
        <div className={DIALOG_BODY}>
          {imported === null ? (
            <div className="space-y-3">
              <FilePickArea
                label={t("importChooseFile")}
                accept="application/json,.json"
                fileName={fileName}
                onFile={(file) => void readFile(file)}
              />
              {problem !== null && (
                <p role="alert" className="text-destructive-ink text-xs">
                  {problem}
                </p>
              )}
            </div>
          ) : imported.unresolved.length > 0 ? (
            <div className="space-y-2">
              <p className="text-sm">{t("importUnresolved")}</p>
              <ul className="border-border divide-border divide-y rounded-lg border text-sm">
                {imported.unresolved.map((item) => (
                  <li
                    key={`${item.node_id}-${item.field}`}
                    className="flex justify-between gap-3 px-3 py-2"
                  >
                    <span className="font-medium">{item.step}</span>
                    <span className="text-muted-foreground font-mono text-xs">
                      {item.field} · {item.kind}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="text-muted-foreground text-sm">{t("importNothingToChoose")}</p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => close(false)}>
            {t("importClose")}
          </Button>
          {imported === null ? (
            <Button onClick={submit} disabled={text.trim() === "" || importFile.isPending}>
              {t("importAction")}
            </Button>
          ) : (
            <Button onClick={() => router.push(ROUTES.WORKFLOW_DETAIL(imported.workflow.id))}>
              {t("importOpen")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
