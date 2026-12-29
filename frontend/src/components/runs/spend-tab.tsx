"use client";

import { Meter } from "@/components/ui/meter";
import { PageToolbar } from "@/components/ui/page-toolbar";
import { useMoney } from "@/components/providers/currency-provider";

import type { ReactNode } from "react";

import { useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import Link from "next/link";
import { Activity, Coins, KeyRound } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { ErrorState } from "@/components/states";
import {
  Button,
  ChoiceGroup,
  DataTable,
  ListCard,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StepBars,
  type Column,
} from "@/components/ui";
import { AgentSpendCards } from "@/components/runs/agent-spend-cards";
import { CapMeter } from "@/components/runs/cap-meter";
import { CacheBustsCard } from "@/components/runs/cache-busts-card";
import { ExportMenu } from "@/components/runs/export-menu";
import { SpendSkeleton } from "@/components/runs/spend-skeleton";
import { SpendByPerson } from "@/components/runs/spend-by-person";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useOrganizations, usePermissions, useSpend } from "@/hooks";
import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { ROUTES } from "@/lib/constants";
import { formatDate } from "@/lib/utils";
import { dailySpend, hasPartialMonthSpend } from "@/lib/spend-series";
import { Perm } from "@/types/permissions";
import type { CostByKey, CostByProvider, CostSummary } from "@/types/runs";

/** The four ways the same money is sliced, as one switch. */
const FACETS = [
  { id: "agent", labelKey: "byAgent" },
  { id: "provider", labelKey: "byProvider" },
  { id: "key", labelKey: "byKey" },
  { id: "person", labelKey: "byPerson" },
] as const;

type SpendFacet = (typeof FACETS)[number]["id"];

/**
 * What window these figures cover, in the terms it was asked for.
 *
 * This tab always sends an explicit `from`/`to` - the page's period control -
 * so `period_days` is always null here; the branch reads it anyway because the
 * label describes the *response*, and a cached answer from the days shape must
 * not be captioned as a range it is not.
 */
function windowLabel(
  spend: CostSummary | undefined,
  t: ReturnType<typeof useTranslations<"pages.runs">>,
  locale: string,
): string {
  if (spend?.period_days != null) return t("lastDays", { days: spend.period_days });
  const from = formatDate(spend?.from_date, locale);
  // Null means "up to now", which is a word rather than a date - and rendering
  // it through `formatDate` would put a bare dash where the end of the window
  // should be.
  return spend?.to_date == null
    ? t("fromDateToNow", { from })
    : t("fromDateToDate", { from, to: formatDate(spend.to_date, locale) });
}

/** A right-aligned money cell. */
function CostCell({ cost }: { cost: string }) {
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  return <span className="font-mono text-xs tabular-nums">{formatMoney(cost, locale)}</span>;
}

/**
 * Where the money went, asked four ways - one table, one switch.
 *
 * They are four different questions, not one answer sliced for presentation:
 * which agent is expensive, which vendor is being paid, which key is being
 * spent through, and who is spending. An invoice arrives from a vendor, a
 * leaked key is found by what was spent through it - so each facet keeps its
 * own subject column, and a row whose subject no longer exists (a vendor from
 * before it was recorded, a key since deleted, a deleted agent) is kept and
 * muted rather than dropped: the money was spent either way, and a breakdown
 * that silently stops adding up to the total is worse than one with an honest
 * "not recorded" line in it.
 *
 * The person facet is its own component: its rows come from
 * `/stats/usage?group_by=user` rather than `/spend`, with its own gate,
 * failure state and audience note.
 *
 * A failed request says so rather than reporting nothing spent. "Nothing spent
 * yet" for a 502 is the reassuring reading of the two, which is what makes it
 * the dangerous one on a page about money.
 */
/**
 * A row's part of the whole, as a track and a percentage.
 *
 * The question a breakdown is opened with is "who is most of it", and a column
 * of dollar figures makes the reader divide. Both, because the track alone
 * makes colour the message and the number alone is the division done for them
 * without the picture.
 */
function ShareCell({ cost, total }: { cost: string; total: number }) {
  const share = total > 0 ? Number(cost) / total : 0;
  return (
    <span className="flex items-center justify-end gap-2">
      <Meter className="w-20 max-sm:hidden" share={share} />
      <span className="text-muted-foreground w-10 text-right text-xs tabular-nums">
        {Math.round(share)}%
      </span>
    </span>
  );
}

function sumOf<T>(rows: readonly T[], value: (row: T) => number): number {
  return rows.reduce((sum, row) => sum + value(row), 0);
}

/** A share column for one breakdown, the total being that breakdown's own sum. */
function shareColumn<T extends { cost_usd: string }>(
  header: string,
  rows: readonly T[],
): Column<T> {
  const total = rows.reduce((sum, row) => sum + Number(row.cost_usd), 0);
  return {
    key: "share",
    hideBelow: "sm",
    header,
    align: "right",
    cell: (row) => <ShareCell cost={row.cost_usd} total={total} />,
  };
}

export function SpendTab({
  period,
  periodControl,
}: {
  period: Period;
  /**
   * The page's window, drawn first among this tab's own filters: it narrows
   * the same table they do, so it sits with them rather than in a band above.
   */
  periodControl?: ReactNode;
}) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { can } = usePermissions();
  // `GET /spend` carries `runs:view` like the run list, so a caller without it
  // is not asked for - the 403 would be drawn as a failure on a tab that never
  // had anything to show them.
  const canView = can(Perm.runsView);
  const { orgs, activeOrgId } = useOrganizations();
  const org = orgs.find((entry) => entry.id === activeOrgId);
  const [facet, setFacet] = useState<SpendFacet>("agent");
  const facetLabelId = useId();
  const range = { from: periodStart(period), to: periodEnd(period) };
  const { spend, isLoading, error, refetch } = useSpend(range, { enabled: canView });

  if (!canView) {
    return (
      <ListCard namedByPage fill empty title={t("spend")}>
        <ListCardEmpty
          icon={Activity}
          title={t("noAccessToRuns")}
          description={t("runsViewIsMissing")}
        />
      </ListCard>
    );
  }
  if (isLoading) return <SpendSkeleton />;
  // One guard for both absences: a failed request, and the body react-query
  // itself refuses (`undefined` data is an error there, so past this line the
  // answer exists - which is also what narrows the type for everything below).
  if (error || spend === undefined)
    return (
      <ErrorState
        title={t("spendCouldNotBeRead")}
        description={getErrorMessage(error, tErrors, t("theMoneyWasStill"))}
        cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
      />
    );

  const providerColumns: Column<CostByProvider>[] = [
    {
      key: "provider",
      kind: "text",
      value: (row) => row.provider,
      header: t("providerColumn"),
      className: "pl-6",
      cell: (row) =>
        row.provider === null ? (
          <span className="text-muted-foreground italic">{t("notRecorded")}</span>
        ) : (
          <span className="flex items-center gap-2">
            <ProviderIcon provider={row.provider} className="h-4 w-4" />
            {row.provider}
          </span>
        ),
    },
    {
      key: "runs",
      kind: "number",
      value: (row) => row.run_count,
      total: (all) => sumOf(all, (row) => row.run_count).toLocaleString(locale),
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (row) => <span className="font-mono text-xs tabular-nums">{row.run_count}</span>,
    },
    shareColumn<CostByProvider>(t("share"), spend.by_provider),
    {
      key: "cost",
      kind: "number",
      value: (row) => Number(row.cost_usd),
      total: (all) =>
        formatMoney(
          sumOf(all, (row) => Number(row.cost_usd)),
          locale,
        ),
      header: t("cost"),
      align: "right",
      className: "pr-6",
      cell: (row) => <CostCell cost={row.cost_usd} />,
    },
  ];

  const keyColumns: Column<CostByKey>[] = [
    {
      key: "key",
      kind: "text",
      value: (row) => row.label,
      header: t("keyColumn"),
      className: "pl-6",
      cell: (row) =>
        row.label === null ? (
          <span className="text-muted-foreground italic">{t("deletedKey")}</span>
        ) : (
          <span className="flex items-center gap-2">
            <KeyRound className="text-muted-foreground h-4 w-4" aria-hidden />
            {row.label}
          </span>
        ),
    },
    {
      key: "runs",
      kind: "number",
      value: (row) => row.run_count,
      total: (all) => sumOf(all, (row) => row.run_count).toLocaleString(locale),
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (row) => <span className="font-mono text-xs tabular-nums">{row.run_count}</span>,
    },
    shareColumn<CostByKey>(t("share"), spend.by_key),
    {
      key: "cost",
      kind: "number",
      value: (row) => Number(row.cost_usd),
      total: (all) =>
        formatMoney(
          sumOf(all, (row) => Number(row.cost_usd)),
          locale,
        ),
      header: t("cost"),
      align: "right",
      className: "pr-6",
      cell: (row) => <CostCell cost={row.cost_usd} />,
    },
  ];

  const approximate = hasPartialMonthSpend(spend);
  const agentTotal = spend.by_agent.reduce((sum, row) => sum + Number(row.cost_usd), 0);
  const runCount = spend.by_agent.reduce((sum, row) => sum + row.run_count, 0);
  const cap = org?.monthly_budget_usd == null ? null : Number(org.monthly_budget_usd);
  const month = formatMoney(spend.month_to_date_usd, locale);
  const monthLine =
    cap === null
      ? t("monthSoFar", { spent: month })
      : t("monthAgainstCap", { spent: month, cap: formatMoney(cap, locale) });

  return (
    <div className="space-y-4">
      <PageToolbar>
        <div className="flex items-center gap-2 max-md:px-(--card-pad) max-md:py-3">
          {periodControl}
          <ExportMenu
            permission={Perm.runsView}
            endpoint="/spend/export"
            kind="spend"
            rangeParams={{ from: "from", to: "to" }}
            range={range}
          />
        </div>
      </PageToolbar>

      {/* What the window cost, what the month has cost of what it may, and when the
          money went: a spike on one afternoon and a steady drip add up to the same sum. */}
      <section aria-label={t("spendWindow")} className="bg-card rounded-2xl border p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-3xl font-semibold tracking-tight tabular-nums">
              {`${approximate ? "≈ " : ""}${formatMoney(spend.window_cost_usd ?? agentTotal, locale)}`}
            </p>
            <p className="text-muted-foreground mt-1 text-sm">{windowLabel(spend, t, locale)}</p>
          </div>
          {org && can(Perm.orgSettings) && (
            <Button asChild variant="secondary">
              <Link href={ROUTES.ORG_SETTINGS(org.id)}>
                {t(cap === null ? "setBudget" : "changeBudget")}
              </Link>
            </Button>
          )}
        </div>
        <StepBars
          className="mt-5 h-32"
          label={t("spendOverTime")}
          bars={dailySpend(spend.by_day, spend.from_date, spend.to_date, new Date(), (day) =>
            day.toLocaleDateString(locale, { month: "short", day: "numeric", timeZone: "UTC" }),
          ).map((day) => ({
            key: day.label,
            value: day.value,
            said: `${day.label}: ${formatMoney(day.value, locale)}`,
          }))}
        />
        <div className="mt-5 space-y-2 border-t pt-4">
          <div className="flex flex-wrap justify-between gap-x-6 gap-y-1 text-sm">
            <span>{monthLine}</span>
            {runCount > 0 && (
              <span className="text-muted-foreground">
                {t("averageRun", { amount: formatMoney(agentTotal / runCount, locale) })}
              </span>
            )}
          </div>
          {cap !== null && (
            <CapMeter spent={Number(spend.month_to_date_usd)} cap={cap} label={monthLine} />
          )}
          {approximate && spend.window_retained_usd ? (
            <p className="text-muted-foreground text-sm">
              {t("retainedMonthlySpend", {
                amount: formatMoney(spend.window_retained_usd, locale),
              })}
            </p>
          ) : null}
        </div>
      </section>

      {/* The one caveat that governs every figure below: how many of the window's
          runs could not be fully priced. Said once, so nobody takes the totals as exact. */}
      {spend.partial_run_count > 0 && (
        <p className="text-muted-foreground text-sm" role="note">
          {t("someRunsCouldNotBePriced", { count: spend.partial_run_count })}
        </p>
      )}

      {/* The same money sliced four ways, one switch over it. */}
      <div>
        <span id={facetLabelId} className="sr-only">
          {t("spendFacet")}
        </span>
        <div data-view-switch className="max-sm:hidden">
          <ChoiceGroup
            labelledBy={facetLabelId}
            value={facet}
            options={FACETS.map((entry) => ({ value: entry.id, label: t(entry.labelKey) }))}
            onChange={setFacet}
          />
        </div>
        {/* On a phone the four wrapped onto a second line, so there it is a select. */}
        <div className="sm:hidden">
          <Select
            value={facet}
            onValueChange={(value) => {
              const next = FACETS.find((entry) => entry.id === value);
              if (next) setFacet(next.id);
            }}
          >
            <SelectTrigger aria-labelledby={facetLabelId} className="h-(--field-height) w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {FACETS.map((entry) => (
                <SelectItem key={entry.id} value={entry.id}>
                  {t(entry.labelKey)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {facet === "agent" &&
        (spend.by_agent.length === 0 ? (
          <ListCardEmpty icon={Coins} title={t("nothingSpentYet")} />
        ) : (
          <AgentSpendCards rows={spend.by_agent} />
        ))}
      {facet === "provider" && (
        <DataTable<CostByProvider>
          columns={providerColumns}
          rows={spend.by_provider}
          getRowKey={(row) => row.provider ?? "unrecorded"}
          empty={t("nothingSpentYet")}
        />
      )}
      {facet === "key" && (
        <DataTable<CostByKey>
          columns={keyColumns}
          rows={spend.by_key}
          getRowKey={(row) => row.secret_id ?? "deleted"}
          empty={t("nothingSpentYet")}
        />
      )}
      {facet === "person" && <SpendByPerson from={period.from} to={period.to} />}

      <CacheBustsCard rows={spend.cache_by_agent_model} />
    </div>
  );
}
