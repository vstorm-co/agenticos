"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Menu, MessagesSquare } from "lucide-react";
import { useTranslations } from "next-intl";

import { useUnreadNotificationCount } from "@/hooks/use-notifications";
import { ROUND_CHROME } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";
import { useChatSidebarStore, useSidebarStore } from "@/stores";

interface Slot {
  element: HTMLElement | null;
  set: (element: HTMLElement | null) => void;
  title: string | null;
  setTitle: (title: string | null) => void;
}

const PhoneChatBarSlot = createContext<Slot | null>(null);

/** Lets the chat put its own ⋯ into the bar, beside the conversations. */
export function PhoneChatBarProvider({ children }: { children: ReactNode }) {
  const [element, set] = useState<HTMLElement | null>(null);
  const [title, setTitle] = useState<string | null>(null);
  return (
    <PhoneChatBarSlot.Provider value={{ element, set, title, setTitle }}>
      {children}
    </PhoneChatBarSlot.Provider>
  );
}

/** Names the open conversation in the phone's bar while the caller is mounted. */
export function usePhoneChatBarTitle(title: string | null): void {
  const setTitle = useContext(PhoneChatBarSlot)?.setTitle;
  useEffect(() => {
    if (!setTitle) return;
    setTitle(title);
    return () => setTitle(null);
  }, [setTitle, title]);
}

/** Where the chat's ⋯ goes on a phone; null outside the chat page, or before the bar mounts. */
export function usePhoneChatBarSlot(): HTMLElement | null {
  return useContext(PhoneChatBarSlot)?.element ?? null;
}

/**
 * The chat's top on a phone: the menu on the left, the open conversation's
 * title, and on the right one pill with the conversations and the chat's ⋯
 * (#2066, #2097). A new chat is the list's own first action, so it is not
 * repeated here.
 *
 * The page's own header steps aside on the chat (`MobileHeader`). The bar has
 * its own background (#3959 round 3): buttons floating over a fading transcript
 * left the reader not knowing which chat was open. The menu carries a dot while
 * something in the inbox is unread, since the bell is in the drawer it opens.
 */
export function PhoneChatBar() {
  const t = useTranslations("nav");
  const toggleMenu = useSidebarStore((state) => state.toggle);
  const openConversations = useChatSidebarStore((state) => state.open);
  const unread = useUnreadNotificationCount();
  const slot = useContext(PhoneChatBarSlot);

  return (
    <div
      data-phone-chat-top
      className="bg-background border-border absolute inset-x-0 top-0 z-30 border-b md:hidden"
    >
      <div className="relative flex items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          onClick={toggleMenu}
          aria-label={t("toggleMenu")}
          className={cn(ROUND_CHROME, "relative")}
        >
          <Menu aria-hidden />
          {unread.count > 0 && (
            <span
              aria-hidden
              className="bg-destructive ring-background absolute top-2 right-2 size-2 rounded-full ring-2"
            />
          )}
        </button>
        <p className="min-w-0 flex-1 truncate text-center text-sm font-medium">
          {slot?.title ?? ""}
        </p>
        <div
          data-phone-chat-bar
          className={cn(
            ROUND_CHROME,
            "[&_button]:text-foreground h-auto w-auto gap-1 p-1 [&_button]:inline-flex [&_button]:size-11 [&_button]:items-center [&_button]:justify-center [&_button]:rounded-full",
          )}
        >
          <button type="button" onClick={openConversations} aria-label={t("openConversations")}>
            <MessagesSquare aria-hidden />
          </button>
          <span ref={slot?.set} className="contents" />
        </div>
      </div>
    </div>
  );
}
