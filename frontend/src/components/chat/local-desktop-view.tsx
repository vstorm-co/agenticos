"use client";

import { Monitor } from "lucide-react";
import { useTranslations } from "next-intl";

import { useLiveBrowse, type LiveBrowseStatus } from "@/hooks/use-live-browse";
import { isRunning, withLivePreview, type Browse } from "@/lib/browse";
import { BrowserWindow } from "./browser-window";

interface Props {
  browse: Browse | null;
  visible: boolean;
}

type Phase = "notStarted" | "forbidden" | "failed" | "disconnected" | "starting";

function phaseOf(
  browse: Browse,
  status: LiveBrowseStatus,
  image: string | null | undefined,
): Phase | null {
  if (status === "forbidden") return "forbidden";
  if (status === "gone") return "failed";
  if (status === "unavailable") return "disconnected";
  if (isRunning(browse) && image == null) return "starting";
  return null;
}

function DesktopState({ state, detail }: { state: Phase; detail?: string }) {
  const t = useTranslations("chat.environmentView");
  return (
    <div
      role="status"
      className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 p-5 text-center"
      aria-busy={state === "starting"}
    >
      <Monitor className="text-muted-foreground size-8 shrink-0" aria-hidden />
      <div className="max-w-sm space-y-2">
        <h2 className="text-base font-medium">{t(`phase.${state}.title`)}</h2>
        <p className="text-muted-foreground text-sm leading-relaxed">
          {detail ?? t(`phase.${state}.description`)}
        </p>
      </div>
    </div>
  );
}

/** Live view of the person's own screen, kept beside the chat while it is available. */
export function LocalDesktopView({ browse, visible }: Props) {
  const running = browse !== null && isRunning(browse);
  const live = useLiveBrowse(
    browse?.runId ?? "",
    browse?.callId ?? "",
    Boolean(visible && browse?.runId && browse.callId && running),
  );
  // Use the chat's capture state while the preview socket catches up. An empty
  // snapshot can miss a picture published before the socket subscribed.
  const liveBrowse = live.browse;
  const shown = browse
    ? withLivePreview(
        browse,
        liveBrowse?.captureError || (browse.image != null && liveBrowse?.image == null)
          ? null
          : liveBrowse,
      )
    : null;
  const phase = browse === null ? null : phaseOf(browse, live.status, shown?.image);

  if (!visible) return null;

  if (shown === null) {
    return <DesktopState state="notStarted" />;
  }

  if (browse?.captureError) return <DesktopState state="failed" detail={browse.captureError} />;
  if (phase !== null) return <DesktopState state={phase} />;

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      <BrowserWindow
        surface="desktop"
        browse={shown}
        active={visible}
        control={
          running && live.status === "live"
            ? { canControl: live.canControl, canRemember: false, send: live.send }
            : null
        }
      />
    </div>
  );
}
