"use client";

import { useLocale, useTranslations } from "next-intl";

import { cardRunsHref } from "@/lib/runs/filter-params";
import { WidgetFrame } from "../widget-frame";
import { CardFigure } from "../primitives/card-figure";
import { Meter } from "@/components/ui/meter";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/**
 * Adoption as a count, deliberately not a table of names: "14 of 23 members
 * ran an agent" answers the steward's question without shipping a
 * surveillance table. Anonymous widget visitors carry no user and are not
 * counted as people.
 */
export function ActiveUsersWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.active-users");
  const locale = useLocale();

  return (
    <WidgetFrame
      title={title}
      seeAll={cardRunsHref({ period, card: options, filters: { source: "person" } })}
      options={options}
    >
      <UsageBody widget="active-users" period={period} options={options}>
        {(usage) => {
          const active = usage.active_users?.active ?? 0;
          const members = usage.active_users?.total_members ?? 0;
          return (
            <>
              <CardFigure value={active.toLocaleString(locale)}>
                {t("ofMembers", { total: members })}
              </CardFigure>
              <Meter
                share={members > 0 ? active / members : 0}
                label={t("subline")}
                className="mt-4"
              />
              <p className="text-muted-foreground mt-2 text-xs">{t("subline")}</p>
            </>
          );
        }}
      </UsageBody>
    </WidgetFrame>
  );
}
