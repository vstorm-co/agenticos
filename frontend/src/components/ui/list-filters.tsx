"use client";

import { useId, useState, type ReactNode } from "react";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";

import { FILTER_CONTROL } from "./control-styles";
import { cn } from "@/lib/utils";

/** Secondary list controls are disclosed on demand at every screen size. */
export function ListFilters({
  active,
  children,
  compact = false,
  open: controlled,
  onOpenChange,
}: {
  active: number;
  children: ReactNode;
  /** Leave room for search in narrow catalog toolbars. */
  compact?: boolean;
  /** A parent may reveal a field containing a refused filter. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const t = useTranslations("common");
  const [own, setOwn] = useState(false);
  const open = controlled ?? own;
  const id = useId();
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          setOwn(!open);
          onOpenChange?.(!open);
        }}
        className={cn(
          FILTER_CONTROL,
          // The search field's height beside it, which grows to 40px on touch.
          "touch-hit touch:min-h-10 inline-flex shrink-0 touch-manipulation items-center justify-center border max-md:min-h-10",
          compact && "max-sm:min-w-11 max-sm:px-2.5",
        )}
      >
        <SlidersHorizontal className="size-4" aria-hidden />
        <span className={cn(compact && "max-sm:sr-only")}>{t("filters")}</span>
        {/* A space for whoever hears the name: "Filters 3", not "Filters3". */}
        {active > 0 && " "}
        {active > 0 && (
          <span className="bg-foreground text-background rounded-full px-1.5 text-xs leading-5 tabular-nums">
            {active}
          </span>
        )}
        <ChevronDown
          className={cn(
            "text-muted-foreground size-4 transition-transform motion-reduce:transition-none",
            open && "rotate-180",
            compact && "max-sm:hidden",
          )}
          aria-hidden
        />
      </button>
      <div id={id} hidden={!open} className={cn(open && "contents")}>
        {children}
      </div>
    </>
  );
}
