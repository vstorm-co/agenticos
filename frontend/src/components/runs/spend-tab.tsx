"use client";

import { useMoney } from "@/components/providers/currency-provider";

import type { ReactNode } from "react";

import { useId } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { Activity, KeyRound } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { GroupFilter } from "@/components/groups/group-filter";
import { ErrorState } from "@/components/states";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ChoiceGroup,
  DataTable,
  Figure,
  ListCard,
  ListCardControlsRow,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  type Column,
} from "@/components/ui";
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
import { usePermissions, useSpend } from "@/hooks";
import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { heldFigures } from "@/lib/query-freshness";
import { cn, formatDate } from "@/lib/utils";
import { agentSpend, type AgentSpend } from "@/lib/runs/agent-spend";
import { platformWorkKindLabel } from "@/lib/runs/platform-work-kind";
import { runsHref, SPEND_FACETS, type SpendFacet } from "@/lib/runs/filter-params";
import { dailySpend, hasPartialMonthSpend } from "@/lib/spend-series";
import { TrendChart } from "@/components/dashboard/primitives/trend-chart";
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

/**
 * An agent's name, which opens the runs its row counts: its own, or the platform's where
 * that is all there was. An agent that is here only for its month has none to open.
 */
function AgentName({
  row,
  period,
  groupId,
}: {
  row: AgentSpend;
  period: Period;
  groupId?: string;
}) {
  const t = useTranslations("pages.runs");
  const name = row.agent_name ?? t("deletedAgent");
  if (row.run_count === 0) return name;
  const link = { period, agentId: row.agent_id };
  return (
    <Link
      href={
        row.ownRuns > 0
          ? runsHref({ ...link, delegated: "hide", filters: { groupId } })
          : runsHref({ ...link, filters: { groupId, source: "platform_work" } })
      }
      className="rounded-sm hover:underline"
    >
      {name}
    </Link>
  );
}

/** A right-aligned money cell; `partial` marks a floor the way the run table does. */
function CostCell({
  cost,
  partial,
  title,
}: {
  cost: string | null;
  partial?: boolean;
  title: string;
}) {
  const locale = useLocale();
  const money = useMoney();
  return (
    <span className="font-mono text-xs whitespace-nowrap tabular-nums">
      {money.cost(cost, locale)}
      {partial && <UnpricedMark why={title} />}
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
function ShareCell({ cost, total }: { cost: string | null; total: number }) {
  const share = total > 0 ? (Number(cost) / total) * 100 : 0;
  return (
    <span className="flex items-center justify-end gap-2">
      <span className="bg-muted hidden h-1.5 w-20 overflow-hidden rounded-full sm:block">
        <span
          className="bg-foreground/60 block h-full rounded-full"
          style={{ width: `${Math.min(100, share)}%` }}
        />
      </span>
      <span className="text-muted-foreground w-10 text-right text-xs tabular-nums">
        {Math.round(share)}%
      </span>
    </span>
  );
}

/** A share column for one breakdown, the total being that breakdown's own sum. */
function shareColumn<T>(
  header: string,
  rows: readonly T[],
  costOf: (row: T) => string | null,
): Column<T> {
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
  if (isLoading) return <SpendSkeleton facet={facet} oneGroup={groupId !== undefined} />;
  const controls = (
    <ListCardControlsRow>
      {periodControl}
      <GroupFilter value={groupId ?? null} onChange={onGroupChange} />
    </ListCardControlsRow>
  );
  // One guard for both absences: a failed request, and the body react-query
  // itself refuses (`undefined` data is an error there, so past this line the
  // answer exists - which is also what narrows the type for everything below).
  if (error || spend === undefined)
    return (
      <Card>
        {/* A link may name a group that has been deleted, and only this takes it off. */}
        {controls}
        <ErrorState
          title={t("spendCouldNotBeRead")}
          description={getErrorMessage(error, tErrors, t("theMoneyWasStill"))}
          cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
          className="m-5"
        />
      </Card>
    );

  const agents = agentSpend(spend.by_agent);
  const agentColumns: Column<AgentSpend>[] = [
    {
      key: "agent",
      header: t("agentColumn"),
      className: "pl-5",
      cell: (row) => (
        <span className="flex items-center gap-2">
          <span aria-hidden>
            <AgentAvatar
              agentId={row.agent_id}
              slug={row.agent_slug}
              hasAvatar={row.agent_has_avatar}
              colorSlot={row.agent_avatar_color}
              size="sm"
              className="h-5 w-5"
            />
          </span>
          <span className="min-w-0">
            <span
              className={cn("block", row.agent_name === null && "text-muted-foreground italic")}
            >
              <AgentName row={row} period={period} groupId={groupId} />
            </span>
            {/* Against the calendar month, the period a cap is a cap on - not
                the window on screen. */}
            {row.monthly_cap_usd !== null && (
              <span className="text-muted-foreground block text-xs">
                {t("monthAgainstCap", {
                  spent: formatMoney(row.month_to_date_usd, locale),
                  cap: formatMoney(row.monthly_cap_usd, locale),
                })}
              </span>
            )}
          </span>
        </span>
      ),
    },
    {
      key: "runs",
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (row) => <span className="font-mono text-xs tabular-nums">{row.ownRuns}</span>,
    },
    // An upright tablet has no room for five columns, and this one restates Cost.
    { ...shareColumn(t("share"), agents, (row) => row.ownCost), hideBelow: "lg" },
    {
      key: "cost",
      header: t("cost"),
      align: "right",
      cell: (row) => (
        <CostCell
          cost={row.ownCost}
          partial={row.ownUnpriced > 0}
          // The count, not just a marker: "3 unpriced" is actionable where a
          // bare figure a reader has to take on trust is not.
          title={t("unpricedRuns", { count: row.ownUnpriced })}
        />
      ),
    },
    {
      key: "platform",
      header: t("platformWork"),
      align: "right",
      // A phone has no room for the longer translations of this heading on one line.
      className: "pr-5 max-sm:whitespace-normal",
      cell: (row) => (
        <CostCell
          cost={row.platformCost}
          partial={row.platformUnpriced > 0}
          title={t("unpricedRuns", { count: row.platformUnpriced })}
        />
      ),
    },
  ];

  const providerColumns: Column<CostByProvider>[] = [
    {
      key: "provider",
      header: t("providerColumn"),
      className: "pl-5",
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
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (row) => <span className="font-mono text-xs tabular-nums">{row.run_count}</span>,
    },
    shareColumn(t("share"), spend.by_provider, (row) => row.cost_usd),
    {
      key: "cost",
      header: t("cost"),
      align: "right",
      className: "pr-5",
      cell: (row) => <CostCell cost={row.cost_usd} title={t("theCostIsAFloor")} />,
    },
  ];

  const keyColumns: Column<CostByKey>[] = [
    {
      key: "key",
      header: t("keyColumn"),
      className: "pl-5",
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
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (row) => <span className="font-mono text-xs tabular-nums">{row.run_count}</span>,
    },
    shareColumn(t("share"), spend.by_key, (row) => row.cost_usd),
    {
      key: "cost",
      header: t("cost"),
      align: "right",
      className: "pr-5",
      cell: (row) => <CostCell cost={row.cost_usd} title={t("theCostIsAFloor")} />,
    },
  ];

  const kinds = spend.by_platform_work;
  const kindColumns: Column<CostByPlatformWork>[] = [
    {
      key: "kind",
      header: t("platformWorkKind"),
      className: "pl-5",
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
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (row) => <span className="font-mono text-xs tabular-nums">{row.run_count}</span>,
    },
    shareColumn(t("share"), kinds ?? [], (row) => row.cost_usd),
    {
      key: "cost",
      header: t("cost"),
      align: "right",
      className: "pr-5",
      cell: (row) => (
        <CostCell
          cost={row.cost_usd}
          partial={row.partial_run_count > 0}
          title={t("unpricedRuns", { count: row.partial_run_count })}
        />
      ),
    },
  ];

  // "Yet" is about everybody and all time, which one group's quiet window is not.
  const nothingSpent = t(groupId === undefined ? "nothingSpentYet" : "noRunsInWindow");
  // Only the whole organization's answer has a month, so one group's draws none.
  const { month_to_date_usd: month } = spend;
  const approximate = hasPartialMonthSpend(spend);
  const agentTotal = agents.reduce((sum, row) => sum + Number(row.cost_usd), 0);
  // One group's bill is what its people's runs cost, and those are the rows.
  const inNoRow = (rows: readonly { cost_usd: string }[]) =>
    groupId === undefined && (
      <SpendInNoRow
        spend={spend}
        listed={rows.reduce((sum, row) => sum + Number(row.cost_usd), 0)}
        sentence="spentInNoRow"
      />
    );
  const ownTotal = agents.reduce((sum, row) => sum + Number(row.ownCost), 0);
  const runCount = agents.reduce((sum, row) => sum + row.ownRuns, 0);
  const platformWorkUnknown = agents.some((row) => row.platformCost === null);
  // An agent that spent nothing is nobody's dearest: "$0.00" there named a winner of nothing.
  const dearest = agents.find((row) => Number(row.ownCost) > 0);

  return (
    <div className="space-y-4">
      {/* The figures the tab was making a reader compute from its own table: what
          the window cost, what the month has cost so far, what one run costs on
          average, and which agent is spending the most. One card, as the
          dashboard draws its summary, and the window that drives the whole tab
          in its toolbar - where Runs keeps it - rather than in the third card. */}
      <Card>
        {controls}
        <CardContent
          {...heldFigures(
            isStale,
            cn("grid grid-cols-2 gap-5 p-5", month === null ? "lg:grid-cols-3" : "lg:grid-cols-4"),
          )}
        >
          <Figure
            label={t("spendWindow")}
            value={`${approximate ? "≈ " : ""}${formatMoney(spend.window_cost_usd ?? agentTotal, locale)}`}
            caption={
              <>
                {approximate && spend.window_retained_usd
                  ? `${t("retainedMonthlySpend", {
                      amount: formatMoney(spend.window_retained_usd, locale),
                    })} `
                  : spend.window_cost_usd !== undefined && month !== null
                    ? `${t("organizationSpendIncludes")} `
                    : null}
                <SpendPartsHelp period={period} groupId={groupId} />
              </>
            }
          />
          {month !== null && <Figure label={t("monthToDate")} value={formatMoney(month, locale)} />}
          <Figure
            label={t("perRun")}
            caption={platformWorkUnknown ? undefined : t("overRunsInWindow", { count: runCount })}
            value={runCount === 0 ? "\u2014" : formatMoney(ownTotal / runCount, locale)}
          />
          <Figure
            label={t("dearestAgent")}
            caption={
              dearest !== undefined
                ? formatMoney(dearest.ownCost, locale)
                : agents.some((row) => Number(row.platformCost) > 0)
                  ? t("onlyPlatformWorkHasSpent")
                  : groupId === undefined
                    ? t("noAgentHasSpent")
                    : undefined
            }
            value={dearest?.agent_name ?? "\u2014"}
          />
        </CardContent>
      </Card>

      {/* The bill's shape over the window, a bar a day: when the money went,
          which the totals above cannot say - a spike on one afternoon and a
          steady drip read the same as a sum. */}
      <Card {...heldFigures(isStale)}>
        <CardHeader className="space-y-1 px-5 pt-4 pb-2">
          <CardTitle className="text-sm">{t("spendOverTime")}</CardTitle>
        </CardHeader>
        <CardContent className="px-3 pb-4">
          <TrendChart
            variant="bars"
            money
            className="h-44"
            data={dailySpend(spend.by_day, spend.from_date, spend.to_date, new Date(), (day) =>
              day.toLocaleDateString(locale, { month: "short", day: "numeric", timeZone: "UTC" }),
            )}
          />
        </CardContent>
      </Card>

      {/* The one caveat that governs every figure below: how many of the
          window's run trees could not be fully priced. Saying it once at
          the top is what stops a reader treating the totals as exact. It marks
          the provider and key facets without measuring them, and measures the
          agent facet - see `CostSummary.partial_run_count` for which is which. */}
      {spend.partial_run_count > 0 && (
        <p {...heldFigures(isStale, "text-muted-foreground text-sm")} role="note">
          {t("someRunsCouldNotBePriced", { count: spend.partial_run_count })}
        </p>
      )}

      <Card>
        {/* The same header grammar as the history tab's: what the card is on
            the left, its export on the right, carrying the page's window. */}
        <CardHeader className="flex-row items-start justify-between gap-3 space-y-0 border-b px-4 py-4 sm:px-5">
          <div className="min-w-0 flex-1 space-y-1">
            <CardTitle className="text-sm">{t("whereTheMoneyWent")}</CardTitle>
            {/* The window the server chose, said the way it was chosen. There is no
                `?? 30` here on purpose: `period_days` is null the moment `from` is
                sent - `runs.py` refuses to answer "30 days" and a range at once -
                and a default in its place renders "Last 30 days" over a range that
                is nothing of the sort. Silently, which is what a fallback buys. */}
            <CardDescription {...heldFigures(isStale, "text-xs")}>
              {windowLabel(spend, t, locale)}
            </CardDescription>
          </div>
          <ExportMenu
            permission={Perm.runsView}
            endpoint="/spend/export"
            kind="spend"
            params={groupId === undefined ? undefined : { group_id: groupId }}
            rangeParams={{ from: "from", to: "to" }}
            range={range}
          />
        </CardHeader>
        <CardContent className="p-0">
          {/* The facet switch lives inside the container it slices, like every
              list card's filters. One table below, five subjects. */}
          <ListCardControlsRow>
            <span id={facetLabelId} className="sr-only">
              {t("spendFacet")}
            </span>
            {/* One choice of five, so one segmented control rather than five
                buttons of equal weight beside the window. On a phone they
                wrap onto more lines, so there it is a select. */}
            <div className="max-sm:hidden">
              <ChoiceGroup
                labelledBy={facetLabelId}
                value={facet}
                options={SPEND_FACETS.map((id) => ({ value: id, label: t(FACET_LABEL[id]) }))}
                onChange={onFacetChange}
              />
            </div>
            <div className="min-w-0 flex-1 sm:hidden">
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
          </ListCardControlsRow>
          {facet === "agent" && (
            <div {...heldFigures(isStale, "space-y-2 pb-4")}>
              <DataTable<AgentSpend>
                columns={agentColumns}
                rows={agents}
                getRowKey={(row) => row.agent_id}
                empty={nothingSpent}
                className="rounded-none border-0 bg-transparent"
              />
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
            <div {...heldFigures(isStale, "space-y-2 pb-4")}>
              <DataTable<CostByProvider>
                columns={providerColumns}
                rows={spend.by_provider}
                getRowKey={(row) => row.provider ?? "unrecorded"}
                empty={nothingSpent}
                className="rounded-none border-0 bg-transparent"
              />
              {inNoRow(spend.by_provider)}
              {spend.by_provider.length > 0 && (
                <p className="text-muted-foreground px-5 text-xs max-sm:hidden">
                  {t("runsOfRowHint")}
                </p>
              )}
            </div>
          )}
          {facet === "key" && (
            <div {...heldFigures(isStale, "space-y-2 pb-4")}>
              <DataTable<CostByKey>
                columns={keyColumns}
                rows={spend.by_key}
                getRowKey={(row) => row.secret_id ?? "deleted"}
                empty={nothingSpent}
                className="rounded-none border-0 bg-transparent"
              />
              {inNoRow(spend.by_key)}
              {spend.by_key.length > 0 && (
                <p className="text-muted-foreground px-5 text-xs max-sm:hidden">
                  {t("runsOfRowHint")}
                </p>
              )}
            </div>
          )}
          {facet === "person" && <SpendByPerson period={period} groupId={groupId} />}
          {facet === "platform" &&
            (kinds === undefined ? (
              <p className="text-muted-foreground p-5 text-sm">{t("spendCouldNotBeRead")}</p>
            ) : (
              <div {...heldFigures(isStale, "space-y-2 pb-4")}>
                <DataTable<CostByPlatformWork>
                  columns={kindColumns}
                  rows={kinds}
                  getRowKey={(row) => row.kind}
                  empty={t("noPlatformWorkInWindow")}
                  className="rounded-none border-0 bg-transparent"
                />
                {kinds.length > 0 && <PlatformWorkLimits />}
              </div>
            ))}
        </CardContent>
      </Card>

      <CacheBustsCard rows={spend.cache_by_agent_model} isStale={isStale} />
    </div>
  );
}
