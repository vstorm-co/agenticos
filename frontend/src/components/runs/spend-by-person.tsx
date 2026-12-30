"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { LoadingState } from "@/components/states";
import { Button, DataTable, EntityAvatar, type Column } from "@/components/ui";
import { usePeopleUsage, usePermissions, useUsageStats } from "@/hooks";
import { Perm } from "@/types/permissions";
import type { PersonUsageRow } from "@/types/stats";

/** A slice, not a directory: the busiest few, with the disclosure under them. */
const ROWS = 10;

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
 * a delegate's cost is counted once inside the run that started it.
 */
export function SpendByPerson({ from, to }: { from: string; to: string }) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { can } = usePermissions();
  const maySee = can(Perm.runsView);
  const { byUser, isLoading, error, refetch } = usePeopleUsage(
    { from, to },
    { scope: "org", limit: ROWS, enabled: maySee },
  );
  // The org headcount rides the composed usage answer for the same window, so a
  // top-N list can say how many people it leaves unnamed without a second request.
  const { usage } = useUsageStats({ from, to }, { scope: "org", enabled: maySee });
  const others = Math.max((usage?.active_users?.active ?? 0) - byUser.length, 0);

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
  const whole = others === 0;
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
          {person.full_name ?? person.email}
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
      key: "cost",
      kind: "number",
      value: whole ? (person) => Number(person.cost_usd) : undefined,
      header: t("cost"),
      align: "right",
      className: "pr-6",
      cell: (person) => (
        <span className="font-mono text-xs tabular-nums">
          {formatMoney(person.cost_usd, locale)}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-2 pb-4">
      <DataTable<PersonUsageRow>
        columns={columns}
        rows={byUser}
        getRowKey={(person) => person.user_id}
        empty={t("nobodyHasRunAnything")}
      />
      {others > 0 ? (
        <p className="text-muted-foreground px-6 text-xs">
          {t("othersRanAgents", { count: others })}
        </p>
      ) : null}
      <p className="text-muted-foreground px-6 text-xs">{t("perPersonDisclosure")}</p>
    </div>
  );
}
