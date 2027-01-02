"use client";

import { useEffect, useLayoutEffect, useRef, useSyncExternalStore, type ReactNode } from "react";

import { Sheet, SheetClose, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";

/** Narrower than this, a list and what it opened do not fit side by side. */
const STACKED_QUERY = "(max-width: 1023px)";

function subscribe(onChange: () => void): () => void {
  const query = window.matchMedia(STACKED_QUERY);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

/** Whether a side panel opens over the page rather than beside it. */
export function useStackedLayout(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(STACKED_QUERY).matches,
    () => false,
  );
}

/** A list with room beside it for what one of its rows opens. */
export function SplitView({ panel, children }: { panel: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-0 min-w-0 flex-1 items-stretch gap-5">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">{children}</div>
      {panel}
    </div>
  );
}

/**
 * What a row of a list opens: beside the list where there is room, so the next
 * row is one click away, and over it where there is not.
 *
 * Not a dialog when it sits beside the list - nothing is covered and nothing is
 * inert - so Escape is answered here. One pressed inside a dialog, a menu or a
 * field of the page belongs to that; one in the panel's own field closes it.
 */
export function SidePanel({
  title,
  subtitle,
  actions,
  footer,
  onClose,
  className,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
  /** Absent for a panel that is part of the page, beside its list, and so never goes. */
  onClose?: () => void;
  className?: string;
  children: ReactNode;
}) {
  const stacked = useStackedLayout();
  const panel = useRef<HTMLElement>(null);
  // Beside the page the panel takes no focus, but closing it from inside must not
  // drop the reader at the top of the document.
  useLayoutEffect(() => {
    const opener = document.activeElement;
    const element = panel.current;
    return () => {
      if (element?.contains(document.activeElement) && opener instanceof HTMLElement)
        opener.focus();
    };
  }, []);
  useEffect(() => {
    if (stacked || onClose === undefined) return;
    const leave = onClose;
    function dismiss(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (event.target instanceof Element) {
        const field = event.target.closest("input, textarea, [contenteditable]");
        if (event.target.closest('[role="dialog"], [role="menu"]')) return;
        if (field && !panel.current?.contains(field)) return;
      }
      leave();
    }
    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [stacked, onClose]);

  const body = <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>;
  const foot = footer && <div className="flex items-center gap-2 px-5 py-3">{footer}</div>;
  if (stacked)
    return (
      <Sheet open onOpenChange={(open) => !open && onClose?.()}>
        <SheetContent side="right" className="bg-background w-full sm:max-w-xl">
          <SheetHeader className="shrink-0 py-4">
            <div className="min-w-0">
              <SheetTitle className="break-words">{title}</SheetTitle>
              {subtitle && <div className="text-muted-foreground text-xs">{subtitle}</div>}
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {actions}
              <SheetClose onClick={() => onClose?.()} />
            </div>
          </SheetHeader>
          {body}
          {foot}
        </SheetContent>
      </Sheet>
    );
  return (
    <aside
      ref={panel}
      aria-label={title}
      className={cn(
        "bg-panel fade-in animate-in sticky top-0 flex max-h-[calc(100dvh-8rem)] w-[26rem] shrink-0 flex-col self-start overflow-hidden rounded-2xl duration-200 xl:w-[32rem] 2xl:w-[40rem]",
        className,
      )}
    >
      <header className="flex shrink-0 items-start gap-2 px-5 pt-4 pb-1">
        <div className="min-w-0 flex-1">
          <h2 className="text-foreground text-base font-semibold break-words">{title}</h2>
          {subtitle && <div className="text-muted-foreground mt-0.5 text-xs">{subtitle}</div>}
        </div>
        {actions}
        {onClose && <SheetClose onClick={onClose} />}
      </header>
      {body}
      {foot}
    </aside>
  );
}
