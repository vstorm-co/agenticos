"use client";

import { UsageTabs } from "../usage-tabs";
import { WidgetFrame } from "../widget-frame";
import type { DashboardWidgetProps } from "./types";
import { UsageBody } from "./usage-body";

/** The page's lead: runs, how many finished and what they cost, each over one chart. */
export function SummaryWidget({ title, period, options }: DashboardWidgetProps) {
  return (
    <WidgetFrame title={title} options={options} untitled>
      <UsageBody widget="summary" period={period} options={options}>
        {(usage) => <UsageTabs usage={usage} />}
      </UsageBody>
    </WidgetFrame>
  );
}
