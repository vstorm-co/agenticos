"use client";

import { useEffect, useEffectEvent, useRef, type ComponentProps, type ReactNode } from "react";
import { X } from "lucide-react";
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
  "savedWidth" | "onWidthChange" | "hidden" | "arriving"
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
        className="flex h-full min-h-0 min-w-0 flex-col"
        data-native-browser-blocked
      >
        {children}
      </div>
    </BrowserPanelFrame>
  );
}

/** A quiet title, optional contextual action and close in a fixed order. */
export function ChatPanelHeader({
  title,
  icon,
  closeLabel,
  onClose,
  actions,
  subtitle,
}: {
  title: ReactNode;
  icon: ReactNode;
  closeLabel: string;
  onClose: () => void;
  actions?: ReactNode;
  subtitle?: ReactNode;
}) {
  return (
    <header className="border-border shrink-0 border-b px-4 py-3">
      <div className="flex min-h-8 items-center gap-2">
        <span className="text-muted-foreground shrink-0" aria-hidden>
          {icon}
        </span>
        <h2 className="text-foreground min-w-0 flex-1 truncate text-sm font-medium">{title}</h2>
        {actions}
        <button
          type="button"
          onClick={onClose}
          aria-label={closeLabel}
          className="text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring flex size-8 shrink-0 items-center justify-center rounded-lg outline-none focus-visible:ring-2"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
      {subtitle && <p className="text-muted-foreground mt-1 text-xs leading-5">{subtitle}</p>}
    </header>
  );
}
