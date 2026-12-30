"use client";

import * as React from "react";
import { ChevronRight, ListFilter, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { MENU_BUTTON_HOVER, MENU_ROW } from "./control-styles";

/** True inside a list's filter menu, where a select is a row and its options open beside it. */
export const FilterMenuContext = React.createContext(false);

export const FILTER_ROW = cn(
  MENU_ROW,
  MENU_BUTTON_HOVER,
  "focus-visible:ring-ring data-[state=open]:bg-foreground/[0.09] w-full cursor-pointer gap-3 rounded-lg text-left focus-visible:ring-2 focus-visible:ring-inset max-md:min-h-12 [&>svg]:text-muted-foreground",
);

/** Where a filter's choices open: beside the menu, as the composer's `+` opens its own. */
export const BESIDE = {
  side: "right",
  align: "start",
  sideOffset: 14,
  alignOffset: -8,
} as const;

/** What a filter row reads: what it narrows by, and what it is set to. */
export function FilterRowText({
  icon: Icon = ListFilter,
  label,
  children,
}: {
  icon?: LucideIcon;
  label: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <>
      <Icon aria-hidden />
      <span className="shrink-0">{label}</span>
      <span className="text-muted-foreground ms-auto min-w-0 truncate text-end">{children}</span>
      <ChevronRight aria-hidden />
    </>
  );
}

/** A row of a list's filter menu, for a filter that is not a plain select. */
export const FilterRow = React.forwardRef<
  HTMLButtonElement,
  Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "value"> & {
    icon?: LucideIcon;
    label: string;
    /** What it is set to now, in the reader's words. */
    value: React.ReactNode;
  }
>(({ icon, label, value, className, ...props }, ref) => (
  <button
    ref={ref}
    type="button"
    aria-label={label}
    className={cn(FILTER_ROW, className)}
    {...props}
  >
    <FilterRowText icon={icon} label={label}>
      {value}
    </FilterRowText>
  </button>
));
FilterRow.displayName = "FilterRow";
