"use client";

import { useRef } from "react";
import { useTranslations } from "next-intl";
import { TAB_TRIGGER } from "@/components/ui/control-styles";
import { SCROLL_FADE, useScrollFade } from "@/components/ui/scroll-fade";
import { useTabIndicator } from "@/components/ui/use-tab-indicator";
import type { DashboardView } from "@/lib/dashboard/layouts";
import { cn } from "@/lib/utils";

/**
 * Whose dashboard this is: mine, the organization's, a group's or the whole
 * deployment's. A reader with only one of them has nothing to switch.
 */
export function ViewSwitcher({
  views,
  view,
  onViewChange,
  onViewIntent,
}: {
  views: readonly DashboardView[];
  view: DashboardView;
  onViewChange: (view: DashboardView) => void;
  /** Somebody is reaching for a tab they have not picked yet. */
  onViewIntent?: (view: DashboardView) => void;
}) {
  const t = useTranslations("dashboard.views");
  const strip = useRef<HTMLDivElement>(null);
  useScrollFade(strip);
  useTabIndicator(strip, views.length > 1);
  if (views.length < 2) return null;

  return (
    <div
      ref={strip}
      data-tab-indicator="pill"
      className={cn(
        "max-md:bg-muted flex max-w-full scrollbar-none items-center gap-1 overflow-x-auto max-md:w-full max-md:gap-0 max-md:rounded-2xl max-md:p-1",
        SCROLL_FADE,
      )}
      role="group"
      aria-label={t("label")}
    >
      {views.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={view === option}
          onClick={() => onViewChange(option)}
          onPointerEnter={() => onViewIntent?.(option)}
          onFocus={() => onViewIntent?.(option)}
          className={cn(
            TAB_TRIGGER,
            "max-md:grow",
            view === option ? "bg-accent text-foreground" : "text-muted-foreground",
          )}
        >
          {t(`${option}.label`)}
        </button>
      ))}
    </div>
  );
}
