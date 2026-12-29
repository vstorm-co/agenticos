"use client";

import { useLocale, useTranslations } from "next-intl";

import { WidgetFrame } from "../widget-frame";
import { CardFigure } from "../primitives/card-figure";
import { RunBars } from "./runs";
import { UsageBody } from "./usage-body";
import type { DashboardWidgetProps } from "./types";

/**
 * The caller's own runs - scope=own, open to every role. The pending line
 * answers "why is my agent stuck" for someone who cannot see the approval
 * queue; deciding stays behind approvals:decide, so there is no button here.
 */
export function MyActivityWidget({ title, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-activity");
  const locale = useLocale();
  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      <UsageBody widget="my-activity" period={period} options={options} scope="own">
        {(usage) => (
          <>
            <CardFigure value={(usage.total_runs ?? 0).toLocaleString(locale)}>
              {t("unit")}
              {usage.pending_approvals ? (
                <span className="text-warning-ink text-xs">
                  {t("pending", { count: usage.pending_approvals })}
                </span>
              ) : null}
            </CardFigure>
            <RunBars usage={usage} />
          </>
        )}
      </UsageBody>
    </WidgetFrame>
  );
}
