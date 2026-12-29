"use client";

import { useTranslations } from "next-intl";

import { useEventSources } from "@/hooks/use-event-sources";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { Webhook } from "lucide-react";
import { ROUTES } from "@/lib/constants";
import { StatusList } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

export function EventSourcesWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.event-sources");
  const { data, isLoading, error, refetch } = useEventSources();
  const sources = data?.items ?? [];

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : sources.length === 0 ? (
        <WidgetEmpty widget="event-sources" />
      ) : (
        <StatusList
          next="event-sources"
          rows={sources.slice(0, 4).map((source) => ({
            id: source.id,
            label: source.name,
            href: ROUTES.EVENT_SOURCES,
            icon: <Webhook aria-hidden />,
            pill: t(source.is_active ? "active" : "paused"),
            tone: source.is_active ? "ok" : "neutral",
          }))}
        />
      )}
    </WidgetFrame>
  );
}
