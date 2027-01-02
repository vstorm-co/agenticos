"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { Send } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui";
import { AvatarFace } from "@/components/ui/avatar-face";
import { usePathname } from "@/lib/locale-navigation";
import { qk } from "@/lib/query-keys";
import type { OutboxCount } from "@/stores/offline-store";
import type { ConversationListResponse } from "@/types";
import { useMounted } from "@/hooks/use-mounted";
import { useOnline } from "@/hooks/use-online";
import { ROUTES } from "@/lib/constants";
import { keepConsoleCode, offlineAvailable, refreshOutboxCounts } from "@/lib/offline/device-cache";
import { useAuthStore, useConversationStore, useOfflineStore } from "@/stores";

/** How long the strip stays to say the network is back. */
export const BACK_MS = 2400;

/**
 * The strip that says the console is working from its copy on the device, and
 * what waits to be sent (#2097).
 *
 * Offline it says so, and since when the screen is a copy - and the same when
 * the device has a network and the server does not answer. The outbox is
 * named whether or not there is a network: a message sends from its own
 * conversation, so one written in another thread - or before the app was
 * closed - waits for that conversation to be opened, and this is where the
 * person learns it is waiting and goes there.
 *
 * The copy and the outbox exist only in the apps. A browser tab says that the
 * network is gone and, for a moment, that it is back: until then a chat that
 * stopped answering looked like any other.
 */
export function OfflineBanner() {
  const t = useTranslations("layout.offline");
  const locale = useLocale();
  const mounted = useMounted();
  const online = useOnline();
  const savedAt = useOfflineStore((state) => state.savedAt);
  const outbox = useOfflineStore((state) => state.outbox);
  const userId = useAuthStore((state) => state.user?.id);
  const inChat = usePathname() === ROUTES.CHAT;
  const openId = useConversationStore((state) => state.currentConversationId);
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
  const elsewhere = outbox.filter((entry) => !inChat || entry.conversationId !== openId);
  const waiting = elsewhere.reduce((sum, entry) => sum + entry.count, 0);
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
  if (notice === null && waiting === 0) return null;

  return (
    <Strip>
      {notice !== null && (
        <>
          <Signal back={back && savedTime === null} />
          <p className="min-w-0 flex-1">{notice}</p>
        </>
      )}
      {waiting > 0 && (
        <Dialog>
          <DialogTrigger className="text-foreground flex min-h-12 items-center gap-2 text-left text-sm font-medium hover:underline max-sm:basis-full">
            <Send className="size-4 shrink-0" aria-hidden />
            <span>
              {t("outboxWaiting", { count: waiting, chats: elsewhere.length })} ·{" "}
              <span className="underline">{t("viewOutbox")}</span>
            </span>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("viewOutbox")}</DialogTitle>
              <DialogDescription>{t("outboxHint")}</DialogDescription>
            </DialogHeader>
            <OutboxList entries={elsewhere} />
          </DialogContent>
        </Dialog>
      )}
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

function OutboxList({ entries }: { entries: readonly OutboxCount[] }) {
  const t = useTranslations("layout.offline");
  const chat = useTranslations("chat");
  // Use only titles already available to this viewer. Opening the queue must work offline.
  const lists = useQueryClient().getQueriesData<ConversationListResponse>({
    queryKey: qk.conversations.list(),
  });
  const titles = new Map(
    lists.flatMap(([, list]) => list?.items.map((item) => [item.id, item.title] as const) ?? []),
  );
  return (
    <ul className="max-h-[55dvh] divide-y overflow-y-auto">
      {entries.map(({ conversationId: id, count, paused, refused }) => {
        const waiting = count - paused - refused;
        const states = [
          waiting > 0 && t("queuedCount", { count: waiting }),
          paused > 0 && t("pausedCount", { count: paused }),
          refused > 0 && t("refusedCount", { count: refused }),
        ].filter(Boolean);
        return (
          <li key={id ?? "new"}>
            <DialogClose asChild>
              <Link
                className="hover:bg-muted flex min-h-12 flex-col justify-center gap-1 rounded-lg px-2 py-3"
                href={
                  id ? `${ROUTES.CHAT}?id=${encodeURIComponent(id)}` : `${ROUTES.CHAT}?new=outbox`
                }
              >
                <span className="flex items-center justify-between gap-2 font-medium">
                  <span className="truncate">
                    {id ? titles.get(id) || t("untitled", { id: id.slice(0, 8) }) : chat("newChat")}
                  </span>{" "}
                  <span className="tabular-nums">{count}</span>
                </span>{" "}
                <span className="text-muted-foreground text-sm">{states.join(" · ")}</span>
              </Link>
            </DialogClose>
          </li>
        );
      })}
    </ul>
  );
}
