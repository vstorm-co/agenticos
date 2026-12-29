"use client";

import type { ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";
import { FILTER_CONTROL } from "./control-styles";
import { FilterPanel } from "./filter-panel";
import { CountPill } from "@/components/ui/count-pill";

/**
 * Everything that narrows a list, behind one icon beside its search: a panel under
 * the icon, a sheet on a phone. The filters never add a line above the list.
 */
export function ListFilters({
  active,
  children,
  open,
  onOpenChange,
}: {
  /** How many filters are set, shown on the icon. */
  active: number;
  children: ReactNode;
  /** A parent may open the panel, to reveal a field holding a refused filter. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const t = useTranslations("common");
  const phone = usePhoneLayout();
  return (
    <FilterPanel
      title={t("filters")}
      open={open}
      onOpenChange={onOpenChange}
      className="max-h-[min(32rem,var(--radix-popover-content-available-height))] w-72 scrollbar-thin overflow-y-auto overscroll-contain"
      trigger={
        <button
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
      <div className="grid min-w-0 gap-3 [&_[role=combobox]]:w-full [&_button[aria-haspopup]]:w-full [&_button[aria-haspopup]]:justify-between">
        {children}
      </div>
    </FilterPanel>
  );
}
