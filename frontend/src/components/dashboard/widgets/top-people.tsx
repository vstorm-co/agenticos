"use client";

import { DataTable } from "@/components/ui/data-table";
import { useMoney } from "@/components/providers/currency-provider";

import { useLocale, useTranslations } from "next-intl";

import { usePeopleUsage, useUsageStats } from "@/hooks";
import Link from "next/link";

import { MemberIdentity } from "@/components/orgs/member-identity";
import { runsHref } from "@/lib/runs/filter-params";
import { timeAgo } from "@/lib/utils";

import { WidgetFrame } from "../widget-frame";
import { Users } from "lucide-react";

import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** What fits a card. The rest are counted, not listed. */
const ROWS = 6;

/**
 * The names under the adoption count - who actually used this, and what it
 * cost them. The one card on the page that answers with people rather than
 * totals, which is why its description says how far the list reaches: the
 * gate is `runs:view`, held by builder and operator as well as the stewards.
 *
 * Ordered by runs. Sorted by cost the same rows would read as a league table,
 * and the question is adoption.
 */
export function TopPeopleWidget({ title, hint, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.top-people");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { byUser, isLoading, error, refetch } = usePeopleUsage(
    { from: period.from, to: period.to },
    { limit: ROWS, filter: { agentId: options?.agentId, groupId: options?.groupId } },
  );
  // The composed answer for this window is already in the cache - reading the
  // headcount from it costs no request and keeps this card and the count above
  // it from ever disagreeing.
  const { usage } = useUsageStats(
    { from: period.from, to: period.to },
    { filter: { agentId: options?.agentId, groupId: options?.groupId } },
  );
  const others = Math.max((usage?.active_users?.active ?? 0) - byUser.length, 0);

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton variant="table" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : byUser.length === 0 ? (
        <WidgetEmptyBody
          icon={Users}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <div className="flex h-full flex-col gap-3">
          <DataTable
            dense
            rows={byUser}
            getRowKey={(person) => person.user_id}
            columns={[
              {
                key: "person",
                header: t("columns.person"),
                // The width left over goes to the name, which truncates last.
                className: "w-full max-w-0",
                // The runs behind the count beside it (#768).
                cell: (person) => (
                  <Link
                    href={runsHref({
                      period,
                      filters: { userId: person.user_id },
                      ...(options?.agentId ? { agentId: options.agentId } : {}),
                    })}
                    className="rounded-sm hover:underline"
                  >
                    <MemberIdentity member={person} />
                  </Link>
                ),
              },
              {
                key: "runs",
                header: t("columns.runs"),
                align: "right",
                cell: (person) => person.runs,
              },
              {
                key: "cost",
                header: t("columns.cost"),
                align: "right",
                cell: (person) => formatMoney(Number(person.cost_usd), locale),
              },
              {
                key: "lastRun",
                header: t("columns.lastRun"),
                align: "right",
                // Not on a phone, where four columns cut the name to "ow…".
                hideBelow: "sm",
                className: "text-muted-foreground whitespace-nowrap",
                cell: (person) => timeAgo(person.last_run_at, tTime, locale),
              },
            ]}
          />
          {others > 0 ? (
            <p className="text-muted-foreground text-xs">{t("others", { count: others })}</p>
          ) : null}
        </div>
      )}
    </WidgetFrame>
  );
}
