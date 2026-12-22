"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, ConfirmDialog, Input, Label, NativeSelect, Switch } from "@/components/ui";
import {
  GroupingActions,
  GroupingDialogFrame,
  GroupingProblem,
} from "@/components/rag/grouping-dialog-parts";
import { GroupingEditor } from "@/components/rag/grouping-editor";
import { useGroupingDraft, useSaveChange } from "@/hooks/use-editions";
import { getErrorMessage } from "@/lib/api-error";
import type { GroupingDraft } from "@/lib/editions";
import type { EditionOrder, EditionPattern } from "@/types/editions";

const ORDERS: Record<EditionOrder, string> = {
  letters: "orderLetters",
  numbers: "orderNumbers",
  dates: "orderDates",
};
const EMPTY: GroupingDraft = { groups: [], takenOut: [] };
const NEW: EditionPattern = { template: "", order: "letters", automatic: false };

/**
 * Group files by how they are named, and let new ones follow.
 *
 * The groups in the preview are saved whether or not new files are grouped
 * automatically: that switch is about what arrives later.
 */
export function GroupByNameDialog({
  kbId,
  pattern: stored,
  onClose,
  onOpenFile,
}: {
  kbId: string;
  /** The knowledge base's pattern, when it has one. */
  pattern: EditionPattern | null;
  onClose: () => void;
  onOpenFile: (documentId: string) => void;
}) {
  const t = useTranslations("editions");
  const tErrors = useTranslations("errors");
  const id = useId();
  const [pattern, setPattern] = useState(stored ?? NEW);
  const [removing, setRemoving] = useState(false);
  const [removeBusy, setRemoveBusy] = useState(false);
  const saveChange = useSaveChange(kbId);
  const { draft, preview, current, busy, error, fields, outdated, edit, show, save } =
    useGroupingDraft(kbId, EMPTY);
  /** Another pattern groups other files: what was edited under the last one is not kept. */
  const change = (next: Partial<EditionPattern>) => {
    setPattern((from) => ({ ...from, ...next }));
    edit(() => EMPTY);
  };
  const nameless = draft.groups.some((each) => each.files.length > 0 && !each.name.trim());
  const templateProblem = fields["pattern.template"] ?? fields.pattern ?? null;

  if (removing) {
    return (
      <ConfirmDialog
        open
        onOpenChange={() => setRemoving(false)}
        title={t("removePattern")}
        description={t("removePatternBody")}
        confirmLabel={t("removePattern")}
        loading={removeBusy}
        onConfirm={async () => {
          setRemoveBusy(true);
          try {
            await saveChange({ groups: [], not_editions: [], pattern: null });
            onClose();
          } catch (reason) {
            toast.error(getErrorMessage(reason, tErrors));
          } finally {
            setRemoveBusy(false);
          }
        }}
      />
    );
  }

  return (
    <GroupingDialogFrame
      title={t("patternTitle")}
      description={t("patternDescription")}
      busy={busy === "save"}
      onClose={onClose}
      footer={
        <GroupingActions
          current={current}
          hasPreview={preview !== null}
          busy={busy}
          disabled={pattern.template.trim() === "" || nameless}
          onClose={onClose}
          onPreview={() => void show(pattern)}
          onSave={() =>
            void save(pattern).then((saved) => {
              if (!saved) return;
              toast.success(t("saved"));
              onClose();
            })
          }
        >
          {preview !== null && (
            <div className="flex items-start gap-3 border-t pt-3">
              <Switch
                id={`${id}-automatic`}
                checked={pattern.automatic}
                disabled={busy !== null}
                aria-describedby={`${id}-automatic-hint`}
                onCheckedChange={(automatic) => {
                  const next = { ...pattern, automatic };
                  setPattern(next);
                  // Part of what is saved, so of what is previewed too.
                  if (current) void show(next);
                }}
              />
              <div className="min-w-0 space-y-0.5">
                <Label htmlFor={`${id}-automatic`}>{t("automatic")}</Label>
                <p id={`${id}-automatic-hint`} className="text-muted-foreground text-xs">
                  {t("automaticHint")}
                </p>
              </div>
            </div>
          )}
        </GroupingActions>
      }
    >
      <form
        className="grid gap-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]"
        onSubmit={(event) => {
          event.preventDefault();
          if (pattern.template.trim() !== "" && busy === null) void show(pattern);
        }}
      >
        <div className="space-y-1.5">
          <Label htmlFor={`${id}-template`}>{t("template")}</Label>
          <Input
            id={`${id}-template`}
            className="font-mono"
            maxLength={200}
            placeholder={t("templatePlaceholder")}
            value={pattern.template}
            disabled={busy !== null}
            aria-invalid={templateProblem !== null}
            aria-describedby={`${id}-template-hint`}
            onChange={(event) => change({ template: event.target.value })}
          />
          <p
            id={`${id}-template-hint`}
            className={
              templateProblem ? "text-destructive text-xs" : "text-muted-foreground text-xs"
            }
          >
            {templateProblem ?? t("templateHint")}
          </p>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={`${id}-order`}>{t("order")}</Label>
          <NativeSelect
            id={`${id}-order`}
            value={pattern.order}
            disabled={busy !== null}
            onChange={(event) => {
              const order = Object.keys(ORDERS).find((key) => key === event.target.value);
              if (order) change({ order: order as EditionOrder });
            }}
          >
            {Object.entries(ORDERS).map(([order, label]) => (
              <option key={order} value={order}>
                {t(label)}
              </option>
            ))}
          </NativeSelect>
        </div>
      </form>
      {stored && !preview && (
        <Button type="button" variant="outline" size="sm" onClick={() => setRemoving(true)}>
          {t("removePattern")}
        </Button>
      )}
      <GroupingProblem error={templateProblem ? null : error} outdated={outdated} />
      {current && !draft.groups.some((group) => group.files.length > 0) && (
        <p className="text-muted-foreground py-6 text-center text-sm">{t("nothingGrouped")}</p>
      )}
      <GroupingEditor
        draft={draft}
        preview={preview}
        previewed={current}
        disabled={busy !== null}
        edit={edit}
        onOpen={onOpenFile}
      />
    </GroupingDialogFrame>
  );
}
