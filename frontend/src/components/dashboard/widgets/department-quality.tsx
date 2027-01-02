"use client";

import { useLocale, useTranslations } from "next-intl";

import { GroupIcon } from "@/components/groups/group-icon";
import { useGroupsQuality } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { useOrgStore } from "@/stores";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { formatShare } from "../format";
import { BarList } from "../primitives/bar-list";
import { useEverRan } from "./usage-body";
import type { DashboardWidgetProps } from "./types";

/** As many departments as an `r3` card holds without scrolling. */
const SHOWN = 4;

/**
 * How each department's people rated answers in the period, least helpful first
 * (#2101) - the organization's quality card split the way its spend card is.
 * Green and red are the helpful and not-helpful shares - meaning, not decoration.
 */
export function DepartmentQualityWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.department-quality");
  const locale = useLocale();
  const ran = useEverRan(period);
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { quality, isLoading, error, refetch } = useGroupsQuality(orgId, {
    from: period.from,
    to: period.to,
  });
  const rows = (quality?.items ?? []).slice(0, SHOWN);

  return (
    <WidgetFrame title={title} seeAll={ROUTES.GROUPS} seeAllLabel={t("all")} options={options}>
      {isLoading ? (
        <WidgetSkeleton shape="rank" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : rows.length === 0 ? (
        <WidgetEmpty widget="department-quality" period={ran} />
      ) : (
        <BarList
          items={rows.map((row) => {
            const share = row.likes / (row.likes + row.dislikes);
            return {
              label: row.name,
              value: share,
              display: formatShare(share, locale),
              icon: <GroupIcon icon={row.icon} className="size-7 [&_svg]:size-4" />,
              href: ROUTES.GROUP_DETAIL(row.group_id),
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
