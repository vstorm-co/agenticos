"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ChartNoAxesColumn, Clock3 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui";
import type { Mentionable } from "@/types/mention";

import { CreatePollDialog } from "./create-poll-dialog";
import { SendLaterDialog } from "./send-later-dialog";

const TOOL = "text-muted-foreground size-9 shrink-0 rounded-full";

/** What a room's composer adds: a poll, and sending the draft later. */
export function ComposerTools({
  roomId,
  draft,
  mentions,
  hasFiles,
  onScheduled,
}: {
  roomId: string;
  draft: string;
  mentions: Mentionable[];
  hasFiles: boolean;
  onScheduled: () => void;
}) {
  const t = useTranslations("rooms");
  const [dialog, setDialog] = useState<"poll" | "later" | null>(null);
  const close = () => setDialog(null);
  function later() {
    // Neither can wait: a file staged now expires, and an agent is asked, not told later.
    if (hasFiles) toast.error(t("later.noFiles"));
    else if (mentions.some((one) => one.kind === "participant")) toast.error(t("later.noAgents"));
    else setDialog("later");
  }
  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={t("poll.title")}
        title={t("poll.title")}
        onClick={() => setDialog("poll")}
        className={TOOL}
      >
        <ChartNoAxesColumn className="size-4" aria-hidden />
      </Button>
      {draft.trim() && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("later.title")}
          title={t("later.title")}
          onClick={later}
          className={TOOL}
        >
          <Clock3 className="size-4" aria-hidden />
        </Button>
      )}
      {dialog === "poll" && <CreatePollDialog roomId={roomId} onClose={close} />}
      {dialog === "later" && (
        <SendLaterDialog
          roomId={roomId}
          draft={draft}
          mentions={mentions}
          onScheduled={onScheduled}
          onClose={close}
        />
      )}
    </>
  );
}
