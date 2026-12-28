"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { pathInCurrentLocale } from "@/lib/locale-routing";
import { ArrowLeft, Inbox, Menu, SquarePen } from "lucide-react";
import { useTranslations } from "next-intl";

import { InboxCount } from "@/components/inbox/inbox-count";
import { ActionSheetHeader } from "@/components/ui/action-sheet";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { LoadingState } from "@/components/states";
import { useUnreadNotificationCount } from "@/hooks/use-notifications";
import { cn } from "@/lib/utils";
import { ROUTES } from "@/lib/constants";
import { useConversationStore, useSidebarStore } from "@/stores";

const InboxPage = dynamic(
  () => import("@/components/inbox/inbox-page").then((module) => module.InboxPage),
  { loading: () => <LoadingState variant="skeleton-list" rows={3} className="p-6" /> },
);

interface Slot {
  element: HTMLElement | null;
  set: (element: HTMLElement | null) => void;
}

const PhoneChatBarSlot = createContext<Slot | null>(null);

/** The conversation owns the title button and the actions behind it. */
export function PhoneChatBarProvider({ children }: { children: ReactNode }) {
  const [element, set] = useState<HTMLElement | null>(null);
  return <PhoneChatBarSlot.Provider value={{ element, set }}>{children}</PhoneChatBarSlot.Provider>;
}

export function usePhoneChatBarSlot(): HTMLElement | null {
  return useContext(PhoneChatBarSlot)?.element ?? null;
}

const control =
  "pressable-icon pointer-events-auto relative inline-flex size-11 shrink-0 items-center justify-center rounded-full transition-colors active:bg-accent focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-5";

/** Keep the conversation and its unsent attachments mounted under Inbox. */
export function PhoneChatBar({
  openingThread = false,
  room = false,
}: {
  openingThread?: boolean;
  room?: boolean;
}) {
  const pathname = usePathname();
  const t = useTranslations("nav");
  const chat = useTranslations("chat");
  const common = useTranslations("common");
  const toggleMenu = useSidebarStore((state) => state.toggle);
  const hasThread = useConversationStore(
    (state) => openingThread || (!room && state.currentConversationId !== null),
  );
  const unread = useUnreadNotificationCount();
  const slot = useContext(PhoneChatBarSlot);
  const [open, setOpen] = useState(false);

  return (
    <div
      data-phone-chat-top
      style={{
        background:
          "var(--phone-chat-mask, linear-gradient(var(--color-background) 68%, transparent 100%))",
      }}
      className="pointer-events-none absolute inset-x-0 top-0 z-30 pb-6 md:hidden"
    >
      <div className="relative flex items-center px-1.5 py-2">
        {room && hasThread ? (
          <Link
            href={pathInCurrentLocale(pathname, ROUTES.ROOM)}
            prefetch={false}
            aria-label={t("rooms")}
            className={control}
          >
            <ArrowLeft aria-hidden />
          </Link>
        ) : (
          <button
            type="button"
            onClick={toggleMenu}
            aria-label={t("toggleMenu")}
            className={control}
          >
            <Menu aria-hidden />
            {unread.count > 0 && (
              <span
                aria-hidden
                className="bg-destructive ring-background absolute top-2 right-2 size-2 rounded-full ring-2"
              />
            )}
          </button>
        )}
        <div
          ref={slot?.set}
          data-phone-chat-bar
          className={cn("flex min-w-0 flex-1 justify-center", hasThread && !room && "ms-11")}
        />
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label={t("inbox")}
          aria-haspopup="dialog"
          aria-expanded={open}
          className={control}
        >
          <Inbox aria-hidden />
          <span className="absolute top-1 right-1">
            <InboxCount collapsed />
          </span>
        </button>
        {hasThread && !room && (
          <Link
            href={pathInCurrentLocale(pathname, ROUTES.CHAT) + "?new=workspace"}
            prefetch={false}
            aria-label={chat("newChat")}
            className={control}
          >
            <SquarePen aria-hidden />
          </Link>
        )}
      </div>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent
          side="bottom"
          focusContent
          className="bg-background max-h-[80dvh] rounded-t-3xl"
        >
          <ActionSheetHeader
            title={t("inbox")}
            closeLabel={common("close")}
            onClose={() => setOpen(false)}
          />
          <div
            className="min-h-0 overflow-y-auto overscroll-contain px-3 pb-3"
            onClickCapture={(event) => {
              if (event.target instanceof Element && event.target.closest("a[href]"))
                setOpen(false);
            }}
          >
            <InboxPage preview />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
