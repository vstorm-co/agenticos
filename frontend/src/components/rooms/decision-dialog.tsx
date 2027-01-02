"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Textarea,
} from "@/components/ui";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";

const DECISION_MAX = 500;

/** What was agreed, in a sentence: the message is rarely that sentence itself. */
export function DecisionDialog({
  roomId,
  messageId,
  said = "",
  onClose,
}: {
  roomId: string;
  /** The message it was agreed in; without one it is posted as a message. */
  messageId?: string;
  said?: string;
  onClose: () => void;
}) {
  const t = useTranslations("rooms.decision");
  const common = useTranslations("common");
  const { decide } = useRoomActivityActions(roomId);
  const [text, setText] = useState(said.replace(/\s+/g, " ").trim().slice(0, DECISION_MAX));
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={DIALOG_CONFIRM}>
        <DialogHeader>
          <DialogTitle>{t(messageId === undefined ? "new" : "title")}</DialogTitle>
          <DialogDescription>{t("hint")}</DialogDescription>
        </DialogHeader>
        <Textarea
          aria-label={t("label")}
          value={text}
          maxLength={DECISION_MAX}
          rows={3}
          onChange={(event) => setText(event.target.value)}
        />
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {common("cancel")}
          </Button>
          <Button
            disabled={!text.trim() || decide.isPending}
            onClick={() => decide.mutate({ id: messageId, text }, { onSuccess: onClose })}
          >
            {t("save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
