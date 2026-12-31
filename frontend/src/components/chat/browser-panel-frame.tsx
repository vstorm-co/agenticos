"use client";

import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import { Separator } from "@/components/ui/separator";
import { FULLSCREEN_SAFE } from "@/lib/safe-area";
import { PANEL_GRIP } from "./chat-panel-resize";

export type PanelSizing = "wide" | "sources" | "thread";
/** `wide` is a percentage of the dock; the others are pixels, capped at a share of it. */
const WIDTHS = {
  wide: { min: 35, max: 65, initial: 55, step: 2 },
  sources: { min: 360, max: 420, initial: 400, step: 16, cap: 38 },
  thread: { min: 320, max: 900, initial: 400, step: 16, cap: 62 },
} as const;

const DOCKED = {
  browser:
    "@min-[880px]/browser-layout:relative @min-[880px]/browser-layout:inset-auto @min-[880px]/browser-layout:z-20 @min-[880px]/browser-layout:h-full @min-[880px]/browser-layout:w-(--browser-panel-width) @min-[880px]/browser-layout:shrink-0 @min-[880px]/browser-layout:border-l @min-[880px]/browser-layout:pt-0 @min-[880px]/browser-layout:pb-0",
  sources:
    "@min-[880px]/sources-layout:relative @min-[880px]/sources-layout:inset-auto @min-[880px]/sources-layout:z-20 @min-[880px]/sources-layout:h-full @min-[880px]/sources-layout:w-(--browser-panel-width) @min-[880px]/sources-layout:shrink-0 @min-[880px]/sources-layout:border-l @min-[880px]/sources-layout:pt-0 @min-[880px]/sources-layout:pb-0",
  // Sooner than the others: widening the room list must not turn the thread into an overlay.
  thread:
    "@min-[680px]/sources-layout:relative @min-[680px]/sources-layout:inset-auto @min-[680px]/sources-layout:z-20 @min-[680px]/sources-layout:h-full @min-[680px]/sources-layout:w-(--browser-panel-width) @min-[680px]/sources-layout:shrink-0 @min-[680px]/sources-layout:border-l @min-[680px]/sources-layout:pt-0 @min-[680px]/sources-layout:pb-0",
} as const;

const HANDLE_SHOWN = {
  browser: "@min-[880px]/browser-layout:block",
  // A narrower Sources dock cannot resize: its 38% cap binds even at 360px.
  sources: "@min-[948px]/sources-layout:block",
  thread: "@min-[680px]/sources-layout:block",
} as const;

/** Dock in the available chat width; narrow chats use the full screen. */
export function BrowserPanelFrame({
  children,
  label,
  contained = false,
  panelId,
  layout = "browser",
  sizing = "wide",
  savedWidth,
  onWidthChange,
  hidden = false,
  arriving = false,
}: {
  children: ReactNode;
  label?: string;
  contained?: boolean;
  panelId?: string;
  layout?: "browser" | "sources";
  sizing?: PanelSizing;
  /** The width the reader chose before; without one the panel opens at its default. */
  savedWidth?: number | null;
  /** Keeps the reader's width; null once they reset it. */
  onWidthChange?: (width: number | null) => void;
  /** Kept as it is, out of sight, while another panel stands in its place. */
  hidden?: boolean;
  /** Just opened: it slides in. */
  arriving?: boolean;
}) {
  const t = useTranslations("chat");
  const id = useId();
  const panel = useRef<HTMLElement>(null);
  const limits = WIDTHS[sizing];
  const cap = "cap" in limits ? limits.cap : null;
  const place = sizing === "thread" ? "thread" : layout;
  const [dockWidth, setDockWidth] = useState<number | null>(null);
  useEffect(() => {
    const dock = panel.current?.parentElement;
    if (!dock || contained || cap === null) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setDockWidth(entry.contentRect.width);
    });
    observer.observe(dock);
    return () => observer.disconnect();
  }, [contained, cap]);
  const maxWidth =
    cap !== null && dockWidth !== null ? Math.min(limits.max, (dockWidth * cap) / 100) : limits.max;
  const bounded = (width: number) => Math.min(maxWidth, Math.max(limits.min, width));
  const [width, setLocalWidth] = useState<number>(savedWidth ?? limits.initial);
  const setWidth = (next: number) => {
    setLocalWidth(next);
    onWidthChange?.(next);
  };
  const visibleWidth = Math.min(width, maxWidth);
  const [dragging, setDragging] = useState(false);
  const style: CSSProperties & { "--browser-panel-width": string } = {
    "--browser-panel-width": cap !== null ? `min(${width}px, ${cap}%)` : `${width}%`,
    display: hidden ? "none" : undefined,
  };
  return (
    <aside
      ref={panel}
      id={panelId ?? id}
      aria-label={label ?? t("browserHeading")}
      style={style}
      inert={hidden}
      className={cn(
        "bg-background fixed inset-0 z-50 flex min-h-0 min-w-0 flex-col",
        // Over the whole screen the panel is drawn under a phone's status bar and
        // home indicator (`viewportFit: "cover"`), and in the desktop app under its
        // title bar: its header - and the close button in it - sat beneath the clock.
        !contained && FULLSCREEN_SAFE,
        contained && "absolute",
        // Docked beside the chat it sits below the console's own header, which clears both.
        !contained && DOCKED[place],
        arriving && "workspace-arrive",
      )}
    >
      {!contained && (
        <Separator
          decorative={false}
          orientation="vertical"
          tabIndex={0}
          aria-label={t("browserResize")}
          aria-controls={panelId ?? id}
          aria-valuemin={Math.min(limits.min, Math.round(maxWidth))}
          aria-valuemax={Math.round(maxWidth)}
          aria-valuenow={Math.round(visibleWidth)}
          className={cn(
            "hover:bg-foreground/10 focus-visible:bg-foreground/10 absolute inset-y-0 left-0 z-30 hidden w-3 -translate-x-1/2 cursor-col-resize touch-none bg-transparent focus-visible:outline-none",
            sizing === "thread" && PANEL_GRIP,
            HANDLE_SHOWN[place],
          )}
          onKeyDown={(event) => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            setWidth(
              event.key === "Home"
                ? limits.min
                : event.key === "End"
                  ? maxWidth
                  : bounded(
                      visibleWidth + (event.key === "ArrowLeft" ? limits.step : -limits.step),
                    ),
            );
          }}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.preventDefault();
            event.currentTarget.setPointerCapture(event.pointerId);
            setDragging(true);
          }}
          onPointerMove={(event) => {
            if (!dragging) return;
            const bounds = panel.current?.parentElement?.getBoundingClientRect();
            if (bounds && bounds.width > 0)
              setWidth(
                bounded(
                  cap !== null
                    ? bounds.right - event.clientX
                    : ((bounds.right - event.clientX) / bounds.width) * 100,
                ),
              );
          }}
          onPointerUp={() => setDragging(false)}
          onPointerCancel={() => setDragging(false)}
          onLostPointerCapture={() => setDragging(false)}
          onDoubleClick={() => {
            setLocalWidth(limits.initial);
            onWidthChange?.(null);
          }}
        />
      )}
      {dragging && (
        <div data-native-browser-blocked className="fixed inset-0 z-40 cursor-col-resize" />
      )}
      {children}
    </aside>
  );
}
