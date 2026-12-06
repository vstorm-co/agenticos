"use client";

import { useId, useState } from "react";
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
  FormField,
  Input,
  Textarea,
} from "@/components/ui";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { submitFailure } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { KnowledgeBase } from "@/types";

type Details = Partial<Pick<KnowledgeBase, "name" | "description">>;

/**
 * Rename or redescribe a knowledge base. Nothing indexed changes: the
 * collection's table keeps its own name, so a rename is a label.
 *
 * Mounted only while open, so it always starts from the row the page holds.
 */
export function EditKBDetailsDialog({
  kb,
  onOpenChange,
  onSave,
}: {
  kb: KnowledgeBase;
  onOpenChange: (open: boolean) => void;
  /** `useKBDetail`'s `updateDetails`, which refreshes the page and the list. */
  onSave: (details: Details) => Promise<unknown>;
}) {
  const t = useTranslations("kb");
  const tErrors = useTranslations("errors");
  const [original] = useState(() => ({
    name: kb.name.trim(),
    description: (kb.description ?? "").trim(),
  }));
  const [name, setName] = useState(kb.name);
  const [description, setDescription] = useState(kb.description ?? "");
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});

  // The dialog edits the values it opened with. A refreshed query can include
  // someone else's edit, which must stay out of this dialog's patch.
  const changes: Details = {
    ...(name.trim() !== original.name ? { name: name.trim() } : {}),
    ...(description.trim() !== original.description ? { description: description.trim() } : {}),
  };
  const dirty = Object.keys(changes).length > 0;
  const savable = dirty && name.trim() !== "";
  const source = useId();
  useUnsavedChanges(source, {
    dirty,
    save: savable ? handleSave : undefined,
    discard: () => onOpenChange(false),
  });
  const close = () => {
    if (!saving) useUnsavedChangesStore.getState().leave(() => onOpenChange(false), [source]);
  };

  /** Saves the details; true once saved. */
  async function handleSave(): Promise<boolean> {
    if (saving || !savable) return false;
    setSaving(true);
    try {
      await onSave(changes);
      onOpenChange(false);
      return true;
    } catch (error) {
      const failure = submitFailure(error, { fields: ["name", "description"] }, tErrors);
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast);
      return false;
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={close}>
      <DialogContent dismissible={!saving} className={cn(DIALOG_FORM, DIALOG_COLUMN)}>
        <DialogHeader>
          <DialogTitle>{t("editDetails")}</DialogTitle>
          <DialogDescription>{t("editDetailsBody")}</DialogDescription>
        </DialogHeader>
        <div className={DIALOG_BODY}>
          <fieldset disabled={saving} className="min-w-0 space-y-4">
            <legend className="sr-only">{t("editDetails")}</legend>
            <FormField htmlFor="kb-details-name" label={t("name")} error={errors.name} required>
              <Input
                maxLength={128}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </FormField>
            <FormField
              htmlFor="kb-details-description"
              label={t("descriptionOptional")}
              error={errors.description}
            >
              <Textarea
                rows={3}
                maxLength={500}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            </FormField>
          </fieldset>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={close} disabled={saving}>
            {t("cancel")}
          </Button>
          <Button disabled={saving || !savable} onClick={() => void handleSave()}>
            {saving ? t("saving") : t("save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
