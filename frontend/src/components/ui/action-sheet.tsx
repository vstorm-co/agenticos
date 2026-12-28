"use client";

import { ChevronLeft, X, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";

/** Reserve the left slot for Back and the right slot for closing the sheet. */
export function ActionSheetHeader({
  title,
  closeLabel,
  onClose,
  back = false,
  trailing,
}: {
  title: string;
  closeLabel: string;
  onClose: () => void;
  /** Closing a child page returns to its parent sheet. */
  back?: boolean;
  trailing?: ReactNode;
}) {
  const Icon = back ? ChevronLeft : X;
  const control = (
    <button
      type="button"
      onClick={onClose}
      aria-label={closeLabel}
      className="pressable-icon bg-muted text-foreground active:bg-accent inline-flex size-11 items-center justify-center rounded-full"
    >
      <Icon className="size-5" aria-hidden />
    </button>
  );
  return (
    <SheetHeader className="grid min-h-16 shrink-0 grid-cols-[2.75rem_minmax(0,1fr)_2.75rem] items-center gap-2 border-0 px-3 pt-3 pb-2">
      {back ? control : trailing}
      <SheetTitle className="col-start-2 line-clamp-2 min-w-0 text-center text-base leading-tight font-semibold [overflow-wrap:anywhere]">
        {title}
      </SheetTitle>
      {back ? trailing : control}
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
  slidePicker = false,
  muted = false,
  onClick,
  disabled,
}: {
  icon: LucideIcon;
  label: string;
  hint?: string;
  slidePicker?: boolean;
  muted?: boolean;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      data-slide-picker={slidePicker || undefined}
      className={cn(
        "flex min-h-14 w-full items-center gap-3 px-4 text-left disabled:opacity-50",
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
