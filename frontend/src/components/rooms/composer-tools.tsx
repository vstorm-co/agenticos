"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { ChartNoAxesColumn, Clock3 } from "lucide-react";
import { toast } from "sonner";

import type { ComposerAction } from "@/components/chat/composer-sheet";
import type { Mentionable } from "@/types/mention";

import { CreatePollDialog } from "./create-poll-dialog";
import { SendLaterDialog } from "./send-later-dialog";

/** What a room adds behind the composer's `+`: a poll, and sending the draft later. */
export function useComposerTools({
  roomId,
  draft,
  mentions,
  hasFiles,
  onScheduled,
}: {
  /** Undefined where there is no room to ask, and nothing is offered. */
  roomId: string | undefined;
  draft: string;
  mentions: Mentionable[];
  hasFiles: boolean;
  onScheduled: () => void;
}): { actions: ComposerAction[]; dialogs: ReactNode } {
  const t = useTranslations("rooms");
  const [dialog, setDialog] = useState<"poll" | "later" | null>(null);
  if (roomId === undefined) return { actions: [], dialogs: null };
  const close = () => setDialog(null);
  function later() {
    // Neither can wait: a file staged now expires, and an agent is asked, not told later.
    if (hasFiles) toast.error(t("later.noFiles"));
    else if (mentions.some((one) => one.kind === "participant")) toast.error(t("later.noAgents"));
    else setDialog("later");
  }
  const actions: ComposerAction[] = [
    {
      key: "poll",
      icon: ChartNoAxesColumn,
      label: t("poll.title"),
      description: t("poll.hint"),
      run: () => setDialog("poll"),
    },
    // It sends what is written, so it is named only once something is.
    ...(draft.trim() ? [{ key: "later", icon: Clock3, label: t("later.title"), run: later }] : []),
  ];
  return {
    actions,
    dialogs: (
      <>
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
    ),
  };
}
