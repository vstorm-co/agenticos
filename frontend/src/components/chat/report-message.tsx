"use client";

import { useId, useState } from "react";
import { Flag, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ChoiceGroup } from "@/components/ui/choice-group";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useReportMessage } from "@/hooks/use-moderation";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { REPORT_REASONS, type ReportReason } from "@/types/moderation";

import { TURN_ACTION } from "./turn-action";

const NOTE_LIMIT = 1000;

interface ReportMessageProps {
  conversationId: string;
  messageId: string;
  /** The teammate who wrote it, who can be blocked too; null for an agent's answer. */
  author: { id: string; name: string } | null;
}

/** Report a message to the people who manage members, and block its author if wanted. */
export function ReportMessage({ conversationId, messageId, author }: ReportMessageProps) {
  const t = useTranslations("chat.moderation");
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title={t("report")}
        aria-label={t("report")}
        className={cn(TURN_ACTION, "sm:opacity-0 sm:group-hover:opacity-100")}
      >
        <Flag />
      </button>
      {open && (
        <ReportDialog
          conversationId={conversationId}
          messageId={messageId}
          author={author}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

function ReportDialog({
  conversationId,
  messageId,
  author,
  onClose,
}: ReportMessageProps & { onClose: () => void }) {
  const t = useTranslations("chat.moderation");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const reasonsId = useId();
  const blockId = useId();
  const [reason, setReason] = useState<ReportReason | undefined>(undefined);
  const [note, setNote] = useState("");
  const [block, setBlock] = useState(false);
  const report = useReportMessage(conversationId, messageId);

  const submit = async () => {
    if (reason === undefined) return;
    try {
      const filed = await report.mutateAsync({
        reason,
        note: note.trim() || null,
        block_author: block,
      });
      toast.success(
        filed.blocked_author && author
          ? t("reportedAndBlocked", { name: author.name })
          : t("reported"),
      );
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors, t("reportFailed")));
    }
  };

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className={DIALOG_CONFIRM}>
        <DialogHeader>
          <DialogTitle>{author ? t("titleMember") : t("titleAgent")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <p id={reasonsId} className="text-sm font-medium">
            {t("reasonLabel")}
          </p>
          <ChoiceGroup
            labelledBy={reasonsId}
            value={reason}
            options={REPORT_REASONS.map((value) => ({ value, label: t(`reasons.${value}`) }))}
            onChange={setReason}
          />
        </div>
        <Textarea
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder={t("notePlaceholder")}
          aria-label={t("noteLabel")}
          maxLength={NOTE_LIMIT}
          className="min-h-[88px]"
        />
        {author && (
          <div className="flex items-start gap-2">
            <Checkbox
              id={blockId}
              checked={block}
              onCheckedChange={(checked) => setBlock(checked === true)}
              className="mt-0.5"
            />
            <Label htmlFor={blockId} className="leading-snug font-normal">
              {t("blockAuthor", { name: author.name })}
            </Label>
          </div>
        )}
        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={report.isPending}>
            {tc("cancel")}
          </Button>
          <Button onClick={() => void submit()} disabled={reason === undefined || report.isPending}>
            {report.isPending && <Loader2 className="animate-spin" aria-hidden />}
            {t("submit")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
