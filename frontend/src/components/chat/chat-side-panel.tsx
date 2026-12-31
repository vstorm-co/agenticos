"use client";

import { useEffect, useEffectEvent, useRef, type ComponentProps, type ReactNode } from "react";
import { BrowserPanelFrame, type PanelSizing } from "./browser-panel-frame";

/** Files and citations use the same responsive, keyboard-resizable dock as browsing. */
export function ChatSidePanel({
  label,
  panelId,
  contained,
  onClose,
  children,
  sizing = "wide",
  ...frame
}: {
  label: string;
  panelId?: string;
  sizing?: PanelSizing;
  contained: boolean;
  onClose: () => void;
  children: ReactNode;
} & Pick<
  ComponentProps<typeof BrowserPanelFrame>,
  "savedWidth" | "onWidthChange" | "hidden" | "arriving" | "rail"
>) {
  const content = useRef<HTMLDivElement>(null);
  // Read as it is when Escape is pressed: a caller's new function must not end the
  // effect, which would take the focus from whatever is being typed in the panel.
  const close = useEffectEvent(onClose);
  useEffect(() => {
    const previousFocus = document.activeElement;
    const root = content.current;
    const key = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (event.target instanceof Element && event.target.closest('[role="dialog"], [role="menu"]'))
        return;
      close();
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("keydown", key);
      if (
        previousFocus instanceof HTMLElement &&
        previousFocus.isConnected &&
        (root?.contains(document.activeElement) || document.activeElement === document.body)
      )
        previousFocus.focus({ preventScroll: true });
    };
  }, []);
  return (
    <BrowserPanelFrame
      label={label}
      contained={contained}
      panelId={panelId}
      layout="sources"
      sizing={sizing}
      {...frame}
    >
      <div
        ref={content}
        data-panel-column
        className="flex h-full min-h-0 min-w-0 flex-col"
        data-native-browser-blocked
      >
        {children}
      </div>
    </BrowserPanelFrame>
  );
}
