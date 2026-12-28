"use client";

import { useState, type FormEvent } from "react";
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
} from "@/components/ui";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import type { Mentionable } from "@/types/mention";

/** A local time as `datetime-local` takes it. */
function local(at: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}T${two(at.getHours())}:${two(at.getMinutes())}`;
}

function tomorrowMorning(): Date {
  const at = new Date();
  at.setDate(at.getDate() + 1);
  at.setHours(9, 0, 0, 0);
  return at;
}

/** The draft, sent in the reader's name at the hour they choose. */
export function SendLaterDialog({
  roomId,
  draft,
  mentions,
  onScheduled,
  onClose,
}: {
  roomId: string;
  draft: string;
  mentions: Mentionable[];
  onScheduled: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("rooms.later");
  const common = useTranslations("common");
  const { schedule } = useRoomActivityActions(roomId);
  const [at, setAt] = useState(() => local(tomorrowMorning()));
  const instant = new Date(at);
  const valid = !Number.isNaN(instant.getTime());

  function submit(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation();
    schedule.mutate(
      {
        content: draft.trim(),
        mentioned_ids: mentions.filter((one) => one.kind === "member").map((one) => one.id),
        send_at: instant.toISOString(),
      },
      {
        onSuccess: () => {
          toast.success(t("scheduled"));
          onScheduled();
          onClose();
        },
      },
    );
  }

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={DIALOG_CONFIRM}>
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>{t("title")}</DialogTitle>
            <DialogDescription className="line-clamp-3 wrap-anywhere">{draft}</DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="room-send-at">{t("when")}</Label>
            <Input
              id="room-send-at"
              type="datetime-local"
              value={at}
              min={local(new Date())}
              required
              onChange={(event) => setAt(event.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {common("cancel")}
            </Button>
            <Button type="submit" disabled={!valid || schedule.isPending}>
              {t("send")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
