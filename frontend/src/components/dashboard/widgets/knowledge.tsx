"use client";

import { useTranslations } from "next-intl";

import { useKnowledgeBases } from "@/hooks";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { LibraryBig } from "lucide-react";
import { ROUTES } from "@/lib/constants";
import { CardRows } from "../primitives/card-rows";
import { StatusWord, Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/**
 * What the agents can actually read.
 *
 * `knowledge-freshness` answers whether a *sync source* has stopped bringing
 * documents in; this answers whether the documents that arrived ever finished
 * being indexed. A collection can be perfectly fresh and hold two hundred
 * documents nothing can retrieve, because parsing failed on every one of them
 * - and until this card, the only place that showed was inside the collection.
 *
 * `document_count` counts everything tracked, including rows still parsing and
 * rows that failed; `indexed_count` is how many finished. The gap between them
 * is the number worth a reader's attention, so it is the one drawn in the
 * warning tone rather than left for them to subtract.
 */
export function KnowledgeWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.knowledge");
  const { kbs, isLoading, listError, fetchKBs } = useKnowledgeBases();

  if (isLoading) {
    return (
      <WidgetFrame title={title} seeAll={seeAll} options={options}>
        <WidgetSkeleton shape="bars" />
      </WidgetFrame>
    );
  }

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {listError ? (
        <WidgetErrorBody onRetry={fetchKBs} />
      ) : kbs.length === 0 ? (
        <WidgetEmpty widget="knowledge" />
      ) : (
        <CardRows
          next="knowledge"
          rows={kbs.slice(0, SHOWN).map((kb) => {
            const waiting = kb.document_count - kb.indexed_count;
            return {
              id: kb.id,
              mark: (
                <Tile>
                  <LibraryBig aria-hidden />
                </Tile>
              ),
              title: kb.name,
              sub: t("documentCount", { count: kb.document_count }),
              href: `${ROUTES.RAG}/${kb.id}`,
              end:
                waiting > 0 ? (
                  <StatusWord tone="warn">{t("notIndexed", { count: waiting })}</StatusWord>
                ) : kb.document_count > 0 ? (
                  <StatusWord tone="ok">{t("ready")}</StatusWord>
                ) : null,
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
