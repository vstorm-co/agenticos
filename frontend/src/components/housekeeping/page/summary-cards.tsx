"use client";

import { CalendarClock, EyeOff, ListChecks, PiggyBank, type LucideIcon } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { FigureCard } from "@/components/ui/figure";
import { Skeleton } from "@/components/ui/skeleton";
import { useComingUp, useHiddenAndKept } from "@/hooks/use-housekeeping-findings";
import type { HousekeepingSummary } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import type { PageTab } from "./tabs";

// i18n-exempt: a placeholder for a figure that could not be read, not copy
const DASH = "—";

interface SummaryCard {
  key: string;
  tab: PageTab;
  label: string;
  icon: LucideIcon;
  /** Null while it loads; a dash when its read failed. */
  value: number | string | null;
  warning?: boolean;
}

/**
 * The page's four figures - what waits for review, what it would save, what falls due
 * this week and what the caller set aside - each opening the tab that lists it. The
 * saving is left out for a reader who may not see spending.
 */
export function SummaryCards({
  summary,
  active,
  onSelect,
}: {
  summary: HousekeepingSummary;
  active: PageTab;
  onSelect: (tab: PageTab) => void;
}) {
  const t = useTranslations("housekeeping.page.summary");
  const locale = useLocale();
  const money = useMoney();
  const comingUp = useComingUp();
  const hidden = useHiddenAndKept();

  const items = summary.items;
  const moneyVisible = summary.money_visible;
  const saving = items.reduce((total, item) => total + Number(item.estimated_monthly_usd ?? 0), 0);
  const cards: SummaryCard[] = [
    {
      key: "review",
      tab: "review",
      label: t("toReview"),
      icon: ListChecks,
      value: items.reduce((total, item) => total + item.count, 0),
    },
    ...(moneyVisible
      ? [
          {
            key: "saving",
            tab: "review" as const,
            label: t("couldSave"),
            icon: PiggyBank,
            value: money.format(String(saving), locale),
          },
        ]
      : []),
    {
      key: "coming-up",
      tab: "coming-up",
      label: t("comingUp"),
      icon: CalendarClock,
      value: comingUp.error ? DASH : comingUp.isLoading ? null : comingUp.thisWeek.length,
      warning: true,
    },
    {
      key: "hidden",
      tab: "hidden",
      label: t("hiddenAndKept"),
      icon: EyeOff,
      value: hidden.error
        ? DASH
        : hidden.isLoading
          ? null
          : hidden.snoozed.length + hidden.muted.length + hidden.kept.length,
    },
  ];

  return (
    <div
      data-tour="housekeeping-summary"
      className={cn(
        "grid gap-4 sm:grid-cols-2",
        moneyVisible ? "lg:grid-cols-4" : "lg:grid-cols-3",
      )}
    >
      {cards.map((card) => (
        <button
          key={card.key}
          type="button"
          aria-pressed={card.tab === active}
          onClick={() => onSelect(card.tab)}
          className="focus-visible:ring-ring rounded-xl text-left focus-visible:ring-2 focus-visible:outline-none"
        >
          <FigureCard
            label={card.label}
            icon={card.icon}
            value={card.value ?? <Skeleton className="h-8 w-12" />}
            className={cn(
              "h-full transition-shadow",
              card.warning && "border-warning/40 bg-warning/5",
              card.tab === active && "ring-primary/40 ring-2",
            )}
          />
        </button>
      ))}
    </div>
  );
}
