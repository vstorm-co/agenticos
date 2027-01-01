"use client";

import { Monitor } from "lucide-react";
import { useTranslations } from "next-intl";

import { useLiveBrowse, type LiveBrowseStatus } from "@/hooks/use-live-browse";
import { isRunning, liveDesktopPreview, withLivePreview, type Browse } from "@/lib/browse";
import { useAuthStore } from "@/stores";
import { BrowserWindow } from "./browser-window";

interface Props {
  browse: Browse | null;
  visible: boolean;
  unavailable?: string | null;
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
export function LocalDesktopView({ browse, visible, unavailable = null }: Props) {
  const userId = useAuthStore((state) => state.user?.id ?? null);
  const running = browse !== null && isRunning(browse);
  const live = useLiveBrowse(
    browse?.runId ?? "",
    browse?.callId ?? "",
    Boolean(visible && browse?.runId && browse.callId && running),
  );
  const liveBrowse = live.browse;
  const shown = browse ? withLivePreview(browse, liveDesktopPreview(browse, liveBrowse)) : null;
  const admission = unavailable && (browse === null || !isRunning(browse)) ? unavailable : null;
  const failure =
    shown?.captureError ?? browse?.captureError ?? liveBrowse?.captureError ?? admission;
  const holding = Boolean(shown?.heldById) && shown?.heldById === userId;
  const phase = browse === null ? null : phaseOf(browse, live.status, shown?.image);

  if (!visible) return null;

  if (shown === null) {
    return failure ? (
      <DesktopState state="failed" detail={failure} />
    ) : (
      <DesktopState state="notStarted" />
    );
  }

  // A hold keeps the control socket: Give back must stay reachable after a
  // capture fails, or the agent remains paused until the hold times out.
  if (failure && !holding) return <DesktopState state="failed" detail={failure} />;
  if (phase !== null && !(holding && failure)) return <DesktopState state={phase} />;

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      {failure ? (
        <p role="alert" className="text-destructive border-b px-3 py-2 text-sm">
          {failure}
        </p>
      ) : null}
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
