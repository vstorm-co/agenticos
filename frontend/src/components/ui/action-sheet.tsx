"use client";

import { X, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";

/**
 * A phone's action sheet header: the title centred, a round close button on
 * the left, the way iOS draws a sheet's top bar.
 */
export function ActionSheetHeader({
  title,
  closeLabel,
  onClose,
}: {
  title: string;
  closeLabel: string;
  onClose: () => void;
}) {
  return (
    <SheetHeader className="relative flex-row items-center justify-center border-0 pt-4">
      <button
        type="button"
        onClick={onClose}
        aria-label={closeLabel}
        className="bg-card absolute top-3 left-4 inline-flex size-11 items-center justify-center rounded-full shadow-sm"
      >
        <X className="size-5" aria-hidden />
      </button>
      <SheetTitle className="text-base font-semibold">{title}</SheetTitle>
    </SheetHeader>
  );
}

/** Rows on one card, a hairline between them - a settings list, as a phone draws one. */
export function ActionSheetGroup({ children }: { children: ReactNode }) {
  return (
    <div
      data-action-sheet-group
      className="bg-card divide-border/60 flex flex-col divide-y overflow-hidden rounded-2xl"
    >
      {children}
    </div>
  );
}

/**
 * One full-width row of an action sheet group that does something when tapped.
 * No chevron: the row acts, it does not lead somewhere. A muted row is one that
 * cannot do its thing yet, with `hint` saying why.
 */
export function ActionSheetButton({
  icon: Icon,
  label,
  hint,
  muted = false,
  onClick,
  disabled,
}: {
  icon: LucideIcon;
  label: string;
  hint?: string;
  muted?: boolean;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "active:bg-foreground/[0.04] flex min-h-14 w-full items-center gap-3 px-4 text-left disabled:opacity-50",
        muted && "text-muted-foreground py-2",
      )}
    >
      <Icon className="text-muted-foreground size-5 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="block text-base">{label}</span>
        {hint && <span className="block text-sm">{hint}</span>}
      </span>
    </button>
  );
}

/**
 * One row for a control that is not an action of its own: what it is on the
 * left, the control itself on the right.
 */
export function ActionSheetRow({
  icon: Icon,
  label,
  children,
}: {
  icon: LucideIcon;
  label: string;
  children: ReactNode;
}) {
  return (
    <div data-composer-menu-row className="flex min-h-14 items-center gap-3 px-4">
      <Icon className="text-muted-foreground size-5 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1 truncate text-base">{label}</span>
      <span className="flex shrink-0 items-center">{children}</span>
    </div>
  );
}
