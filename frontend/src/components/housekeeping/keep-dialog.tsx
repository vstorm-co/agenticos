"use client";

import { useState } from "react";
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
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@/components/ui";
import { useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingResourceType, KeepDuration, KeepReason } from "@/lib/housekeeping-api";

const REASONS: KeepReason[] = ["seasonal", "used_outside_platform", "other"];
const DURATIONS: KeepDuration[] = ["3m", "6m", "never"];

interface KeepDialogProps {
  resourceType: HousekeepingResourceType;
  resourceId: string;
  /** The resource is the reader's own, so the dialog speaks to them, not the organization. */
  personal?: boolean;
  onClose: () => void;
}

/** Keep a resource: its suggestions close for everyone who would see them until the keep ends. */
export function KeepDialog({
  resourceType,
  resourceId,
  personal = false,
  onClose,
}: KeepDialogProps) {
  const t = useTranslations("housekeeping.keep");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const tHousekeeping = useTranslations("housekeeping");
  const { keep, revoke } = useHousekeepingDecisions();
  const [reason, setReason] = useState<KeepReason | null>(null);
  const [duration, setDuration] = useState<KeepDuration>("3m");
  const [note, setNote] = useState("");

  async function unkeep(keepId: string) {
    try {
      await revoke.mutateAsync(keepId);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  async function save(chosen: KeepReason) {
    try {
      const kept = await keep.mutateAsync({
        resource_type: resourceType,
        resource_id: resourceId,
        reason: chosen,
        duration,
        note: note.trim() || null,
      });
      toast.success(t("saved"), {
        action: { label: tHousekeeping("undo"), onClick: () => void unkeep(kept.id) },
      });
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>
            {t(personal ? "descriptionPersonal" : "description")}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="keep-reason">{t("reason")}</Label>
            <Select
              value={reason ?? undefined}
              onValueChange={(value) => setReason(value as KeepReason)}
            >
              <SelectTrigger id="keep-reason">
                <SelectValue placeholder={t("reasonPlaceholder")} />
              </SelectTrigger>
              <SelectContent>
                {REASONS.map((value) => (
                  <SelectItem key={value} value={value}>
                    {t(`reasons.${value}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="keep-duration">{t("duration")}</Label>
            <Select value={duration} onValueChange={(value) => setDuration(value as KeepDuration)}>
              <SelectTrigger id="keep-duration">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {DURATIONS.map((value) => (
                  <SelectItem key={value} value={value}>
                    {personal && value === "never"
                      ? t("durationsPersonal.never")
                      : t(`durations.${value}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="keep-note">{t("note")}</Label>
            <Textarea
              id="keep-note"
              value={note}
              maxLength={500}
              placeholder={t(personal ? "notePlaceholderPersonal" : "notePlaceholder")}
              onChange={(event) => setNote(event.target.value)}
            />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {tc("cancel")}
          </Button>
          <Button
            onClick={reason === null ? undefined : () => void save(reason)}
            disabled={reason === null || keep.isPending}
          >
            {t("save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
