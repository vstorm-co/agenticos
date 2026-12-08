"use client";

import { useState, useSyncExternalStore } from "react";
import { Broom, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui";
import { useHousekeepingSummary } from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import type { HousekeepingResourceType } from "@/lib/housekeeping-api";
import { HousekeepingHint, useHousekeepingHint } from "./housekeeping-hint";

/**
 * Dismissals live in this browser, keyed by organization and list, and hold when
 * the newest suggestion on the list was first raised: only a new suggestion moves
 * it, which brings the banner back. The one-time hint is the member's own and is
 * kept on the server, see `HousekeepingHint`. Storage that throws
 * (blocked site data, a private window) reads as nothing stored, and a dismissal
 * there lasts until the page is left.
 */
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    return;
  }
  for (const listener of listeners) listener();
}

function useStored(key: string): string | null {
  return useSyncExternalStore(
    subscribe,
    () => read(key),
    () => null,
  );
}

interface HousekeepingBannerProps {
  /** Which list this banner sits on: its dismissal is kept apart from other lists'. */
  list:
    | "routines"
    | "knowledge"
    | "agents"
    | "skills"
    | "mcp"
    | "channels"
    | "api-keys"
    | "secrets"
    | "evals";
  resourceTypes: readonly HousekeepingResourceType[];
  onReview: () => void;
}

/** How many of the list's resources wait for review, since when, and what they cost. */
export function HousekeepingBanner({ list, resourceTypes, onReview }: HousekeepingBannerProps) {
  const t = useTranslations("housekeeping.banner");
  const locale = useLocale();
  const money = useMoney();
  const orgId = useTenantId();
  const { data: summary } = useHousekeepingSummary();
  const dismissKey = `housekeeping.banner.${orgId}.${list}`;
  const dismissed = useStored(dismissKey);
  const hint = useHousekeepingHint();
  const [closed, setClosed] = useState<string | null>(null);

  const items = (summary?.items ?? []).filter((item) => resourceTypes.includes(item.resource_type));
  const count = items.reduce((total, item) => total + item.count, 0);
  if (!summary || count === 0 || summary.as_of === null) {
    return null;
  }
  const newest = items
    .map((item) => item.newest_since)
    .reduce((latest, value) => (value > latest ? value : latest));
  if (dismissed === newest || closed === newest) {
    return null;
  }
  const since = items
    .map((item) => item.oldest_since)
    .reduce((earliest, value) => (value < earliest ? value : earliest));
  const amounts = items.flatMap((item) =>
    item.estimated_monthly_usd === null ? [] : [Number(item.estimated_monthly_usd)],
  );
  const amount =
    summary.money_visible && amounts.length > 0
      ? money.format(String(amounts.reduce((total, value) => total + value, 0)), locale)
      : null;

  return (
    <div
      role="status"
      data-tour={`${list}-review-banner`}
      className="border-warning/40 bg-warning/5 flex flex-wrap items-start gap-3 rounded-xl border p-3 text-sm"
    >
      <Broom aria-hidden className="text-warning mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-1">
        <p>
          {t(
            list === "knowledge"
              ? "basesToReview"
              : list === "agents"
                ? "agentsToReview"
                : list === "skills"
                  ? "skillsToReview"
                  : list === "mcp"
                    ? "serversToReview"
                    : list === "channels"
                      ? "botsToReview"
                      : list === "api-keys"
                        ? "keysToReview"
                        : list === "secrets"
                          ? "secretsToReview"
                          : list === "evals"
                            ? "suitesToReview"
                            : "toReview",
            {
              count,
              since: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(
                new Date(since),
              ),
            },
          )}
          {amount !== null && <> · {t("amount", { amount })}</>}
        </p>
        <HousekeepingHint />
      </div>
      <Button variant="outline" size="sm" onClick={onReview}>
        {t("review")}
      </Button>
      <Button
        variant="ghost"
        size="icon"
        className="h-8 w-8"
        aria-label={t("dismiss")}
        onClick={() => {
          setClosed(newest);
          write(dismissKey, newest);
          if (hint.visible) hint.dismiss();
        }}
      >
        <X className="h-4 w-4" />
      </Button>
    </div>
  );
}
