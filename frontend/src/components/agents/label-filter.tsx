"use client";

import type { LucideIcon } from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import { BESIDE, FilterRow } from "@/components/ui/filter-menu";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

/**
 * A multi-select over one discovery facet - the agents catalog's categories or
 * tags, the skills' categories - as one row of a list's filter menu.
 *
 * The choices are the server's (every label on an agent the caller may list),
 * so a filter is picked rather than guessed at. A selected value the choices no
 * longer carry - its last agent was archived out of the listing - stays in the
 * menu, checked, so it can still be unpicked.
 *
 * `max` is how many the API honours. Past it the server keeps the first and
 * drops the rest silently, so once it is reached the unchecked choices are
 * disabled rather than offered as picks that would change nothing (#1930).
 */
export function LabelFilter({
  icon,
  options,
  selected,
  onChange,
  labelOf = (value) => value,
  ariaLabel,
  allLabel,
  countLabel,
  clearLabel,
  max,
}: {
  icon?: LucideIcon;
  options: string[];
  selected: string[];
  onChange: (next: string[]) => void;
  /** A value in the reader's words, where it is not one already. */
  labelOf?: (value: string) => string;
  ariaLabel: string;
  allLabel: string;
  countLabel: (count: number) => string;
  clearLabel: string;
  max?: number;
}) {
  const phone = usePhoneLayout();
  const choices = [...new Set([...options, ...selected])].sort();
  if (choices.length === 0) return null;
  const full = max !== undefined && selected.length >= max;

  const toggle = (value: string) =>
    onChange(
      selected.includes(value) ? selected.filter((entry) => entry !== value) : [...selected, value],
    );

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <FilterRow
          icon={icon}
          label={ariaLabel}
          value={
            selected.length === 0
              ? allLabel
              : selected.length === 1
                ? labelOf(selected[0]!)
                : countLabel(selected.length)
          }
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        {...(!phone && BESIDE)}
        className="max-h-80 min-w-56 overflow-y-auto"
      >
        {choices.map((value) => (
          <DropdownMenuCheckboxItem
            key={value}
            checked={selected.includes(value)}
            disabled={full && !selected.includes(value)}
            onCheckedChange={() => toggle(value)}
            // Picking several is the point; the menu staying open is what
            // makes it a multi-select rather than a detour.
            onSelect={(event) => event.preventDefault()}
          >
            {labelOf(value)}
          </DropdownMenuCheckboxItem>
        ))}
        {selected.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => onChange([])}>{clearLabel}</DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
