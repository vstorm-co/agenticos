"use client";

import { useLocale, useTranslations } from "next-intl";

import { useSyncSources } from "@/hooks";
import { ragStatus } from "@/lib/rag-status";
import { timeAgo } from "@/lib/utils";
import { StatusList } from "../primitives/status-list";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Sync sources and how fresh their collections are. */
export function KnowledgeFreshnessWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.knowledge-freshness");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { sources, isLoading, error, refetch } = useSyncSources();

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : sources.length === 0 ? (
        <WidgetEmpty widget="knowledge-freshness" />
      ) : (
        <StatusList
          next="knowledge-freshness"
          rows={sources.slice(0, 4).map((source) => {
            const failing = ragStatus(source.last_sync_status ?? "").tone === "failure";
            return {
              id: source.id,
              label: source.name,
              sub: failing
                ? (source.last_error ?? undefined)
                : source.last_sync_at
                  ? t("synced", { ago: timeAgo(source.last_sync_at, tTime, locale) })
                  : t("neverSynced"),
              pill: failing ? t("failing") : t("fresh"),
              tone: failing ? ("err" as const) : ("ok" as const),
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
