"use client";

import { useState } from "react";
import Link from "next/link";
import { Broom } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { FindingBadge, HousekeepingHint, ReviewButton } from "@/components/housekeeping";
import { useMoney } from "@/components/providers/currency-provider";
import { usePermissions } from "@/hooks";
import {
  useHousekeepingFindings,
  useHousekeepingSummary,
  useHousekeepingWeekly,
  useRecentOwnHistory,
} from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { Perm } from "@/types/permissions";
import { WidgetFrame } from "../widget-frame";
import { WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { MeasureSwitch, TypeBars, WeeklyTrend, type Measure } from "./housekeeping-charts";
import { TYPES, resourceHref, topFindings } from "./housekeeping-links";
import { ReviewAllDialog } from "./housekeeping-review-dialog";
import { HousekeepingRowActions } from "./housekeeping-row-actions";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { DashboardWidgetProps } from "./types";

/** How many suggestions the card lists when it has the height for them. */
const SHOWN = 3;

/**
 * What the caller could clean up: how many resources wait for review and what
 * that would save, by type and over the last eight weeks, with every
 * suggestion one button away. It takes no space on the page when there is
 * nothing to review, and says so when the organization has housekeeping off.
 * Its empty state links to the caller's history.
 *
 * The Me tab's own card (`options.personal`) also takes no space while housekeeping is
 * off, and stays in view with nothing to review while the caller's own history has
 * something from the last week.
 */
export function HousekeepingWidget({ title, hint, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const locale = useLocale();
  const money = useMoney();
  const summary = useHousekeepingSummary();
  const weekly = useHousekeepingWeekly();
  const suggestions = useHousekeepingFindings(TYPES);
  const [measure, setMeasure] = useState<Measure>("count");
  const [reviewing, setReviewing] = useState<"suggestions" | "history" | null>(null);
  const personal = options?.personal === true;
  const history = useRecentOwnHistory(personal);

  const items = summary.data?.items ?? [];
  const count = items.reduce((total, item) => total + item.count, 0);
  const off = summary.data?.enabled === false;
  const empty =
    summary.isLoading ||
    (!summary.error &&
      summary.data !== undefined &&
      (off ? personal : count === 0 && !(personal && history.recent)));
  const moneyVisible = summary.data?.money_visible === true;
  const amounts = items.flatMap((item) =>
    item.estimated_monthly_usd === null ? [] : [Number(item.estimated_monthly_usd)],
  );
  const amount =
    moneyVisible && amounts.length > 0
      ? money.format(String(amounts.reduce((total, value) => total + value, 0)), locale)
      : null;
  const shown: Measure = moneyVisible ? measure : "count";

  return (
    <div className="h-full" data-widget-empty={empty || undefined}>
      <WidgetFrame title={title} hint={hint} options={options}>
        {summary.isLoading ? (
          <WidgetSkeleton />
        ) : summary.error ? (
          <WidgetErrorBody onRetry={() => void summary.refetch()} />
        ) : off ? (
          !personal && <SwitchedOff />
        ) : count === 0 ? (
          <p className="text-muted-foreground flex flex-wrap items-center gap-2 py-4 text-sm">
            <Broom aria-hidden className="h-4 w-4" />
            {t("empty")}
            <button
              type="button"
              className="text-primary underline"
              onClick={() => setReviewing("history")}
            >
              {t("reviewAll.tabs.history")}
            </button>
          </p>
        ) : (
          // Sized as a container so the short list below can ask whether the
          // card has the height left for it.
          <div className="[container-type:size] flex min-h-0 flex-1 flex-col gap-4 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-medium">
                {t("toReview", { count })}
                {amount !== null && <> · {t("amount", { amount })}</>}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                {moneyVisible && <MeasureSwitch measure={measure} onChange={setMeasure} />}
                <ReviewButton
                  disabled={suggestions.error !== null}
                  onClick={() => setReviewing("suggestions")}
                >
                  {t("reviewAll.open")}
                </ReviewButton>
              </div>
            </div>
            <HousekeepingHint />
            <div className="grid gap-6 @2xl/widget:flex-1 @2xl/widget:grid-cols-2">
              <TypeBars items={items} measure={shown} />
              {weekly.error ? (
                <WidgetErrorBody onRetry={() => void weekly.refetch()} />
              ) : (
                <WeeklyTrend weeks={weekly.data?.weeks ?? []} measure={shown} />
              )}
            </div>
            {suggestions.error ? (
              <WidgetErrorBody onRetry={suggestions.refetch} />
            ) : (
              <TopThree findings={suggestions.findings} />
            )}
          </div>
        )}
        <ReviewAllDialog
          open={reviewing !== null}
          // Only ever asks to close: the dialog is opened from the card, not from a trigger.
          onOpenChange={() => setReviewing(null)}
          findings={suggestions.findings}
          moneyVisible={moneyVisible}
          tab={reviewing ?? "suggestions"}
        />
      </WidgetFrame>
    </div>
  );
}

/** The three worth acting on first, drawn only when the card is tall enough to hold them. */
function TopThree({ findings }: { findings: HousekeepingFinding[] }) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const orgId = useTenantId();
  return (
    <section className="hidden flex-col gap-1 [@container(min-height:30rem)]:flex">
      <h4 className="text-muted-foreground text-xs font-medium">{t("first")}</h4>
      <ul className="divide-border divide-y">
        {topFindings(findings, SHOWN).map((finding) => (
          <li key={finding.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span className="flex min-w-0 items-center gap-2">
              <Link href={resourceHref(finding, orgId)} className="truncate font-medium">
                {finding.resource_name || t("unnamed")}
              </Link>
              <FindingBadge finding={finding} />
            </span>
            <HousekeepingRowActions
              finding={finding}
              open={{ key: "open", label: t("open"), href: resourceHref(finding, orgId) }}
            />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Everyone is told housekeeping is off; only who may switch it on is pointed to the setting. */
function SwitchedOff() {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const { can } = usePermissions();
  const tenant = useTenantId();
  return (
    <p className="text-muted-foreground flex flex-wrap items-center gap-2 py-4 text-sm">
      <Broom aria-hidden className="h-4 w-4" />
      {t("off")}
      {can(Perm.orgSettings) && tenant && (
        <Link href={`/orgs/${tenant}/members?tab=governance`} className="text-primary underline">
          {t("switchOn")}
        </Link>
      )}
    </p>
  );
}
