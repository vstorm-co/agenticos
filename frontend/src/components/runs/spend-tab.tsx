"use client";

import { Meter } from "@/components/ui/meter";
import { PageToolbar } from "@/components/ui/page-toolbar";
import { useMoney } from "@/components/providers/currency-provider";

import type { ReactNode } from "react";

import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";

import Link from "next/link";
import { Activity, Coins, KeyRound } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { GroupFilter } from "@/components/groups/group-filter";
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
import { PlatformWorkHint } from "@/components/runs/platform-work-hint";
import { SpendPartsHelp } from "@/components/runs/spend-parts-help";
import { PlatformWorkLimits } from "@/components/runs/platform-work-limits";
import { SpendByPerson } from "@/components/runs/spend-by-person";
import { SpendInNoRow } from "@/components/runs/spend-in-no-row";
import { UnpricedMark } from "@/components/runs/unpriced-mark";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useOrganizations, usePermissions, useSpend } from "@/hooks";
import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { ROUTES } from "@/lib/constants";
import { heldFigures } from "@/lib/query-freshness";
import { formatDate } from "@/lib/utils";
import { agentSpend } from "@/lib/runs/agent-spend";
import { platformWorkKindLabel } from "@/lib/runs/platform-work-kind";
import { runsHref, SPEND_FACETS, type SpendFacet } from "@/lib/runs/filter-params";
import { dailySpend, hasPartialMonthSpend } from "@/lib/spend-series";
import { Perm } from "@/types/permissions";
import type { CostByKey, CostByPlatformWork, CostByProvider, CostSummary } from "@/types/runs";

/** What the switch calls each of the ways the same money is sliced. */
const FACET_LABEL = {
  agent: "byAgent",
  provider: "byProvider",
  key: "byKey",
  person: "byPerson",
  platform: "platformWork",
} as const satisfies Record<SpendFacet, string>;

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
  // The window is counted in UTC days, as the chart beside it draws them.
  const from = formatDate(spend?.from_date, locale, "UTC");
  // Null means "up to now", which is a word rather than a date - and rendering
  // it through `formatDate` would put a bare dash where the end of the window
  // should be.
  return spend?.to_date == null
    ? t("fromDateToNow", { from })
    : t("fromDateToDate", { from, to: formatDate(spend.to_date, locale, "UTC") });
}

/** A right-aligned money cell. */
function CostCell({
  cost,
  unpriced = 0,
}: {
  cost: string;
  /** How many of the runs had no price, which makes the figure a floor. */
  unpriced?: number;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();
  return (
    <span className="font-mono text-xs whitespace-nowrap tabular-nums">
      {money.format(cost, locale)}
      {unpriced > 0 && <UnpricedMark why={t("unpricedRuns", { count: unpriced })} />}
    </span>
  );
}

/**
 * Where the money went, asked five ways - one table, one switch.
 *
 * They are five different questions, not one answer sliced for presentation:
 * which agent is expensive, which vendor is being paid, which key is being
 * spent through, who is spending, and what the platform did on its own. An
 * invoice arrives from a vendor, a leaked key is found by what was spent
 * through it - so each facet keeps its own subject column, and a row whose
 * subject no longer exists (a vendor from before it was recorded, a key since
 * deleted, a deleted agent) is kept and muted rather than dropped: the money
 * was spent either way, and a breakdown that silently stops adding up to the
 * total is worse than one with an honest "not recorded" line in it.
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
        {Math.round(share * 100)}%
      </span>
    </span>
  );
}

function sumOf<T>(rows: readonly T[], value: (row: T) => number): number {
  return rows.reduce((sum, row) => sum + value(row), 0);
}

/** A share column for one breakdown, the total being that breakdown's own sum. */
function shareColumn<T>(header: string, rows: readonly T[], costOf: (row: T) => string): Column<T> {
  const total = rows.reduce((sum, row) => sum + Number(costOf(row)), 0);
  return {
    key: "share",
    hideBelow: "sm",
    header,
    align: "right",
    cell: (row) => <ShareCell cost={costOf(row)} total={total} />,
  };
}

export function SpendTab({
  period,
  periodControl,
  groupId,
  onGroupChange,
  facet,
  onFacetChange,
}: {
  period: Period;
  /**
   * The page's window, drawn first among this tab's own filters: it narrows
   * the same table they do, so it sits with them rather than in a band above.
   */
  periodControl?: ReactNode;
  /** Whose spend this is, when it is one group's. The page's too: Runs follows it as well. */
  groupId?: string;
  onGroupChange: (groupId: string | null) => void;
  /** The slice on screen. The page's, because its address says which one. */
  facet: SpendFacet;
  onFacetChange: (facet: SpendFacet) => void;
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
  const facetLabelId = useId();
  const range = { from: periodStart(period), to: periodEnd(period) };
  const { spend, isLoading, isStale, error, refetch } = useSpend(range, {
    enabled: canView,
    groupId,
  });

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
  const controls = (
    <>
      {periodControl}
      <GroupFilter value={groupId ?? null} onChange={onGroupChange} />
    </>
  );
  // One guard for both absences: a failed request, and the body react-query
  // itself refuses (`undefined` data is an error there, so past this line the
  // answer exists - which is also what narrows the type for everything below).
  if (error || spend === undefined)
    return (
      <>
        {/* A link may name a group that has been deleted, and only this takes it off. */}
        <PageToolbar compact>
          <div className="flex items-center gap-2">{controls}</div>
        </PageToolbar>
        <ErrorState
          title={t("spendCouldNotBeRead")}
          description={getErrorMessage(error, tErrors, t("theMoneyWasStill"))}
          cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
        />
      </>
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
    shareColumn(t("share"), spend.by_provider, (row) => row.cost_usd),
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
    shareColumn(t("share"), spend.by_key, (row) => row.cost_usd),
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

  const kinds = spend.by_platform_work;
  const kindColumns: Column<CostByPlatformWork>[] = [
    {
      key: "kind",
      header: t("platformWorkKind"),
      kind: "text",
      value: (row) => platformWorkKindLabel(row.kind, t),
      className: "pl-6",
      cell: (row) => (
        <Link
          href={runsHref({
            period,
            filters: { groupId, source: "platform_work", work: row.kind },
          })}
          className="rounded-sm hover:underline"
        >
          {platformWorkKindLabel(row.kind, t)}
        </Link>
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
    shareColumn(t("share"), kinds ?? [], (row) => row.cost_usd),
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
      cell: (row) => <CostCell cost={row.cost_usd} unpriced={row.partial_run_count} />,
    },
  ];

  // "Yet" is about everybody and all time, which one group's quiet window is not.
  const nothingSpent = t(groupId === undefined ? "nothingSpentYet" : "noRunsInWindow");
  // Only the whole organization's answer has a month, so one group's draws none.
  const { month_to_date_usd: month } = spend;
  const approximate = hasPartialMonthSpend(spend);
  const agents = agentSpend(spend.by_agent);
  const agentTotal = sumOf(agents, (row) => Number(row.cost_usd));
  const ownTotal = sumOf(agents, (row) => Number(row.ownCost));
  const runCount = sumOf(agents, (row) => row.ownRuns);
  // One group's bill is what its people's runs cost, and those are the rows.
  const inNoRow = (rows: readonly { cost_usd: string }[]) =>
    groupId === undefined && (
      <SpendInNoRow
        spend={spend}
        listed={sumOf(rows, (row) => Number(row.cost_usd))}
        sentence="spentInNoRow"
      />
    );
  const cap = org?.monthly_budget_usd == null ? null : Number(org.monthly_budget_usd);
  const monthLine =
    month === null
      ? null
      : cap === null
        ? t("monthSoFar", { spent: formatMoney(month, locale) })
        : t("monthAgainstCap", {
            spent: formatMoney(month, locale),
            cap: formatMoney(cap, locale),
          });

  return (
    <div className="space-y-4">
      <PageToolbar compact>
        <div className="flex items-center gap-2">
          {controls}
          <ExportMenu
            permission={Perm.runsView}
            endpoint="/spend/export"
            kind="spend"
            params={groupId === undefined ? undefined : { group_id: groupId }}
            rangeParams={{ from: "from", to: "to" }}
            range={range}
          />
        </div>
      </PageToolbar>

      {/* What the window cost, what the month has cost of what it may, and when the
          money went: a spike on one afternoon and a steady drip add up to the same sum. */}
      <section
        aria-label={t("spendWindow")}
        {...heldFigures(isStale, "bg-card rounded-2xl border p-5")}
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-3xl font-semibold tracking-tight tabular-nums">
              {`${approximate ? "≈ " : ""}${formatMoney(spend.window_cost_usd ?? agentTotal, locale)}`}
            </p>
            <p className="text-muted-foreground mt-1 text-sm">
              {windowLabel(spend, t, locale)} <SpendPartsHelp period={period} groupId={groupId} />
            </p>
          </div>
          {org && groupId === undefined && can(Perm.orgSettings) && (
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
            {monthLine !== null && <span>{monthLine}</span>}
            {runCount > 0 && (
              <span className="text-muted-foreground">
                {t("averageRun", { amount: formatMoney(ownTotal / runCount, locale) })}
              </span>
            )}
          </div>
          {cap !== null && monthLine !== null && (
            <CapMeter spent={Number(month)} cap={cap} label={monthLine} />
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
        <p {...heldFigures(isStale, "text-muted-foreground text-sm")} role="note">
          {t("someRunsCouldNotBePriced", { count: spend.partial_run_count })}
        </p>
      )}

      {/* The same money sliced five ways, one switch over it. */}
      <div>
        <span id={facetLabelId} className="sr-only">
          {t("spendFacet")}
        </span>
        <div data-view-switch className="max-sm:hidden">
          <ChoiceGroup
            labelledBy={facetLabelId}
            value={facet}
            options={SPEND_FACETS.map((id) => ({ value: id, label: t(FACET_LABEL[id]) }))}
            onChange={onFacetChange}
          />
        </div>
        {/* On a phone they wrapped onto a second line, so there it is a select. */}
        <div className="sm:hidden">
          <Select
            value={facet}
            onValueChange={(value) => {
              const next = SPEND_FACETS.find((id) => id === value);
              if (next) onFacetChange(next);
            }}
          >
            <SelectTrigger aria-labelledby={facetLabelId} className="h-(--field-height) w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {SPEND_FACETS.map((id) => (
                <SelectItem key={id} value={id}>
                  {t(FACET_LABEL[id])}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {facet === "agent" && (
        <div {...heldFigures(isStale, "space-y-2")}>
          {agents.length === 0 ? (
            <ListCardEmpty icon={Coins} title={nothingSpent} />
          ) : (
            <AgentSpendCards rows={agents} period={period} groupId={groupId} />
          )}
          {inNoRow(agents)}
          {agents.some((row) => row.platformCost !== null) && (
            <PlatformWorkHint period={period} groupId={groupId} />
          )}
          {agents.some((row) => row.monthly_cap_usd !== null) && (
            <p className="text-muted-foreground px-5 text-xs">{t("platformWorkInMonth")}</p>
          )}
        </div>
      )}
      {facet === "provider" && (
        <div {...heldFigures(isStale, "space-y-2")}>
          <DataTable<CostByProvider>
            columns={providerColumns}
            rows={spend.by_provider}
            getRowKey={(row) => row.provider ?? "unrecorded"}
            empty={nothingSpent}
          />
          {inNoRow(spend.by_provider)}
          {spend.by_provider.length > 0 && (
            <p className="text-muted-foreground px-5 text-xs max-sm:hidden">{t("runsOfRowHint")}</p>
          )}
        </div>
      )}
      {facet === "key" && (
        <div {...heldFigures(isStale, "space-y-2")}>
          <DataTable<CostByKey>
            columns={keyColumns}
            rows={spend.by_key}
            getRowKey={(row) => row.secret_id ?? "deleted"}
            empty={nothingSpent}
          />
          {inNoRow(spend.by_key)}
          {spend.by_key.length > 0 && (
            <p className="text-muted-foreground px-5 text-xs max-sm:hidden">{t("runsOfRowHint")}</p>
          )}
        </div>
      )}
      {facet === "person" && <SpendByPerson period={period} groupId={groupId} />}
      {facet === "platform" &&
        (kinds === undefined ? (
          <p className="text-muted-foreground p-5 text-sm">{t("spendCouldNotBeRead")}</p>
        ) : (
          <div {...heldFigures(isStale, "space-y-2")}>
            <DataTable<CostByPlatformWork>
              columns={kindColumns}
              rows={kinds}
              getRowKey={(row) => row.kind}
              empty={t("noPlatformWorkInWindow")}
            />
            {kinds.length > 0 && <PlatformWorkLimits />}
          </div>
        ))}

      <CacheBustsCard rows={spend.cache_by_agent_model} isStale={isStale} />
    </div>
  );
}
