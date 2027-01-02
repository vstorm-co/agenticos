import type { ComponentProps, ReactNode } from "react";
import { Command } from "cmdk";

import { MENU_BUTTON_HOVER, MENU_ROW } from "./control-styles";
import { cn } from "@/lib/utils";

/** One choice in a floating list, in the menus' own rhythm. */
export const CHOICE_ROW = cn(
  MENU_ROW,
  MENU_BUTTON_HOVER,
  "focus-visible:ring-ring w-full text-left focus-visible:ring-2 focus-visible:ring-inset",
);

const HEADER = "border-border flex h-12 shrink-0 items-center gap-2 border-b pr-1.5 pl-4";
const FIELD =
  "placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-base outline-none md:text-sm";

/** The scrolling list under a floating panel's search field. */
export const CHOICE_LIST = "scrollbar-thin overflow-y-auto overscroll-contain p-2";

/** The search field heading a floating list whose filtering `cmdk` does. */
export function CommandSearch({
  label,
  ...props
}: Omit<ComponentProps<typeof Command.Input>, "className" | "placeholder"> & { label: string }) {
  return (
    <div className={HEADER}>
      <Command.Input aria-label={label} placeholder={label} className={FIELD} {...props} />
    </div>
  );
}

/** The same field for a list its caller filters. */
export function ChoiceSearch({
  label,
  query,
  onQuery,
  action,
  ...props
}: Omit<ComponentProps<"input">, "className" | "placeholder" | "value" | "onChange"> & {
  label: string;
  query: string;
  onQuery: (query: string) => void;
  /** Beside the search: making one that is not in the list yet. */
  action?: ReactNode;
}) {
  return (
    <div className={HEADER}>
      <input
        type="text"
        inputMode="search"
        autoComplete="off"
        value={query}
        onChange={(event) => onQuery(event.target.value)}
        placeholder={label}
        aria-label={label}
        className={FIELD}
        {...props}
      />
      {action}
    </div>
  );
}

/** A list to search beside a menu's row: the field on top, what it finds under it. */
export function ChoicePanel({
  label,
  query,
  onQuery,
  action,
  children,
}: {
  label: string;
  query: string;
  onQuery: (query: string) => void;
  /** Beside the search: making one that is not in the list yet. */
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex h-80 flex-col">
      <ChoiceSearch label={label} query={query} onQuery={onQuery} action={action} />
      <div className={cn(CHOICE_LIST, "min-h-0 flex-1")}>{children}</div>
    </div>
  );
}
