"use client";

import Link from "next/link";
import { MoreHorizontal, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode, Ref } from "react";

import { Button } from "@/components/ui/button";
import {
  MENU_BUTTON_HOVER,
  MENU_LABEL,
  MENU_ROW,
  MENU_SEPARATOR,
} from "@/components/ui/control-styles";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

/**
 * One entry of a page header's overflow menu. Data, not elements: the header
 * draws the same list as a "…" dropdown on a desktop and as rows of the one
 * phone menu, so nothing in it can open a menu of its own.
 */
export type PageMenuEntry =
  | {
      kind: "item";
      label: string;
      icon?: LucideIcon;
      onSelect: () => void;
      disabled?: boolean;
      /** Why it is disabled, as the entry's title. */
      hint?: string;
      destructive?: boolean;
    }
  | { kind: "link"; label: string; icon?: LucideIcon; href: string }
  /** A heading over the entries that follow it. */
  | { kind: "label"; label: string }
  /**
   * Inline content that is not an action - a colour picker. Never a menu,
   * a dropdown or a button that opens one.
   */
  | { kind: "content"; id: string; content: ReactNode }
  | { kind: "separator" };

/** Entries may be written conditionally (`can && {...}`); the falsy ones drop out. */
export type PageMenuEntries = ReadonlyArray<PageMenuEntry | false | "" | 0 | null | undefined>;

export function presentEntries(entries: PageMenuEntries | undefined): PageMenuEntry[] {
  const present = (entries ?? []).filter((entry): entry is PageMenuEntry => Boolean(entry));
  // A separator at either end, or beside another, separates nothing.
  return present.filter(
    (entry, index) =>
      entry.kind !== "separator" ||
      (index > 0 && index < present.length - 1 && present[index + 1]?.kind !== "separator"),
  );
}

/** The desktop "…": one dropdown, aligned to the header's end so it never opens off-screen. */
export function PageMenuDropdown({
  entries,
  triggerRef,
  tour,
}: {
  entries: PageMenuEntry[];
  triggerRef?: Ref<HTMLButtonElement>;
  tour?: string;
}) {
  const t = useTranslations("dashboard");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          ref={triggerRef}
          variant="outline"
          size="icon"
          className="max-md:hidden"
          aria-label={t("moreActions")}
          data-tour={tour}
        >
          <MoreHorizontal aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        {entries.map((entry, index) => {
          switch (entry.kind) {
            case "separator":
              return <DropdownMenuSeparator key={index} />;
            case "label":
              return (
                <DropdownMenuLabel
                  key={index}
                  className="text-muted-foreground text-xs font-normal"
                >
                  {entry.label}
                </DropdownMenuLabel>
              );
            case "content":
              return (
                <div key={entry.id} data-menu-content className="px-2 pb-1.5">
                  {entry.content}
                </div>
              );
            case "link": {
              const Icon = entry.icon;
              return (
                <DropdownMenuItem key={index} asChild>
                  <Link href={entry.href}>
                    {Icon && <Icon aria-hidden />}
                    {entry.label}
                  </Link>
                </DropdownMenuItem>
              );
            }
            case "item": {
              const Icon = entry.icon;
              return (
                <DropdownMenuItem
                  key={index}
                  disabled={entry.disabled}
                  title={entry.hint}
                  onSelect={entry.onSelect}
                  className={cn(entry.destructive && "text-destructive focus:text-destructive")}
                >
                  {Icon && <Icon aria-hidden />}
                  {entry.label}
                </DropdownMenuItem>
              );
            }
          }
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The same entries as rows of the phone's one ⋯ menu, under the page's secondary actions. */
export function PageMenuRows({
  entries,
  onDone,
}: {
  entries: PageMenuEntry[];
  /** Closes the phone menu once an entry has been chosen. */
  onDone: () => void;
}) {
  return (
    <div className="flex flex-col gap-0.5 md:hidden">
      {entries.map((entry, index) => {
        switch (entry.kind) {
          case "separator":
            return <div key={index} role="separator" className={MENU_SEPARATOR} />;
          case "label":
            return (
              <p key={index} className={MENU_LABEL}>
                {entry.label}
              </p>
            );
          case "content":
            return (
              <div key={entry.id} data-menu-content className="px-2 pb-1.5">
                {entry.content}
              </div>
            );
          case "link": {
            const Icon = entry.icon;
            return (
              <Link
                key={index}
                href={entry.href}
                onClick={onDone}
                className={cn(MENU_ROW, MENU_BUTTON_HOVER)}
              >
                {Icon && <Icon aria-hidden />}
                {entry.label}
              </Link>
            );
          }
          case "item": {
            const Icon = entry.icon;
            return (
              <button
                key={index}
                type="button"
                disabled={entry.disabled}
                title={entry.hint}
                data-disabled={entry.disabled || undefined}
                onClick={() => {
                  onDone();
                  entry.onSelect();
                }}
                className={cn(MENU_ROW, MENU_BUTTON_HOVER, entry.destructive && "text-destructive")}
              >
                {Icon && <Icon aria-hidden />}
                {entry.label}
              </button>
            );
          }
        }
      })}
    </div>
  );
}
