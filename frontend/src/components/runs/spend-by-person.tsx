"use client";

import { useMoney } from "@/components/providers/currency-provider";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { PlatformWorkHint } from "@/components/runs/platform-work-hint";
import { SpendInNoRow } from "@/components/runs/spend-in-no-row";
import { LoadingState } from "@/components/states";
import { Button, DataTable, EntityAvatar, type Column } from "@/components/ui";
import { usePeopleUsage, usePermissions, useSpend, useUsageStats } from "@/hooks";
import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { heldFigures } from "@/lib/query-freshness";
import { runsHref } from "@/lib/runs/filter-params";
import { Perm } from "@/types/permissions";
import type { PersonUsageRow } from "@/types/stats";

/** As many people as the endpoint names in one answer. */
const MOST_PEOPLE = 100;

/** The work behind a row: an agent's for the person, or only the platform's own. */
function runsOf(person: PersonUsageRow, period: Period, groupId?: string): string {
  const agentsWorked = person.runs + person.automatic_runs > 0;
  return runsHref({
    period,
    filters: {
      userId: person.user_id,
      groupId,
      source: agentsWorked ? "conversation" : "platform_work",
    },
  });
}

/**
 * Who spent the money - the Spend table's person facet.
 *
 * The one slice on this page that answers with people rather than vendors or
 * agents, so it carries its own audience note: the gate is `runs:view`, which
 * builder and operator hold as well as the two stewards, and somebody named here
 * deserves to know how far the list reaches. Absent entirely - never disabled or
 * refused after the fact - for a caller without it, and its request is not made.
 *
 * Its own query against `/stats/usage?group_by=user`, so it fails on its own
 * facet rather than taking the vendor and key slices down with it - which is why
 * a failed request says so here rather than reporting that nobody spent anything.
 * The rows exclude delegated runs, the same as every other figure on the page, so
 * a delegate's cost is counted once inside the run that started it. What the
 * platform spent on its own for a person has a column of its own, and somebody
 * with a cost and no use is listed too: the dashboard's card only counts them.
 *
 * Evals, improvements and indexing are nobody's own use, so the rows add up to less
 * than the bill above them. The line under them says how much is missing.
 */
export function SpendByPerson({
  period,
  groupId,
}: {
  period: Period;
  /** Only the people of this group. */
  groupId?: string;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { can } = usePermissions();
  const maySee = can(Perm.runsView);
  const { from, to } = period;
  const { byUser, withoutUse, isLoading, isStale, error, refetch } = usePeopleUsage(
    { from, to },
    { scope: "org", limit: MOST_PEOPLE, enabled: maySee, filter: { groupId } },
  );
  // Only a full answer can have left somebody out, so only then is the headcount
  // of the same window asked for.
  const listIsFull = byUser.length >= MOST_PEOPLE;
  const { usage, isStale: countIsStale } = useUsageStats(
    { from, to },
    { scope: "org", enabled: maySee && listIsFull, filter: { groupId } },
  );
  // A question that is not asked keeps the last window's answer for good.
  const unlisted =
    listIsFull && usage
      ? Math.max((usage.active_users?.active ?? 0) + (withoutUse?.people ?? 0) - byUser.length, 0)
      : 0;

  // The same question as the figures above, so it is answered from their cache.
  const { spend, isStale: billIsStale } = useSpend(
    { from: periodStart(period), to: periodEnd(period) },
    { enabled: maySee, groupId },
  );
  const listed = byUser.reduce(
    (sum, person) => sum + Number(person.cost_usd) + Number(person.background_usd),
    0,
  );

  if (!maySee) return null;
  if (isLoading) return <LoadingState variant="pending" className="m-6" />;
  if (error)
    return (
      <div className="m-6 space-y-2">
        <p className="text-muted-foreground text-sm">{t("whoIsSpendingCouldNotBeRead")}</p>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>
          {t("tryAgain")}
        </Button>
      </div>
    );

  // The server names the ten who spent most. Only when that is everybody may the
  // table sort them: the fewest runs among ten is not the fewest of all.
  const whole = unlisted === 0;
  const columns: Column<PersonUsageRow>[] = [
    {
      key: "person",
      kind: "text",
      value: whole ? (person) => person.full_name ?? person.email : undefined,
      header: t("personColumn"),
      className: "pl-6",
      cell: (person) => (
        <span className="flex items-center gap-2">
          {/* The application's one way of drawing a person - the same face the
              member lists and the run filter show. */}
          <EntityAvatar
            seed={person.user_id}
            name={person.full_name || person.email}
            imageSrc={`/api/users/avatar/${person.user_id}`}
            className="h-5 w-5 shrink-0 text-[9px]"
            ariaHidden
          />
          <Link href={runsOf(person, period, groupId)} className="rounded-sm hover:underline">
            {person.full_name ?? person.email}
          </Link>
        </span>
      ),
    },
    {
      key: "runs",
      kind: "number",
      value: whole ? (person) => person.runs : undefined,
      hideBelow: "sm",
      header: t("runs2"),
      align: "right",
      cell: (person) => <span className="font-mono text-xs tabular-nums">{person.runs}</span>,
    },
    {
      key: "automatic",
      hideBelow: "sm",
      kind: "number",
      value: whole ? (person) => person.automatic_runs : undefined,
      header: t("automaticRuns"),
      align: "right",
      cell: (person) => (
        <span className="font-mono text-xs tabular-nums">{person.automatic_runs}</span>
      ),
    },
    {
      key: "cost",
      kind: "number",
      value: whole ? (person) => Number(person.cost_usd) : undefined,
      header: t("cost"),
      align: "right",
      cell: (person) => (
        <span className="font-mono text-xs tabular-nums">
          {formatMoney(person.cost_usd, locale)}
        </span>
      ),
    },
    {
      key: "platform",
      kind: "number",
      value: whole ? (person) => Number(person.background_usd) : undefined,
      header: t("platformWork"),
      align: "right",
      // Neither a phone nor an upright tablet has room for the longer translations of
      // this heading on one line.
      className: "pr-6 max-lg:whitespace-normal",
      cell: (person) => (
        <span className="font-mono text-xs tabular-nums">
          {formatMoney(person.background_usd, locale)}
        </span>
      ),
    },
  ];

  return (
    <div {...heldFigures(isStale || billIsStale || (listIsFull && countIsStale), "space-y-2 pb-4")}>
      <DataTable<PersonUsageRow>
        columns={columns}
        rows={byUser}
        getRowKey={(person) => person.user_id}
        empty={t(groupId === undefined ? "nobodyHasRunAnything" : "nobodyInGroupUsedAnAgent")}
      />
      {unlisted > 0 ? (
        <p className="text-muted-foreground px-5 text-xs">
          {t("peopleNotListed", { count: unlisted })}
        </p>
      ) : null}
      {/* Two answers held over from before can be of two different windows. */}
      {spend && !isStale && !billIsStale ? (
        <SpendInNoRow
          spend={spend}
          listed={listed}
          sentence={groupId === undefined ? "spentOnNobodyListed" : "spentOnNobodyListedInGroup"}
        />
      ) : null}
      {byUser.length > 0 && (
        <p className="text-muted-foreground px-5 text-xs max-sm:hidden">{t("runsOfPersonHint")}</p>
      )}
      <PlatformWorkHint period={period} groupId={groupId} />
      <p className="text-muted-foreground px-5 text-xs">{t("perPersonDisclosure")}</p>
    </div>
  );
}
