"use client";

import { useRef, type ReactNode } from "react";
import { useBackScroll } from "@/hooks/use-back-scroll";
import { useConsoleTitle } from "@/hooks/use-console-title";
import { usePhoneRowReturn } from "@/hooks/use-phone-row-return";
import { usePathname } from "next/navigation";
import { stripLocale } from "@/lib/active-route";
import { cn } from "@/lib/utils";

/** The page is a sheet lying on the navigation's surface. The frame owns page insets; chat uses its own draggable header and full area. */
export function MainViewport({ children }: { children: ReactNode }) {
  const main = useRef<HTMLElement>(null);
  useConsoleTitle(main);
  const address = usePathname();
  const pathname = stripLocale(address);
  const rememberRow = usePhoneRowReturn(main, pathname);
  useBackScroll(main, address);
  const chat = pathname === "/chat" || pathname === "/room";
  return (
    <div
      data-page-sheet
      className="bg-background border-border relative flex min-h-0 min-w-0 flex-1 flex-col md:my-2 md:me-2 md:overflow-hidden md:rounded-2xl md:border"
    >
      {chat && <div aria-hidden className="chat-window-drag-region" data-tauri-drag-region />}
      {!chat && <div aria-hidden className="window-drag-strip" data-tauri-drag-region />}
      <main
        ref={main}
        onClickCapture={rememberRow}
        id="main"
        tabIndex={-1}
        className={cn(
          "relative flex min-h-0 flex-1 flex-col overflow-auto rounded-[inherit]",
          // A page that asks for it keeps its width between a short view and a long one.
          "has-[[data-steady-width]]:[scrollbar-gutter:stable]",
          chat
            ? "p-0"
            : "px-3 pt-(--page-inset-top) [--page-gutter:1.5rem] [--page-inset-top:0.5rem] sm:px-(--page-gutter) sm:[--page-inset-top:1.25rem]",
        )}
      >
        {children}
      </main>
    </div>
  );
}
