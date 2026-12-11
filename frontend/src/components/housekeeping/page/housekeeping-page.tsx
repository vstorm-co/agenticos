"use client";

import Link from "next/link";
import { Broom, CalendarClock, EyeOff, History, ListChecks } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { HousekeepingHistoryList } from "@/components/housekeeping";
import { ErrorState, LoadingState } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useOrganizations, usePermissions } from "@/hooks";
import { useHousekeepingSummary } from "@/hooks/use-housekeeping-findings";
import { useUrlState } from "@/hooks/use-url-state";
import { ROUTES } from "@/lib/constants";
import { formatDateTime } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import { HousekeepingNotice } from "../housekeeping-notice";
import { ComingUpTab } from "./coming-up-tab";
import { HiddenTab } from "./hidden-tab";
import { ReviewTab } from "./review-tab";
import { SummaryCards } from "./summary-cards";
import { parsePageTab, type PageTab } from "./tabs";

/**
 * Monitoring → Housekeeping: everything unused across the organization that the
 * caller may act on, what housekeeping will do next, what they set aside and what
 * was done. The tab is kept in `?tab=`, To review leaving it out.
 */
export function HousekeepingPage() {
  const t = useTranslations("housekeeping.page");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { activeOrg } = useOrganizations();
  const { can } = usePermissions();
  const summary = useHousekeepingSummary();
  const [tabParam, changeTab] = useUrlState("tab");
  const tab = parsePageTab(tabParam);
  const select = (next: PageTab) => changeTab(next === "review" ? null : next);
  const asOf = summary.data?.as_of ?? null;
  const tabs = [
    { value: "review", icon: ListChecks, label: t("tabs.review") },
    { value: "coming-up", icon: CalendarClock, label: t("tabs.comingUp") },
    { value: "hidden", icon: EyeOff, label: t("tabs.hidden") },
    { value: "history", icon: History, label: t("tabs.history") },
  ] as const;

  return (
    <div className="flex w-full flex-1 flex-col gap-6">
      <PageHeader
        title={t("title")}
        descriptionMode="summary"
        description={
          <>
            {t("subtitle", { organization: activeOrg?.name ?? "" })}
            {asOf !== null && <> · {t("asOf", { date: formatDateTime(asOf, locale) })}</>}
          </>
        }
      />
      {summary.error ? (
        <ErrorState
          description={t("loadFailed")}
          cta={{ label: tc("retry"), onClick: () => void summary.refetch() }}
        />
      ) : summary.data === undefined ? (
        <LoadingState variant="pending" />
      ) : (
        <>
          {!summary.data.enabled && <SwitchedOff />}
          <SummaryCards summary={summary.data} active={tab} onSelect={select} />
          <Tabs value={tab} onValueChange={(next) => select(parsePageTab(next))}>
            <TabsList data-tour="housekeeping-tabs">
              {tabs.map(({ value, icon: Icon, label }) => (
                <TabsTrigger key={value} value={value}>
                  <Icon className="size-4 shrink-0" aria-hidden />
                  {label}
                </TabsTrigger>
              ))}
            </TabsList>
            <TabsContent value="review" className="mt-4">
              <ReviewTab
                moneyVisible={summary.data.money_visible}
                onSeeComingUp={() => select("coming-up")}
              />
            </TabsContent>
            <TabsContent value="coming-up" className="mt-4">
              <ComingUpTab />
            </TabsContent>
            <TabsContent value="hidden" className="mt-4">
              <HiddenTab />
            </TabsContent>
            <TabsContent value="history" className="mt-4">
              <HousekeepingHistoryList own={!can(Perm.orgSettings)} />
            </TabsContent>
          </Tabs>
        </>
      )}
    </div>
  );
}

/** Housekeeping is off: nothing is suggested or planned, and who may switch it on is shown where. */
function SwitchedOff() {
  const t = useTranslations("housekeeping.page");
  const { can } = usePermissions();
  const { activeOrg } = useOrganizations();
  return (
    <HousekeepingNotice
      tone="neutral"
      icon={Broom}
      title={t("off")}
      actions={
        can(Perm.orgSettings) &&
        activeOrg && (
          <Link
            href={`${ROUTES.ORG_MEMBERS(activeOrg.id)}?tab=governance`}
            className="text-primary underline"
          >
            {t("switchOn")}
          </Link>
        )
      }
    />
  );
}
