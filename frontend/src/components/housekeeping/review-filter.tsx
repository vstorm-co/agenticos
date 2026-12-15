"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { useHousekeepingSummary } from "@/hooks/use-housekeeping-findings";
import type { HousekeepingResourceType } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { HIDDEN } from "./hidden-by-you";

/** The value every list's To review view takes, in its URL and in this control. */
export const REVIEW = "review";

export interface ReviewFilterOption {
  value: string;
  label: ReactNode;
}

interface ReviewFilterProps {
  value: string;
  onValueChange: (value: string) => void;
  /** The list's own views, its "all" first; To review is added after them. */
  options: readonly ReviewFilterOption[];
  /** The types the list reviews, whose count To review shows, as the banner counts them. */
  resourceTypes: readonly HousekeepingResourceType[];
  "aria-label": string;
  /** Offers Hidden by you after To review, for a list that renders `HiddenByYou` on it. */
  hidden?: boolean;
  "data-tour"?: string;
  className?: string;
}

/**
 * The one To review control of every list that housekeeping reviews: a select in
 * the list's toolbar with the list's own views and To review last, worded and
 * sized the same everywhere. To review names how many the list holds to review,
 * from the same per-person count as the banner above it.
 */
export function ReviewFilter({
  value,
  onValueChange,
  options,
  resourceTypes,
  "aria-label": label,
  hidden = false,
  "data-tour": tour,
  className,
}: ReviewFilterProps) {
  const t = useTranslations("housekeeping.filter");
  const { data: summary } = useHousekeepingSummary();
  const count = (summary?.items ?? [])
    .filter((item) => resourceTypes.includes(item.resource_type))
    .reduce((total, item) => total + item.count, 0);
  return (
    <Select value={value} onValueChange={onValueChange}>
      <SelectTrigger
        size="sm"
        className={cn("touch:min-h-11 w-44", className)}
        aria-label={label}
        data-slot="review-filter"
        data-tour={tour}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
        <SelectItem value={REVIEW}>
          {count > 0 ? t("toReviewCount", { count }) : t("toReview")}
        </SelectItem>
        {hidden && <SelectItem value={HIDDEN}>{t("hidden")}</SelectItem>}
      </SelectContent>
    </Select>
  );
}
