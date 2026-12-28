"use client";

import { useRef, type ReactNode } from "react";
import { useConsoleTitle } from "@/hooks/use-console-title";
import { usePhoneRowReturn } from "@/hooks/use-phone-row-return";
import { usePathname } from "next/navigation";
import { stripLocale } from "@/lib/active-route";
import { useLocalClock } from "@/hooks/use-local-clock";
import { partOfDay } from "@/lib/part-of-day";
import { cn } from "@/lib/utils";

/** The page is a sheet lying on the navigation's surface. The frame owns page insets; chat uses its own draggable header and full area. */
export function MainViewport({ children }: { children: ReactNode }) {
  const main = useRef<HTMLElement>(null);
  useConsoleTitle(main);
  const pathname = stripLocale(usePathname());
  const rememberRow = usePhoneRowReturn(main, pathname);
  const chat = pathname === "/chat" || pathname === "/room";
  const now = useLocalClock();
  const settings = /^\/(?:settings|admin)(?:\/|$)|^\/orgs\/[^/]+\//.test(pathname);
  return (
    <div
      data-day={now ? partOfDay(now.getHours()) : undefined}
      className="bg-background border-control-edge relative flex min-h-0 min-w-0 flex-1 flex-col md:my-2.5 md:me-2.5 md:overflow-hidden md:rounded-[1.75rem] md:border"
    >
      {chat && <div aria-hidden className="chat-window-drag-region" data-tauri-drag-region />}
      {!chat && <div aria-hidden className="window-drag-strip" data-tauri-drag-region />}
      {/* The page a day starts on carries its light behind the greeting; the
          first chat screen paints the same one on its own surface. */}
      {pathname === "/dashboard" && <div aria-hidden className="day-light" />}
      <main
        ref={main}
        onClickCapture={rememberRow}
        id="main"
        tabIndex={-1}
        className={cn(
          "relative flex min-h-0 flex-1 flex-col overflow-auto rounded-[inherit]",
          chat
            ? "p-0"
            : "px-3 pt-(--page-inset-top) [--page-inset-top:0.5rem] sm:px-(--page-gutter) sm:[--page-inset-top:1.25rem] md:[--field-height:2.375rem]",
          settings ? "[--page-gutter:1rem]" : "[--page-gutter:1.5rem]",
        )}
      >
        {children}
      </main>
    </div>
  );
}
