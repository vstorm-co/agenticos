"use client";

import { useId, useState, type ReactNode } from "react";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { FILTER_CONTROL } from "./control-styles";
import { Popover, PopoverContent, PopoverTrigger } from "./popover";
import { cn } from "@/lib/utils";

/** Secondary list controls are disclosed on demand at every screen size. */
export function ListFilters({
  active,
  children,
  compact = false,
  mobilePopover = false,
  below = false,
  desktopInline,
  open: controlled,
  onOpenChange,
}: {
  active: number;
  children: ReactNode;
  /** Leave room for search in narrow catalog toolbars. */
  compact?: boolean;
  /** Show the filters in a popover on phones, without moving the results down. */
  mobilePopover?: boolean;
  /** Open the fields on a line of their own under the toolbar, not among its controls. */
  below?: boolean;
  /** Filters with room in the desktop toolbar that belong in the phone popover. */
  desktopInline?: { controls: ReactNode; active: number };
  /** A parent may reveal a field containing a refused filter. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const t = useTranslations("common");
  const [own, setOwn] = useState(false);
  const open = controlled ?? own;
  const id = useId();
  const phone = usePhoneLayout();
  const setOpen = (next: boolean) => {
    setOwn(next);
    onOpenChange?.(next);
  };
  const count = active + (mobilePopover && phone ? (desktopInline?.active ?? 0) : 0);
  const badge = count > 0 && (
    <>
      {" "}
      <span className="bg-foreground text-background rounded-full px-1.5 text-xs leading-5 tabular-nums">
        {count}
      </span>
    </>
  );

  if (mobilePopover && phone) {
    return (
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            className={cn(
              FILTER_CONTROL,
              "touch-hit data-[state=open]:bg-accent inline-flex h-11 min-w-11 shrink-0 touch-manipulation items-center justify-center gap-1 border px-2.5",
            )}
          >
            <SlidersHorizontal className="size-4 shrink-0" aria-hidden />
            <span className="sr-only">{t("filters")}</span>
            {badge}
          </button>
        </PopoverTrigger>
        <PopoverContent
          aria-label={t("filters")}
          align="end"
          collisionPadding={8}
          className="grid gap-2 p-2.5 [&_[role=combobox]]:h-11 [&_[role=combobox]]:w-full"
        >
          {desktopInline?.controls}
          {children}
        </PopoverContent>
      </Popover>
    );
  }

  return (
    <>
      {desktopInline?.controls}
      {children && (
        <>
          <button
            type="button"
            aria-expanded={open}
            aria-controls={id}
            onClick={() => setOpen(!open)}
            className={cn(
              FILTER_CONTROL,
              // The search field's height beside it, which grows to 40px on touch.
              "touch-hit touch:min-h-10 inline-flex shrink-0 touch-manipulation items-center justify-center border max-md:min-h-10",
              compact && "max-sm:min-w-11 max-sm:px-2.5",
            )}
          >
            <SlidersHorizontal className="size-4" aria-hidden />
            <span className={cn(compact && "max-sm:sr-only")}>{t("filters")}</span>
            {badge}
            <ChevronDown
              className={cn(
                "text-muted-foreground size-4 transition-transform motion-reduce:transition-none",
                open && "rotate-180",
                compact && "max-sm:hidden",
              )}
              aria-hidden
            />
          </button>
          <div
            id={id}
            hidden={!open}
            className={cn(
              open && (below ? "flex basis-full flex-wrap items-center gap-2" : "contents"),
            )}
          >
            {children}
          </div>
        </>
      )}
    </>
  );
}
