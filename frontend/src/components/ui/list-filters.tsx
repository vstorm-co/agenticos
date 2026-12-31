"use client";

import { useId, useState, type ReactNode, type Ref } from "react";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { FILTER_CONTROL } from "./control-styles";
import { PhoneFilters } from "./filter-panel";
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
  ref,
}: {
  active: number;
  children: ReactNode;
  /** Leave room for search in narrow catalog toolbars. */
  compact?: boolean;
  /** Include the desktop controls in the phone sheet even when there are no other filters. */
  mobilePopover?: boolean;
  /** Open the fields on a line of their own under the toolbar, not among its controls. */
  below?: boolean;
  /** Filters with room in the desktop toolbar that belong in the phone sheet. */
  desktopInline?: { controls: ReactNode; active: number };
  /** A parent may reveal a field containing a refused filter. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** The button, for a control beside it that takes a filter off and goes away. */
  ref?: Ref<HTMLButtonElement>;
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
  const count = active + (phone ? (desktopInline?.active ?? 0) : 0);
  const badge = count > 0 && (
    <>
      {" "}
      <span className="bg-foreground text-background rounded-full px-1.5 text-xs leading-5 tabular-nums">
        {count}
      </span>
    </>
  );

  if (phone && (mobilePopover || children)) {
    return (
      <PhoneFilters
        title={t("filters")}
        open={open}
        onOpenChange={setOpen}
        trigger={
          <button
            ref={ref}
            type="button"
            data-filters-active={count > 0 || undefined}
            className={cn(
              FILTER_CONTROL,
              "touch-hit data-[state=open]:bg-accent inline-flex h-11 min-w-11 shrink-0 touch-manipulation items-center justify-center gap-1 border px-2.5",
            )}
          >
            <SlidersHorizontal className="size-4 shrink-0" aria-hidden />
            <span className={cn(compact && "sr-only")}>{t("filters")}</span>
            {badge}
          </button>
        }
      >
        <div className="grid min-w-0 gap-3 [&_[role=combobox]]:w-full">
          {desktopInline?.controls}
          {children}
        </div>
      </PhoneFilters>
    );
  }

  return (
    <>
      {desktopInline?.controls}
      {children && (
        <>
          <button
            ref={ref}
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
