"use client";

import { Fragment, type ReactNode } from "react";
import Link from "next/link";
import { MoreHorizontal, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

export interface RowAction {
  key: string;
  label: string;
  icon: LucideIcon;
  /** Runs here; an action that opens a page of its own takes `href` instead. */
  onSelect?: () => void;
  href?: string;
  /** Last, after a rule and in red: it takes something away. */
  destructive?: boolean;
  disabled?: boolean;
  /** Why it is disabled, or what else to know before choosing it. */
  hint?: string;
  tour?: string;
}

/**
 * What can be done to one row or card, behind one "…" at its end.
 *
 * The same control in every table and on every card, so an action is always in
 * the same place and a delete is never a button beside an edit. Falsy entries
 * are the ones this person may not take; with none left there is no control.
 */
export function RowActions({
  name,
  actions,
  disabled,
  className,
  children,
}: {
  /** What the actions belong to: names the button for a reader who cannot see the row. */
  name: string;
  actions: readonly (RowAction | false | null | undefined)[];
  disabled?: boolean;
  className?: string;
  /** Rows that load something of their own, mounted only while the menu is open. */
  children?: ReactNode;
}) {
  const t = useTranslations("common");
  const offered = actions.filter((action): action is RowAction => Boolean(action));
  if (offered.length === 0 && !children) return null;
  const ordered = [
    ...offered.filter((action) => !action.destructive),
    ...offered.filter((action) => action.destructive),
  ];
  const firstDestructive = ordered.findIndex((action) => action.destructive);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          disabled={disabled}
          aria-label={t("resourceActions", { name })}
          // The row under it may open on a click of its own.
          onClick={(event) => event.stopPropagation()}
          className={cn("text-muted-foreground touch:size-11 relative shrink-0", className)}
        >
          <MoreHorizontal className="size-4" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" onClick={(event) => event.stopPropagation()}>
        {ordered.map(
          ({ key, label, icon: Icon, onSelect, href, destructive, hint, ...rest }, i) => (
            <Fragment key={key}>
              {i > 0 && i === firstDestructive && <DropdownMenuSeparator />}
              <DropdownMenuItem
                asChild={href !== undefined}
                disabled={rest.disabled}
                title={hint}
                data-tour={rest.tour}
                onSelect={onSelect}
                className={destructive ? "text-destructive" : undefined}
              >
                {href === undefined ? (
                  <>
                    <Icon className="size-4" aria-hidden />
                    {label}
                  </>
                ) : (
                  <Link href={href}>
                    <Icon className="size-4" aria-hidden />
                    {label}
                  </Link>
                )}
              </DropdownMenuItem>
            </Fragment>
          ),
        )}
        {children}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
