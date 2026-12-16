"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Broom, EyeOff, History, ListChecks, SlidersHorizontal } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { foldTypes, type Measure } from "@/components/dashboard/widgets/housekeeping-charts";
import { HousekeepingHistoryList } from "@/components/housekeeping";
import { ErrorState, LoadingState } from "@/components/states";
import { TabCount } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useOrganizations, usePermissions } from "@/hooks";
import {
  useAllFindings,
  useHiddenAndKept,
  useHousekeepingSummary,
} from "@/hooks/use-housekeeping-findings";
import { useUrlOverlay, useUrlState } from "@/hooks/use-url-state";
import { HOUSEKEEPING_RULES_ANCHOR, ROUTES } from "@/lib/constants";
import type { HousekeepingSummary } from "@/lib/housekeeping-api";
import { cn, formatDateTime } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import { HousekeepingNotice } from "../housekeeping-notice";
import { DetailPanel } from "./detail-panel";
import { HiddenTab } from "./hidden-tab";
import { HousekeepingRail } from "./housekeeping-rail";
import { ReviewTab, useReviewFilters, type ReviewFilters } from "./review-tab";
import { RAIL_TYPES, SECTION_OF, resourceRows, sectionItems } from "./sections";
import {
  COMING_UP_TAB,
  itemRef,
  parseItemRef,
  parsePageTab,
  type ItemRef,
  type PageTab,
} from "./tabs";

/**
 * Monitoring → Housekeeping: everything unused across the organization that the
 * caller may act on, what they set aside and what was done, beside a rail with what
 * it would save, what housekeeping does this week and what is set aside. The tab is
 * kept in `?tab=`, To review leaving it out; To review's filters are in the URL too,
 * so the rail's bars and its Show in list drive the list.
 */
export function HousekeepingPage() {
  const t = useTranslations("housekeeping.page");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { activeOrg } = useOrganizations();
  const { can } = usePermissions();
  const summary = useHousekeepingSummary();
  const filters = useReviewFilters();
  const [tabParam, changeTab] = useUrlState("tab");
  const [measure, setMeasure] = useState<Measure>("amount");
  const tab = parsePageTab(tabParam);
  const select = (next: PageTab) => changeTab(next === "review" ? null : next);
  const { setDue } = filters;
  useEffect(() => {
    if (tabParam !== COMING_UP_TAB) return;
    changeTab(null);
    setDue("week");
  }, [tabParam, changeTab, setDue]);
  const asOf = summary.data?.as_of ?? null;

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
        actions={
          can(Perm.orgSettings) &&
          activeOrg && (
            <Button variant="outline" asChild>
              <Link
                href={`${ROUTES.ORG_MEMBERS(activeOrg.id)}?tab=governance#${HOUSEKEEPING_RULES_ANCHOR}`}
              >
                <SlidersHorizontal aria-hidden className="size-4" />
                {t("header.rules")}
              </Link>
            </Button>
          )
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
        <Body
          summary={summary.data}
          tab={tab}
          onTab={select}
          filters={filters}
          measure={summary.data.money_visible ? measure : "count"}
          onMeasure={setMeasure}
          own={!can(Perm.orgSettings)}
        />
      )}
    </div>
  );
}

/** The tabs, with what each holds, beside the rail that stays the same on every tab. */
function Body({
  summary,
  tab,
  onTab,
  filters,
  measure,
  onMeasure,
  own,
}: {
  summary: HousekeepingSummary;
  tab: PageTab;
  onTab: (tab: PageTab) => void;
  filters: ReviewFilters;
  measure: Measure;
  onMeasure: (measure: Measure) => void;
  own: boolean;
}) {
  const t = useTranslations("housekeeping.page");
  const counts = useTabCounts();
  const [resourceParam, setResource] = useUrlState("resource");
  const list = useRef<HTMLDivElement>(null);
  const panel = usePanel(tab, list);
  const otherTypes = foldTypes(sectionItems(summary.items), measure, RAIL_TYPES).rest.flatMap(
    (item) => SECTION_OF[item.resource_type].types,
  );
  const tabs = [
    { value: "review", icon: ListChecks, label: t("tabs.review"), count: counts.review },
    { value: "hidden", icon: EyeOff, label: t("tabs.hidden"), count: counts.hidden },
    { value: "history", icon: History, label: t("tabs.history"), count: null },
  ] as const;
  return (
    <>
      {!summary.enabled && <SwitchedOff />}
      <Tabs value={tab} onValueChange={(next) => onTab(parsePageTab(next))}>
        <TabsList data-tour="housekeeping-tabs">
          {tabs.map(({ value, icon: Icon, label, count }) => (
            <TabsTrigger key={value} value={value}>
              <Icon className="size-4 shrink-0" aria-hidden />
              {label}
              {count !== null && <TabCount>{count}</TabCount>}
            </TabsTrigger>
          ))}
        </TabsList>
        <div className="@container/hk mt-4">
          <div
            className={cn(
              "grid items-start gap-6",
              panel.open === null
                ? "@[62rem]/hk:grid-cols-[minmax(0,1fr)_19.5rem]"
                : "@[62rem]/hk:grid-cols-[minmax(0,1fr)_auto]",
            )}
          >
            <div
              ref={list}
              className={cn("min-w-0", panel.open !== null && "hidden @[62rem]/hk:block")}
            >
              <TabsContent value="review">
                <ReviewTab
                  filters={filters}
                  moneyVisible={summary.money_visible}
                  otherTypes={otherTypes}
                  selected={panel.selected}
                  onOpen={panel.onOpen}
                  onOrder={panel.onOrder}
                />
              </TabsContent>
              <TabsContent value="hidden">
                <HiddenTab
                  selected={panel.selected}
                  onOpen={panel.onOpen}
                  onOrder={panel.onOrder}
                />
              </TabsContent>
              <TabsContent value="history">
                <HousekeepingHistoryList
                  own={own}
                  resource={parseItemRef(resourceParam)}
                  onClearResource={() => setResource(null)}
                  onOpen={panel.onOpen}
                />
              </TabsContent>
            </div>
            {panel.open !== null ? (
              <DetailPanel
                item={panel.open}
                position={panel.position}
                prev={panel.prev}
                next={panel.next}
                onStep={panel.onStep}
                onClose={panel.onClose}
                moneyVisible={summary.money_visible}
              />
            ) : (
              <HousekeepingRail
                summary={summary}
                measure={measure}
                onMeasure={onMeasure}
                type={filters.type}
                onType={(type) => {
                  filters.setType(type);
                  onTab("review");
                }}
                onShowDue={() => {
                  filters.setDue("week");
                  onTab("review");
                }}
                onOpenHidden={() => onTab("hidden")}
              />
            )}
          </div>
        </div>
      </Tabs>
    </>
  );
}

/**
 * The detail panel's state: the resource `?item=` names, the cards of the tab it was
 * opened from in their order, and where focus goes when it closes - the card of the
 * resource shown, the card that took its place, or the list's heading.
 *
 * The order is kept from the last time it held the open resource, so acting on it -
 * which takes its card off the list - leaves the arrows stepping on from where it was.
 */
function usePanel(tab: PageTab, list: React.RefObject<HTMLDivElement | null>) {
  const [param, overlay] = useUrlOverlay("item");
  const open = parseItemRef(param);
  const selected = open && itemRef(open.type, open.id);
  const [order, setOrder] = useState<{ tab: PageTab; refs: string[]; title: string }>({
    tab,
    refs: [],
    title: "",
  });
  const [held, setHeld] = useState(order);
  const current = order.tab === tab ? order : null;
  if (current !== null && selected !== null && current.refs.includes(selected) && held !== current)
    setHeld(current);
  const steps = current?.refs.includes(selected ?? "") ? current : held.tab === tab ? held : null;
  const index = steps && selected ? steps.refs.indexOf(selected) : -1;
  const at = (offset: number) =>
    index < 0 ? null : parseItemRef(steps!.refs[index + offset] ?? null);
  const onOrder = (refs: string[], title: string) =>
    setOrder((last) =>
      last.tab === tab && last.title === title && last.refs.join() === refs.join()
        ? last
        : { tab, refs, title },
    );
  const reveal = (ref: string) =>
    list.current
      ?.querySelector<HTMLElement>(`[data-hk-item="${ref}"]`)
      ?.scrollIntoView({ block: "nearest" });
  return {
    open,
    selected,
    position:
      tab === "history"
        ? undefined
        : index < 0
          ? null
          : { index, total: steps!.refs.length, title: steps!.title },
    prev: at(-1),
    next: at(1),
    onOrder,
    onOpen: (ref: ItemRef) => overlay.open(itemRef(ref.type, ref.id)),
    onStep: (ref: ItemRef) => {
      const key = itemRef(ref.type, ref.id);
      overlay.replace(key);
      reveal(key);
    },
    onClose: () => {
      const shown = selected;
      const around =
        index < 0
          ? []
          : [...steps!.refs.slice(index + 1), ...steps!.refs.slice(0, index).reverse()];
      const fallback = around.find((ref) => current?.refs.includes(ref)) ?? null;
      overlay.close();
      requestAnimationFrame(() => {
        const root = list.current;
        const card =
          (shown && root?.querySelector<HTMLElement>(`[data-hk-item="${shown}"]`)) ||
          (fallback && root?.querySelector<HTMLElement>(`[data-hk-item="${fallback}"]`));
        (card || root?.querySelector<HTMLElement>("h2"))?.focus();
      });
    },
  };
}

/**
 * The tabs' pills: To review's cards, one per resource, and everything set aside;
 * none while a read is pending or failed.
 */
function useTabCounts(): { review: number | null; hidden: number | null } {
  const findings = useAllFindings();
  const { snoozed, muted, kept, isLoading, error } = useHiddenAndKept();
  const open = findings.data?.filter((finding) => finding.snoozed_until === null);
  return {
    review: open === undefined ? null : resourceRows(open).length,
    hidden: isLoading || error !== null ? null : snoozed.length + muted.length + kept.length,
  };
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
