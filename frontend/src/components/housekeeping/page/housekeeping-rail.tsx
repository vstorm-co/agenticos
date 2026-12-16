"use client";

import { createElement, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";

import {
  MeasureSwitch,
  TypeBars,
  type Measure,
} from "@/components/dashboard/widgets/housekeeping-charts";
import { useMoney } from "@/components/providers/currency-provider";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAllFindings, useComingUp, useHiddenAndKept } from "@/hooks/use-housekeeping-findings";
import type { HousekeepingSummary, PlannedPause } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { PlannedActionMenu } from "../planned-pause";
import { useResourceIdentity } from "./resource-identity";
import {
  RAIL_TYPES,
  SECTION_OF,
  TYPE_ICONS,
  dueThisWeek,
  resourceRows,
  sectionItems,
} from "./sections";

/** Shown from the rail's own column up; below it the rail is a strip of three cards. */
const WIDE = "hidden @[62rem]/hk:flex";
const NARROW = "@[62rem]/hk:hidden";

const DOT = {
  teal: "bg-[var(--series-2)]",
  indigo: "bg-[var(--series-1)]",
  amber: "bg-[var(--series-3)]",
  violet: "bg-[var(--series-5)]",
} as const;

/**
 * The Housekeeping page's right-hand rail, the same on every tab: what reviewing would
 * save, by type, with each type a filter on To review; what housekeeping does this
 * week; and what the reader set aside. Below the page's breakpoint it becomes a strip
 * of three short cards above the list.
 */
export function HousekeepingRail({
  summary,
  measure,
  onMeasure,
  type,
  onType,
  onShowDue,
  onOpenHidden,
}: {
  summary: HousekeepingSummary;
  measure: Measure;
  onMeasure: (measure: Measure) => void;
  /** The type the list is filtered to, as `?type=` holds it. */
  type: string | null;
  onType: (type: string | null) => void;
  onShowDue: () => void;
  onOpenHidden: () => void;
}) {
  return (
    <aside
      data-tour="housekeeping-summary"
      className="order-first grid gap-3 sm:grid-cols-3 @[62rem]/hk:sticky @[62rem]/hk:top-4 @[62rem]/hk:order-none @[62rem]/hk:grid-cols-1"
    >
      <CouldSave
        summary={summary}
        measure={summary.money_visible ? measure : "count"}
        onMeasure={onMeasure}
        type={type}
        onType={onType}
      />
      <ThisWeek onShowDue={onShowDue} />
      <SetAside onOpen={onOpenHidden} />
    </aside>
  );
}

function RailCard({
  tone,
  label,
  action,
  children,
}: {
  tone: keyof typeof DOT;
  label: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Card data-rail-card className="gap-3 p-4">
      <div className="flex min-h-7 items-center gap-2 text-sm">
        <span aria-hidden className={cn("size-2 shrink-0 rounded-full", DOT[tone])} />
        <h2 className="text-muted-foreground min-w-0 flex-1 truncate font-normal">{label}</h2>
        {action}
      </div>
      {children}
    </Card>
  );
}

function LinkButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="text-foreground shrink-0 text-sm font-medium underline underline-offset-2"
    >
      {children}
    </button>
  );
}

/** What reviewing would save a month, or for a reader who may not see spending, how many. */
function CouldSave({
  summary,
  measure,
  onMeasure,
  type,
  onType,
}: {
  summary: HousekeepingSummary;
  measure: Measure;
  onMeasure: (measure: Measure) => void;
  type: string | null;
  onType: (type: string | null) => void;
}) {
  const t = useTranslations("housekeeping.page");
  const locale = useLocale();
  const money = useMoney();
  const findings = useAllFindings();
  const items = summary.items;
  const count = items.reduce((total, item) => total + item.count, 0);
  const saving = items.reduce((total, item) => total + Number(item.estimated_monthly_usd ?? 0), 0);
  const priced = new Set(
    (findings.data ?? [])
      .filter((finding) => finding.snoozed_until === null && finding.estimated_monthly_usd !== null)
      .map((finding) => `${finding.resource_type}:${finding.resource_id}`),
  ).size;
  const moneyVisible = summary.money_visible;
  return (
    <RailCard
      tone={moneyVisible ? "teal" : "indigo"}
      label={t(moneyVisible ? "rail.couldSave" : "rail.toReview")}
      action={
        moneyVisible && (
          <span className={WIDE}>
            <MeasureSwitch measure={measure} onChange={onMeasure} />
          </span>
        )
      }
    >
      <div>
        <p className="flex items-baseline gap-1.5">
          <span className="text-[28px] leading-none font-semibold tabular-nums">
            {moneyVisible ? money.format(String(saving), locale) : count.toLocaleString(locale)}
          </span>
          {moneyVisible && (
            <span className="text-muted-foreground text-sm">{t("rail.aMonth")}</span>
          )}
        </p>
        {moneyVisible && (
          <p className="text-muted-foreground mt-1.5 text-xs">
            {t("rail.suggestionsPriced", { count, priced })}
          </p>
        )}
      </div>
      {items.length > 0 && (
        <div className={cn(WIDE, "flex-col")}>
          <TypeBars
            items={sectionItems(items)}
            measure={measure}
            named={RAIL_TYPES}
            heading={false}
            selected={type}
            onSelect={(key) => onType(key === type ? null : key)}
            labelOf={(item) => t(`sections.${SECTION_OF[item.resource_type].key}`)}
            iconOf={(item) =>
              createElement(TYPE_ICONS[item.resource_type], {
                className: "text-muted-foreground size-4",
              })
            }
          />
        </div>
      )}
    </RailCard>
  );
}

/** What housekeeping pauses or revokes in the next seven days, by day. */
function ThisWeek({ onShowDue }: { onShowDue: () => void }) {
  const t = useTranslations("housekeeping.page");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { thisWeek, isLoading, error, refetch } = useComingUp();
  const findings = useAllFindings();
  const listed = new Set(
    resourceRows((findings.data ?? []).filter((finding) => finding.snoozed_until === null))
      .filter((row) => dueThisWeek(row))
      .map((row) => `${row.primary.resource_type}:${row.primary.resource_id}`),
  );
  const inList = (action: PlannedPause) =>
    listed.has(`${action.resource_type}:${action.resource_id}`);
  const listedCount = thisWeek.filter(inList).length;
  const day = new Intl.DateTimeFormat(locale, { weekday: "short", month: "short", day: "numeric" });
  const days = new Map<string, PlannedPause[]>();
  for (const action of thisWeek) {
    const key = day.format(new Date(action.due_at));
    days.set(key, [...(days.get(key) ?? []), action]);
  }
  const first = thisWeek[0];
  return (
    <RailCard
      tone="amber"
      label={
        thisWeek.length === 0
          ? t("rail.thisWeek")
          : findings.data === undefined || listedCount === thisWeek.length
            ? t("rail.plannedCount", { count: thisWeek.length })
            : t("rail.plannedListed", { count: thisWeek.length, listed: listedCount })
      }
      action={
        thisWeek.length > 0 && <LinkButton onClick={onShowDue}>{t("rail.showInList")}</LinkButton>
      }
    >
      {isLoading ? (
        <Skeleton className="h-10 w-full" />
      ) : error ? (
        <p className="text-muted-foreground text-xs">
          {t("rail.weekFailed")}{" "}
          <button type="button" className="text-primary underline" onClick={() => void refetch()}>
            {tc("retry")}
          </button>
        </p>
      ) : first === undefined ? (
        <p className="text-muted-foreground text-xs">{t("rail.nothingPlanned")}</p>
      ) : (
        <>
          <p className={cn(NARROW, "text-muted-foreground text-xs")}>
            {t("rail.firstDue", {
              kind: first.kind ?? "pause",
              name: first.resource_name || t("review.unnamed"),
              date: day.format(new Date(first.due_at)),
            })}
          </p>
          <div className={cn(WIDE, "flex-col gap-3")}>
            {[...days].map(([label, actions]) => (
              <section key={label} aria-label={label} className="flex flex-col gap-1.5">
                <h3 className="text-xs font-semibold text-[var(--series-3)]">{label}</h3>
                <ul className="flex flex-col gap-1.5">
                  {actions.map((action) => (
                    <WeekLine
                      key={action.id}
                      action={action}
                      listed={findings.data === undefined || inList(action)}
                    />
                  ))}
                </ul>
              </section>
            ))}
            <p className="text-muted-foreground border-t pt-2.5 text-xs">
              {t("rail.keepToCallOff")}
            </p>
          </div>
        </>
      )}
    </RailCard>
  );
}

/**
 * One action due this week. One the reader's list does not show - another member's key,
 * or something they set aside - says so, since Show in list cannot find it.
 */
function WeekLine({ action, listed }: { action: PlannedPause; listed: boolean }) {
  const t = useTranslations("housekeeping.page");
  const me = useAuthStore((state) => state.user?.id);
  const name = action.resource_name ?? "";
  const { mark } = useResourceIdentity({ ...action, resource_name: name }, { size: "sm" });
  const owner = action.owner;
  const theirs = action.kind === "revoke" && owner != null && owner.user_id !== me;
  return (
    <li className="flex items-center gap-2 text-sm">
      {mark}
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate">{name || t("review.unnamed")}</span>
        {!listed && (
          <span className="text-muted-foreground truncate text-xs">
            {theirs
              ? t("rail.othersKey", { name: owner.name?.split(" ")[0] ?? t("row.member") })
              : t("rail.notListed")}
          </span>
        )}
      </span>
      <PlannedActionMenu
        planned={action}
        label={t(action.kind === "revoke" ? "rail.revokes" : "rail.pauses")}
        personal={action.kind === "revoke" && action.owner != null && action.owner.user_id === me}
      />
    </li>
  );
}

/** What the reader snoozed, chose never to hear about, or kept, with the tab listing them. */
function SetAside({ onOpen }: { onOpen: () => void }) {
  const t = useTranslations("housekeeping.page");
  const locale = useLocale();
  const { snoozed, muted, kept, isLoading, error } = useHiddenAndKept();
  const counts = [
    { key: "snoozed", label: t("hidden.filter.snoozed"), count: snoozed.length },
    { key: "muted", label: t("hidden.filter.muted"), count: muted.length },
    { key: "kept", label: t("hidden.filter.kept"), count: kept.length },
  ];
  const total = counts.reduce((sum, each) => sum + each.count, 0);
  return (
    <RailCard
      tone="violet"
      label={t("rail.setAside")}
      action={<LinkButton onClick={onOpen}>{t("rail.open")}</LinkButton>}
    >
      {isLoading ? (
        <Skeleton className="h-10 w-full" />
      ) : error ? (
        <p className="text-muted-foreground text-xs">{t("hidden.loadFailed")}</p>
      ) : total === 0 ? (
        <p className="text-muted-foreground text-xs">{t("rail.nothingSetAside")}</p>
      ) : (
        <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1.5 text-sm">
          {counts.map((each) => (
            <div key={each.key} className="contents">
              <dt>{each.label}</dt>
              <dd className="text-right tabular-nums">{each.count.toLocaleString(locale)}</dd>
            </div>
          ))}
        </dl>
      )}
    </RailCard>
  );
}
