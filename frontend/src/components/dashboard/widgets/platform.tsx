"use client";

import { useLocale, useTranslations } from "next-intl";

import { Figure } from "@/components/ui";

import { useAdminStats } from "@/hooks";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Deployment-wide counts. The one strip an org admin never sees. */
export function PlatformWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.platform");
  const locale = useLocale();
  const { stats, isLoading, error, refetch } = useAdminStats();

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton variant="metrics" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : !stats || !stats.total_organizations ? (
        <WidgetEmptyBody title={t("empty.title")} description={t("empty.description")} />
      ) : (
        // Four figures in one row from a half-width card up: a summary card
        // that scrolls inside itself hides half of what it summarises.
        <div className="grid flex-1 grid-cols-2 content-center gap-5 @min-[26rem]/widget:grid-cols-4">
          {(
            [
              ["organizations", stats.total_organizations, null],
              ["users", stats.total_users, t("active24h", { count: stats.active_users_24h ?? 0 })],
              ["agents", stats.total_agents, null],
              [
                "conversations",
                stats.total_conversations,
                // The one figure the deleted admin Overview had that this card
                // did not, and it is a caption rather than a fifth column: the
                // card is two rows tall because four counters with no series
                // behind them fill exactly that, and messages is to
                // conversations what active-24h is to users (#922).
                t("messages", { count: stats.total_messages ?? 0 }),
              ],
            ] as const
          ).map(([key, value, sub]) => (
            <Figure
              key={key}
              label={t(key)}
              value={(value ?? 0).toLocaleString(locale)}
              caption={sub ?? undefined}
            />
          ))}
        </div>
      )}
    </WidgetFrame>
  );
}
