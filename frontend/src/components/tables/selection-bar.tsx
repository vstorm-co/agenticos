"use client";

import { useEffect, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { X } from "lucide-react";

import { Button } from "@/components/ui";

/** Where typing goes: an Escape there belongs to the field, not to the selection. */
function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

/**
 * The bar floating over the bottom of the grid while rows are ticked: how many,
 * a control to untick them all, then what can be done with them.
 *
 * Escape clears the selection from anywhere on the page, unless something else
 * answers it first - a menu, a dialog or the record sheet closes and calls
 * `preventDefault`, and a field being typed in keeps its own Escape - so the
 * key that closes the topmost thing never also drops a selection under it.
 */
export function SelectionBar({
  count,
  onClear,
  children,
}: {
  count: number;
  onClear: () => void;
  /** The actions, as compact buttons. */
  children: ReactNode;
}) {
  const t = useTranslations("tables.grid");

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || isTyping(event.target)) return;
      onClear();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClear]);

  return (
    <div
      role="toolbar"
      aria-label={t("selected", { count })}
      // Above the footer row pinned under the grid, never over its figures.
      className="border-border bg-popover absolute bottom-12 left-1/2 z-30 flex h-10 max-w-[calc(100%-2rem)] -translate-x-1/2 items-center gap-1 rounded-xl border py-1 pr-1 pl-3 text-[13px] whitespace-nowrap shadow-lg max-md:bottom-2 max-md:h-12 max-md:rounded-full"
    >
      <span className="font-medium tabular-nums">{t("selected", { count })}</span>
      <Button
        variant="ghost"
        size="icon-sm"
        className="text-muted-foreground size-7 max-md:size-11"
        aria-label={t("clearSelection")}
        aria-keyshortcuts="Escape"
        title={t("clearSelectionHint")}
        onClick={onClear}
      >
        <X />
      </Button>
      <span aria-hidden="true" className="bg-border mx-1 h-5 w-px" />
      {children}
    </div>
  );
}
