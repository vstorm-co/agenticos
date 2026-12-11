"use client";

import { useId, useState, useSyncExternalStore, type ReactNode } from "react";
import Link from "next/link";
import { X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui";
import { useHousekeepingSummary } from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { ROUTES } from "@/lib/constants";
import type { HousekeepingResourceType } from "@/lib/housekeeping-api";
import { HousekeepingHint, useHousekeepingHint } from "./housekeeping-hint";
import { HousekeepingNotice, ReviewButton } from "./housekeeping-notice";

/**
 * Dismissals live in this browser, keyed by organization and list, and hold when
 * the newest suggestion on the list was first raised: only a suggestion first
 * raised after it brings the banner back, not one resolved since. The one-time
 * hint is the member's own and is kept on the server, see `HousekeepingHint`.
 * Storage that throws (blocked site data, a private window) reads as nothing
 * stored, and a dismissal there lasts until the page is left.
 */
const listeners = new Set<() => void>();

/** Whether a dismissal made at the newest suggestion `dismissed` still covers `newest`. */
function heldBack(dismissed: string | null, newest: string): boolean {
  return dismissed !== null && Date.parse(newest) <= Date.parse(dismissed);
}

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

/** What each list calls the resources waiting for review. */
const SUMMARY = {
  routines: "toReview",
  knowledge: "basesToReview",
  agents: "agentsToReview",
  models: "modelsToReview",
  skills: "skillsToReview",
  mcp: "serversToReview",
  channels: "botsToReview",
  "api-keys": "keysToReview",
  secrets: "secretsToReview",
  evals: "suitesToReview",
  workflows: "workflowsToReview",
} as const;

/**
 * The lists that hold two kinds of resource, and what each kind is counted as: the
 * banner names both counts ("3 skills and 1 fork") rather than one count of either.
 */
const SPLIT: Partial<
  Record<
    keyof typeof SUMMARY,
    [[HousekeepingResourceType, string], [HousekeepingResourceType, string]]
  >
> = {
  skills: [
    ["skill", "skills"],
    ["skill_fork", "forks"],
  ],
};

/** The values a split list's message selects on: each kind's count and which are present. */
function splitValues(
  list: keyof typeof SUMMARY,
  counted: (type: HousekeepingResourceType) => number,
): Record<string, string | number> {
  const split = SPLIT[list];
  if (!split) return {};
  const [[firstType, first], [secondType, second]] = split;
  const firstCount = counted(firstType);
  const secondCount = counted(secondType);
  let shape = "first";
  if (firstCount === 0) shape = "second";
  else if (secondCount > 0) shape = "both";
  return { shape, [first]: firstCount, [second]: secondCount };
}

type HousekeepingBannerProps = {
  /** Which list this banner sits on: its dismissal is kept apart from other lists'. */
  list: keyof typeof SUMMARY;
  resourceTypes: readonly HousekeepingResourceType[];
} & (
  | { onReview: () => void; children?: undefined }
  | {
      onReview?: undefined;
      /**
       * The resources themselves, each with its own review actions, for a list the page
       * has nowhere else to show: the banner holds them and offers no Review or dismiss,
       * which would only hide what the rows are there to settle. They stay without the
       * count while the summary is missing.
       */
      children: ReactNode;
    }
);

/**
 * How many of the list's resources wait for review, since when, and what they cost; with
 * `children`, those resources follow inside the same block.
 */
export function HousekeepingBanner({
  list,
  resourceTypes,
  onReview,
  children,
}: HousekeepingBannerProps) {
  const t = useTranslations("housekeeping.banner");
  const locale = useLocale();
  const money = useMoney();
  const orgId = useTenantId();
  const { data: summary } = useHousekeepingSummary();
  const dismissKey = `housekeeping.banner.${orgId}.${list}`;
  const dismissed = useStored(dismissKey);
  const hint = useHousekeepingHint();
  const [closed, setClosed] = useState<string | null>(null);
  const summaryId = useId();

  const items = (summary?.items ?? []).filter((item) => resourceTypes.includes(item.resource_type));
  const count = items.reduce((total, item) => total + item.count, 0);
  if (!summary || count === 0 || summary.as_of === null) {
    return children === undefined ? null : (
      <HousekeepingNotice data-tour={`${list}-review-banner`}>{children}</HousekeepingNotice>
    );
  }
  const newest = items
    .map((item) => item.newest_since)
    .reduce((latest, value) => (value > latest ? value : latest));
  if (onReview !== undefined && (heldBack(dismissed, newest) || heldBack(closed, newest))) {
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
    <HousekeepingNotice
      {...(onReview === undefined
        ? { role: "region", "aria-labelledby": summaryId }
        : { role: "status" })}
      data-tour={`${list}-review-banner`}
      actions={
        onReview === undefined ? undefined : (
          <>
            <ReviewButton onClick={onReview}>{t("review")}</ReviewButton>
            <Button variant="ghost" size="sm" className="h-8" asChild>
              <Link href={ROUTES.HOUSEKEEPING}>{t("allSuggestions")}</Link>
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
          </>
        )
      }
    >
      <p id={summaryId}>
        {t(SUMMARY[list], {
          count,
          ...splitValues(list, (type) =>
            items
              .filter((item) => item.resource_type === type)
              .reduce((total, item) => total + item.count, 0),
          ),
          since: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(since)),
        })}
        {amount !== null && <> · {t("amount", { amount })}</>}
      </p>
      <HousekeepingHint />
      {children}
      {onReview === undefined && (
        <Link
          href={ROUTES.HOUSEKEEPING}
          className="text-primary mt-2 inline-block text-sm underline"
        >
          {t("allSuggestions")}
        </Link>
      )}
    </HousekeepingNotice>
  );
}
