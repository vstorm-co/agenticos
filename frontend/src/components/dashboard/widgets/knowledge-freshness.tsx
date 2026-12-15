"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { useSyncSources } from "@/hooks";
import { qk } from "@/lib/query-keys";
import { ragStatus } from "@/lib/rag-status";
import { timeAgo } from "@/lib/utils";
import { StatusList } from "../primitives/status-list";
import { WidgetFrame } from "../widget-frame";
import { RefreshCw } from "lucide-react";

import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";
import { listKnowledgeBases } from "@/lib/knowledge-bases";

/** Sync sources and how fresh their collections are; an archived base's sources wait, unlisted. */
export function KnowledgeFreshnessWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.knowledge-freshness");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const {
    sources: all,
    isLoading: sourcesLoading,
    error: sourcesError,
    refetch,
  } = useSyncSources();
  const knowledgeBases = useQuery({
    queryKey: qk.kb.list(),
    queryFn: listKnowledgeBases,
  });
  const bases = knowledgeBases.data ?? [];
  // Until the bases are read, an archived base's paused sources cannot be told apart.
  const isLoading = sourcesLoading || knowledgeBases.isLoading;
  const error = sourcesError ?? knowledgeBases.error;
  const archived = new Set(bases.filter((kb) => kb.archived_at).map((kb) => kb.id));
  const sources = all.filter(
    (source) => source.knowledge_base_id === null || !archived.has(source.knowledge_base_id),
  );

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody
          onRetry={() => {
            void refetch();
            void knowledgeBases.refetch();
          }}
        />
      ) : sources.length === 0 ? (
        <WidgetEmptyBody
          icon={RefreshCw}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <StatusList
          rows={sources.map((source) => {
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
