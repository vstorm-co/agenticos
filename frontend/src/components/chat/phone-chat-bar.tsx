"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import { Menu, MessagesSquare } from "lucide-react";
import { useTranslations } from "next-intl";

import { useUnreadNotificationCount } from "@/hooks/use-notifications";
import { ROUND_CHROME } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";
import { useChatSidebarStore, useSidebarStore } from "@/stores";

interface Slot {
  element: HTMLElement | null;
  set: (element: HTMLElement | null) => void;
}

const PhoneChatBarSlot = createContext<Slot | null>(null);

/** Lets the chat put its own ⋯ into the bar, beside the conversations. */
export function PhoneChatBarProvider({ children }: { children: ReactNode }) {
  const [element, set] = useState<HTMLElement | null>(null);
  return <PhoneChatBarSlot.Provider value={{ element, set }}>{children}</PhoneChatBarSlot.Provider>;
}

/** Where the chat's ⋯ goes on a phone; null outside the chat page, or before the bar mounts. */
export function usePhoneChatBarSlot(): HTMLElement | null {
  return useContext(PhoneChatBarSlot)?.element ?? null;
}

/**
 * The chat's top on a phone: no bar, a few buttons floating over the
 * transcript as a messenger draws them - the menu on the left, and on the
 * right one pill with the conversations and the open chat's ⋯ (#2066, #2097).
 * A new chat is the list's own first action, so it is not repeated here.
 *
 * The page's own header steps aside on the chat (`MobileHeader`), so the
 * transcript has the whole height; what scrolls under the buttons fades into
 * the page behind them. The menu carries a dot while something in the inbox
 * is unread, since the bell is in the drawer it opens.
 */
export function PhoneChatBar() {
  const t = useTranslations("nav");
  const toggleMenu = useSidebarStore((state) => state.toggle);
  const openConversations = useChatSidebarStore((state) => state.open);
  const unread = useUnreadNotificationCount();
  const slot = useContext(PhoneChatBarSlot);

  return (
    <div className="pointer-events-none absolute inset-x-0 top-0 z-30 md:hidden">
      <div className="from-background via-background/85 absolute inset-x-0 top-0 h-20 bg-gradient-to-b to-transparent" />
      <div className="relative flex items-center justify-between px-3 pt-2">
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
