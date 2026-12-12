"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
} from "@/components/ui";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useMeetingActions } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import type { MeetingDetail, MeetingErase } from "@/lib/meetings-api";

type Part = keyof MeetingErase;

const PARTS: Part[] = ["audio", "transcript", "summary", "records"];

/** When each part was last deleted, if it was. */
function deletedAt(meeting: MeetingDetail, part: Part): string | null {
  if (part === "audio") return meeting.audio_deleted_at;
  if (part === "transcript") return meeting.transcript_erased_at;
  if (part === "summary") return meeting.summary_erased_at;
  return meeting.records_erased_at;
}

/**
 * Delete some of a meeting, or all of it (#2093): the recording, the transcript,
 * the summaries and the derived records go separately, and "Everything" deletes the
 * meeting itself.
 */
export function DeleteMeetingDialog({
  meeting,
  onClose,
}: {
  meeting: MeetingDetail;
  onClose: () => void;
}) {
  const t = useTranslations("meetings.erase");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const { erase, remove } = useMeetingActions(meeting);
  const [chosen, setChosen] = useState<Set<Part>>(new Set());
  const [everything, setEverything] = useState(false);
  const pending = erase.isPending || remove.isPending;

  const toggle = (part: Part, on: boolean) =>
    setChosen((current) => {
      const next = new Set(current);
      if (on) next.add(part);
      else next.delete(part);
      return next;
    });

  const submit = async () => {
    try {
      if (everything) {
        await remove.mutateAsync();
        toast.success(t("deletedAll"));
        onClose();
        router.push(ROUTES.MEETINGS);
        return;
      }
      await erase.mutateAsync({
        audio: chosen.has("audio"),
        transcript: chosen.has("transcript"),
        summary: chosen.has("summary"),
        records: chosen.has("records"),
      });
      toast.success(t("deleted"));
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    // While it deletes, the content is not dismissible: Escape and outside clicks never reach here.
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={DIALOG_CONFIRM} dismissible={!pending}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-1">
          {PARTS.map((part) => {
            // A part holding nothing cannot be chosen; one made again since it was deleted can.
            const gone = !meeting.kept[part];
            const hint = !gone
              ? t(`parts.${part}.hint`)
              : deletedAt(meeting, part)
                ? t("alreadyDeleted")
                : t("nothingKept");
            return (
              <div key={part} className="flex min-h-10 items-start gap-3 py-1">
                <Checkbox
                  id={`meeting-erase-${part}`}
                  className="mt-0.5"
                  checked={everything || gone || chosen.has(part)}
                  disabled={everything || gone || pending}
                  onCheckedChange={(on) => toggle(part, on === true)}
                />
                <Label htmlFor={`meeting-erase-${part}`} className="grid gap-0.5 font-normal">
                  <span className="font-medium">{t(`parts.${part}.label`)}</span>
                  <span className="text-muted-foreground text-xs">{hint}</span>
                </Label>
              </div>
            );
          })}
          <div className="flex min-h-10 items-start gap-3 border-t pt-3">
            <Checkbox
              id="meeting-erase-everything"
              className="mt-0.5"
              checked={everything}
              disabled={pending}
              onCheckedChange={(on) => setEverything(on === true)}
            />
            <Label htmlFor="meeting-erase-everything" className="grid gap-0.5 font-normal">
              <span className="font-medium">{t("everything.label")}</span>
              <span className="text-muted-foreground text-xs">{t("everything.hint")}</span>
            </Label>
          </div>
        </div>
        <p className="text-muted-foreground text-xs">{t("stays")}</p>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={pending} onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button
            type="button"
            variant="destructive"
            loading={pending}
            disabled={!everything && chosen.size === 0}
            onClick={() => void submit()}
          >
            {everything ? t("submitAll") : t("submit")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
