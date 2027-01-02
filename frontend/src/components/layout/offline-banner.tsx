"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";

import { AvatarFace } from "@/components/ui/avatar-face";
import { useMounted } from "@/hooks/use-mounted";
import { useOnline } from "@/hooks/use-online";
import { keepConsoleCode, offlineAvailable, refreshOutboxCounts } from "@/lib/offline/device-cache";
import { useAuthStore, useOfflineStore } from "@/stores";

/** How long the strip stays to say the network is back. */
export const BACK_MS = 2400;

/**
 * The strip that says the console is working from its copy on the device (#2097).
 *
 * Offline it says so, and since when the screen is a copy - and the same when
 * the device has a network and the server does not answer. What waits to be sent
 * is not its business: the chat's own row in the list carries that mark.
 *
 * The copy exists only in the apps. A browser tab says that the network is gone
 * and, for a moment, that it is back: until then a chat that stopped answering
 * looked like any other.
 */
export function OfflineBanner() {
  const t = useTranslations("layout.offline");
  const locale = useLocale();
  const mounted = useMounted();
  const online = useOnline();
  const savedAt = useOfflineStore((state) => state.savedAt);
  const userId = useAuthStore((state) => state.user?.id);
  const available = mounted && offlineAvailable();

  useEffect(() => {
    if (available) void keepConsoleCode();
  }, [available]);

  useEffect(() => {
    if (available && userId) void refreshOutboxCounts();
  }, [available, userId]);

  // The network coming back, not the banner mounting online: a copy served
  // because the server could not be reached says so until the server answers.
  const wasOnline = useRef(online);
  const [back, setBack] = useState(false);
  useEffect(() => {
    const returned = online && !wasOnline.current;
    wasOnline.current = online;
    if (!returned) return;
    useOfflineStore.getState().backOnline();
    setBack(true);
    const timer = setTimeout(() => setBack(false), BACK_MS);
    return () => {
      clearTimeout(timer);
      setBack(false);
    };
  }, [online]);

  if (!available) {
    if (!mounted || (online && !back)) return null;
    return (
      <Strip>
        <Signal back={online} />
        <p className="min-w-0 flex-1">{t(online ? "back" : "reconnecting")}</p>
      </Strip>
    );
  }
  const savedTime =
    savedAt &&
    new Intl.DateTimeFormat(locale, { dateStyle: "short", timeStyle: "short" }).format(savedAt);
  const notice = !online
    ? savedTime
      ? t("savedCopy", { time: savedTime })
      : t("noNetwork")
    : savedTime
      ? t("unreachable", { time: savedTime })
      : back
        ? t("back")
        : null;
  if (notice === null) return null;

  return (
    <Strip>
      <Signal back={back && savedTime === null} />
      <p className="min-w-0 flex-1">{notice}</p>
    </Strip>
  );
}

function Strip({ children }: { children: ReactNode }) {
  return (
    <div
      role="status"
      data-shell-strip
      data-tauri-drag-region="deep"
      className="bg-muted text-foreground flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2 text-sm"
    >
      {children}
    </div>
  );
}

/** The platform's blob looking round for a signal, and pleased once it has one. */
function Signal({ back }: { back: boolean }) {
  return (
    <span className="size-7 shrink-0">
      <AvatarFace seed="agenticos" mood={back ? "done" : "offline"} background={false} />
    </span>
  );
}
