"use client";

import { useMoney } from "@/components/providers/currency-provider";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { GroupIcon } from "@/components/groups/group-icon";
import { useGroupSpend } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { useOrgStore } from "@/stores";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CapMeter } from "./spend";
import type { DashboardWidgetProps } from "./types";

/** As many departments as an `r2` card holds without scrolling. */
const SHOWN = 4;

/**
 * What each department's people ran this month, against the department's cap
 * (#2072). Calendar month like the other budget card, whatever the period
 * filter says, because a cap is monthly. A person in two departments counts in
 * both, so the rows are not a split of the bill and no total is drawn.
 */
export function DepartmentSpendWidget({ title, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.department-spend");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { spend, isLoading, error, refetch } = useGroupSpend(orgId);
  const rows = (spend?.items ?? []).slice(0, SHOWN);

  return (
    <WidgetFrame title={title} seeAll={ROUTES.GROUPS} seeAllLabel={t("all")} options={options}>
      {isLoading ? (
        <WidgetSkeleton shape="rank" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : rows.length === 0 ? (
        <WidgetEmpty widget="department-spend" />
      ) : (
        <ul>
          {rows.map((row) => {
            const cap = row.monthly_budget_usd === null ? null : Number(row.monthly_budget_usd);
            const used = Number(row.spent_usd);
            return (
              <li key={row.group_id} className="py-2">
                <div className="flex min-h-9 items-center gap-3 text-sm">
                  <GroupIcon icon={row.icon} className="size-7 [&_svg]:size-4" />
                  <Link
                    href={ROUTES.GROUP_DETAIL(row.group_id)}
                    className="min-w-0 flex-1 truncate font-medium hover:underline"
                  >
                    {row.name}
                  </Link>
                  <span className="text-muted-foreground shrink-0 tabular-nums">
                    {cap === null
                      ? formatMoney(used, locale)
                      : t("ofCap", {
                          spent: formatMoney(used, locale),
                          cap: formatMoney(cap, locale),
                        })}
                  </span>
                </div>
                {cap === null ? null : <CapMeter used={used} cap={cap} className="mt-1" />}
              </li>
            );
          })}
        </ul>
      )}
    </WidgetFrame>
  );
}
