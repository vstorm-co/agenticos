"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { hasPartialMonthSpend } from "@/lib/spend-series";
import type { CostSummary } from "@/types/runs";

/** Below this a difference is the arithmetic's, not money. */
const LEAST_USD = 0.000001;

/**
 * How much of the bill above a table is in none of its rows, or nothing when they hold it all.
 *
 * A table that adds up to less than the bill and does not say so reads as a mistake in one
 * of the two. `sentence` names what such money paid for, which differs by what a row is.
 */
export function SpendInNoRow({
  spend,
  listed,
  sentence,
}: {
  spend: CostSummary;
  /** What the rows add up to, in USD. */
  listed: number;
  sentence: "spentOnNobodyListed" | "spentOnNobodyListedInGroup" | "spentInNoRow";
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const { format } = useMoney();
  const missing = Number(spend.window_cost_usd ?? 0) - listed;
  if (missing < LEAST_USD) return null;
  return (
    <p className="text-muted-foreground px-5 text-xs">
      {t(sentence, {
        amount: `${hasPartialMonthSpend(spend) ? "≈ " : ""}${format(missing, locale)}`,
      })}
    </p>
  );
}
