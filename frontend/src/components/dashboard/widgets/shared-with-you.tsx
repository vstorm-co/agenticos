"use client";

import { useLocale, useTranslations } from "next-intl";

import { useSharedWithMeCounts } from "@/hooks";
import { WidgetFrame } from "../widget-frame";
import { Bot } from "lucide-react";
import {
  KnowledgeIcon as LibraryBig,
  SkillIcon as Waypoints,
} from "@/components/icons/product-icons";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { ROUTES } from "@/lib/constants";
import { CardRows } from "../primitives/card-rows";
import { Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

/**
 * What teammates deliberately shared with the caller, counted server-side
 * under the shared_with_me filter - never their own rows, never a page
 * counted client-side.
 */
export function SharedWithYouWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.shared-with-you");
  const locale = useLocale();
  const { counts, isLoading, error, refetch } = useSharedWithMeCounts();
  const empty = counts !== null && counts.agents + counts.collections + counts.skills === 0;

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : counts === null || empty ? (
        <WidgetEmpty widget="shared-with-you" />
      ) : (
        <CardRows
          rows={(
            [
              ["agents", counts.agents, Bot, ROUTES.AGENTS],
              ["collections", counts.collections, LibraryBig, ROUTES.RAG],
              ["skills", counts.skills, Waypoints, ROUTES.SKILLS],
            ] as const
          )
            .filter(([, value]) => value > 0)
            .map(([key, value, Icon, href]) => ({
              id: key,
              mark: (
                <Tile>
                  <Icon aria-hidden />
                </Tile>
              ),
              title: t(key),
              href,
              end: value.toLocaleString(locale),
            }))}
        />
      )}
    </WidgetFrame>
  );
}
