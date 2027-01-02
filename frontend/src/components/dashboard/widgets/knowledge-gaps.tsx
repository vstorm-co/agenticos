"use client";

import { useTranslations } from "next-intl";

import { useKnowledgeGaps } from "@/hooks/use-knowledge-gaps";
import { ROUTES } from "@/lib/constants";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CardRows } from "../primitives/card-rows";
import type { DashboardWidgetProps } from "./types";

/** How many a card lists; each knowledge base's own tab has the rest. */
const SHOWN = 4;

/**
 * The open topics asked most often, across every knowledge base the caller
 * reads - what agents went looking for and did not find - above how many each
 * knowledge base holds. Each row opens the knowledge base it belongs to, on its
 * gaps tab.
 */
export function KnowledgeGapsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.knowledge-gaps");
  const { topics, isLoading, error, refetch } = useKnowledgeGaps(
    { kind: "organization" },
    { status: "open", limit: SHOWN },
  );

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : topics.length === 0 ? (
        <WidgetEmpty widget="knowledge-gaps" />
      ) : (
        <CardRows
          rows={topics.map((topic) => ({
            id: topic.id,
            title: topic.label,
            sub: `${topic.knowledge_base_name} · ${t("asked", { count: topic.question_count })}`,
            href: `${ROUTES.RAG}/${topic.knowledge_base_id}?tab=gaps`,
          }))}
        />
      )}
    </WidgetFrame>
  );
}
