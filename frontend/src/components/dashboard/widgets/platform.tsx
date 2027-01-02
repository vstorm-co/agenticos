"use client";

import { Bot, Building2, MessageSquare, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useAdminStats } from "@/hooks";
import { CardRows } from "../primitives/card-rows";
import { Tile } from "../primitives/status-list";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** How much of everything the deployment holds, over every organization in it. */
export function PlatformWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.platform");
  const locale = useLocale();
  const { stats, isLoading, error, refetch } = useAdminStats();

  const rows = stats
    ? ([
        ["users", Users, stats.total_users, t("active24h", { count: stats.active_users_24h ?? 0 })],
        ["organizations", Building2, stats.total_organizations, undefined],
        ["agents", Bot, stats.total_agents, undefined],
        [
          "conversations",
          MessageSquare,
          stats.total_conversations,
          t("messages", { count: stats.total_messages ?? 0 }),
        ],
      ] as const)
    : [];

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : !stats?.total_organizations ? (
        <WidgetEmpty widget="platform" />
      ) : (
        <CardRows
          rows={rows.map(([key, Icon, value, sub]) => ({
            id: key,
            mark: (
              <Tile>
                <Icon aria-hidden />
              </Tile>
            ),
            title: t(key),
            sub,
            end: (
              <span className="text-foreground text-lg font-semibold tracking-tight">
                {(value ?? 0).toLocaleString(locale)}
              </span>
            ),
          }))}
        />
      )}
    </WidgetFrame>
  );
}
