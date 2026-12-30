import type { ReactNode } from "react";

import { MENU_BUTTON_HOVER, MENU_ROW } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";

/** One choice in a panel beside the `+` menu, in the menu's own rhythm. */
export const CHOICE_ROW = cn(
  MENU_ROW,
  MENU_BUTTON_HOVER,
  "focus-visible:ring-ring w-full gap-2.5 rounded-lg text-left focus-visible:ring-2 focus-visible:ring-inset",
);

/** A list to search beside the `+` menu's row: the field on top, what it finds under it. */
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
      <div className="border-border flex h-12 shrink-0 items-center gap-2 border-b pr-1.5 pl-4">
        <input
          type="text"
          value={query}
          onChange={(event) => onQuery(event.target.value)}
          placeholder={label}
          aria-label={label}
          className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-sm outline-none"
        />
        {action}
      </div>
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain p-2">
        {children}
      </div>
    </div>
  );
}
