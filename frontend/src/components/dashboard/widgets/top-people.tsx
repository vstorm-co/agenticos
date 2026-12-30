"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { usePeopleUsage, useUsageStats } from "@/hooks";
import Link from "next/link";

import { MemberIdentity } from "@/components/orgs/member-identity";
import { cardRunsHref, runsHref } from "@/lib/runs/filter-params";
import { timeAgo } from "@/lib/utils";
import type { PeopleWithoutUse, PersonUsageRow } from "@/types/stats";

import { WidgetFrame } from "../widget-frame";
import { Users } from "lucide-react";

import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** What fits a card. The rest are counted, not listed. */
const ROWS = 5;

/** Whether they used an agent themselves, rather than only had one work for them. */
function usedAnAgent(person: PersonUsageRow): person is PersonUsageRow & { last_run_at: string } {
  return person.last_run_at !== null;
}

interface OnlyWorkedForProps extends Pick<DashboardWidgetProps, "period" | "options"> {
  withoutUse: PeopleWithoutUse | null;
}

/**
 * How many people agents or the platform only worked for, and what that cost.
 *
 * It opens Spend by person, which names them - unless the card is narrowed to an
 * agent or a group, because that page answers for the whole organization.
 */
function OnlyWorkedFor({ withoutUse, period, options }: OnlyWorkedForProps) {
  const t = useTranslations("dashboard.widgets.top-people");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  if (!withoutUse?.people) return null;
  const line = t("withoutUse", {
    count: withoutUse.people,
    amount: formatMoney(Number(withoutUse.cost_usd), locale),
  });
  return (
    <p className="text-muted-foreground text-xs">
      {options?.agentId || options?.groupId ? (
        line
      ) : (
        <Link
          href={runsHref({ period, tab: "spend", by: "person" })}
          className="hover:text-foreground underline underline-offset-2"
        >
          {line}
        </Link>
      )}
    </p>
  );
}

/**
 * The names under the adoption count - who actually used this, and what it
 * cost them. The one card on the page that answers with people rather than
 * totals, which is why its description says how far the list reaches: the
 * gate is `runs:view`, held by builder and operator as well as the stewards.
 *
 * Ordered by runs. Sorted by cost the same rows would read as a league table,
 * and the question is adoption.
 */
export function TopPeopleWidget({ title, hint, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.top-people");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { byUser, withoutUse, isLoading, isStale, error, refetch } = usePeopleUsage(
    { from: period.from, to: period.to },
    { limit: ROWS, filter: { agentId: options?.agentId, groupId: options?.groupId } },
  );
  // The composed answer for this window is already in the cache - reading the
  // headcount from it costs no request and keeps this card and the count above
  // it from ever disagreeing.
  const { usage, isStale: countIsStale } = useUsageStats(
    { from: period.from, to: period.to },
    { filter: { agentId: options?.agentId, groupId: options?.groupId } },
  );
  const people = byUser.filter(usedAnAgent);
  const others = Math.max((usage?.active_users?.active ?? 0) - people.length, 0);

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={cardRunsHref({ period, card: options, filters: { source: "person" } })}
      options={options}
      isStale={isStale || countIsStale}
    >
      {isLoading ? (
        <WidgetSkeleton variant="table" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : people.length === 0 ? (
        <>
          <WidgetEmptyBody
            icon={Users}
            title={t("empty.title")}
            description={t("empty.description")}
          />
          <OnlyWorkedFor withoutUse={withoutUse} period={period} options={options} />
        </>
      ) : (
        <div className="flex h-full flex-col gap-3">
          <div className="-mx-1 overflow-x-auto px-1">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-muted-foreground border-foreground/8 border-b text-xs">
                  <th className="py-1.5 text-left font-medium">{t("columns.person")}</th>
                  <th className="py-1.5 pl-3 text-right font-medium">{t("columns.runs")}</th>
                  <th className="py-1.5 pl-3 text-right font-medium">{t("columns.cost")}</th>
                  {/* Not on a phone, where four columns cut the name to "ow…". */}
                  <th className="py-1.5 pl-3 text-right font-medium max-sm:hidden @[40rem]/widget:whitespace-nowrap">
                    {t("columns.lastUsed")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {people.map((person) => (
                  <tr key={person.user_id} className="border-foreground/8 border-b last:border-0">
                    {/* The same row the members table and the admin lists draw:
                        a face, the name, and the address under it when there is
                        one. A bare name cannot tell two colleagues apart, which
                        is the one thing a card of names owes its reader. */}
                    {/* The width left over goes to the name, which truncates last. */}
                    <td className="w-full max-w-0 py-1.5 pr-2">
                      {/* The runs behind the count beside it. Every row on this
                          page can reach its own slice now that Activity's
                          facets travel in the URL (#768). */}
                      <Link
                        href={runsHref({
                          period,
                          card: { agentId: options?.agentId, userId: person.user_id },
                        })}
                        className="rounded-sm hover:underline"
                      >
                        <MemberIdentity member={person} />
                      </Link>
                    </td>
                    <td className="text-foreground py-1.5 pl-3 text-right tabular-nums">
                      {person.runs}
                    </td>
                    <td className="text-foreground py-1.5 pl-3 text-right whitespace-nowrap tabular-nums">
                      {formatMoney(Number(person.cost_usd), locale)}
                      {Number(person.background_usd) > 0 ? (
                        // On one line, the longer translations leave a phone no room for the name.
                        <span className="text-muted-foreground ml-auto block w-max max-w-32 text-xs whitespace-normal @[40rem]/widget:max-w-none">
                          {t("platformWork", {
                            amount: formatMoney(Number(person.background_usd), locale),
                          })}
                        </span>
                      ) : null}
                    </td>
                    <td className="text-muted-foreground py-1.5 pl-3 text-right max-sm:hidden @[40rem]/widget:whitespace-nowrap">
                      {timeAgo(person.last_run_at, tTime, locale)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap justify-between gap-x-4 gap-y-1 empty:hidden">
            {others > 0 ? (
              <p className="text-muted-foreground text-xs">{t("others", { count: others })}</p>
            ) : null}
            <OnlyWorkedFor withoutUse={withoutUse} period={period} options={options} />
          </div>
        </div>
      )}
    </WidgetFrame>
  );
}
