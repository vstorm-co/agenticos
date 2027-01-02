"use client";

import type { ReactNode, Ref } from "react";
import { SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";
import { FILTER_CONTROL } from "./control-styles";
import { FilterMenuContext } from "./filter-menu";
import { FilterPanel } from "./filter-panel";
import { CountPill } from "@/components/ui/count-pill";

/**
 * Everything that narrows a list, behind one icon beside its search: a menu of rows
 * under the icon, a sheet on a phone. A row says what it narrows by and what it is
 * set to, and its choices open beside it, as the composer's `+` opens its own. The filters never add a line above the list.
 */
export function ListFilters({
  active,
  children,
  open,
  onOpenChange,
  ref,
}: {
  /** How many filters are set, shown on the icon. */
  active: number;
  children: ReactNode;
  /** A parent may open the panel, to reveal a field holding a refused filter. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** The button, for a control beside it that takes a filter off and goes away. */
  ref?: Ref<HTMLButtonElement>;
}) {
  const t = useTranslations("common");
  const phone = usePhoneLayout();
  return (
    <FilterPanel
      title={t("filters")}
      open={open}
      onOpenChange={onOpenChange}
      className="max-h-[min(32rem,var(--radix-popover-content-available-height))] w-72 scrollbar-thin overflow-y-auto overscroll-contain rounded-2xl p-2"
      trigger={
        <button
          ref={ref}
          type="button"
          data-filters-active={active > 0 || undefined}
          title={phone ? undefined : t("filters")}
          className={cn(
            FILTER_CONTROL,
            "touch-hit data-[state=open]:bg-accent inline-flex shrink-0 touch-manipulation items-center justify-center gap-1",
            phone
              ? "bg-control h-11 min-w-11 rounded-full border-transparent px-3"
              : "touch:min-h-10 h-(--field-height) min-w-(--field-height) border px-2",
          )}
        >
          <SlidersHorizontal className="size-4 shrink-0" aria-hidden />
          <span className="sr-only">{t("filters")}</span>
          {active > 0 && (
            <>
              {" "}
              <CountPill>{active}</CountPill>
            </>
          )}
        </button>
      }
    >
      <FilterMenuContext.Provider value={true}>
        <div className="grid min-w-0 gap-0.5">{children}</div>
      </FilterMenuContext.Provider>
    </FilterPanel>
  );
}
