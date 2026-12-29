"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { AnimatedAmount } from "@/components/ui";
import type { UsageStats } from "@/types/stats";
import { CardFigure } from "../primitives/card-figure";
import { DayBars } from "../primitives/day-bars";
import { UsageTabs, useUsageBars } from "../usage-tabs";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/**
 * The person's own period. In a third of the page it is what it cost and when;
 * wider, the same three figures the organization's summary leads with.
 */
export function MySummaryWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      <UsageBody widget="my-summary" period={period} options={options} scope="own">
        {(usage) => (
          <>
            <div className="flex flex-1 flex-col @min-[34rem]/widget:hidden">
              <MyCosts usage={usage} period={period} />
            </div>
            <div className="hidden flex-1 flex-col @min-[34rem]/widget:flex">
              <UsageTabs usage={usage} />
            </div>
          </>
        )}
      </UsageBody>
    </WidgetFrame>
  );
}

function MyCosts({ usage, period }: { usage: UsageStats; period: DashboardWidgetProps["period"] }) {
  const t = useTranslations("dashboard.period");
  const tTabs = useTranslations("dashboard.usageTabs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const spent = useUsageBars(usage)("spent");
  return (
    <>
      <CardFigure
        value={
          <AnimatedAmount
            value={usage.cost?.period_usd}
            label={formatMoney(usage.cost?.period_usd, locale)}
          />
        }
      >
        {period.preset === "custom" ? null : t(period.preset)}
      </CardFigure>
      <DayBars
        className="mt-4 min-h-32 flex-1"
        label={tTabs("spent")}
        bars={spent}
        axis={false}
        whole={false}
        format={(value) => formatMoney(value, locale)}
      />
    </>
  );
}
