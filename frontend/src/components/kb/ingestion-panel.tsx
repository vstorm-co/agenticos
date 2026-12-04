"use client";

import type { ReactNode } from "react";
import { Lock, SlidersHorizontal } from "lucide-react";

import { Button } from "@/components/ui";
import {
  CHUNKING_STRATEGIES,
  LLAMAPARSE_TIERS,
  PDF_PARSERS,
  labelOf,
} from "@/lib/ingestion-config";
import type { KnowledgeBase } from "@/types";
import { useTranslations } from "next-intl";
import { ContextHelp } from "@/components/ui/context-help";

interface IngestionPanelProps {
  kb: KnowledgeBase;
  /** Absent when the caller may not write - the panel is then facts only. */
  onEdit?: () => void;
  /** Opens the provider dialog. Absent for the same reason as `onEdit`. */
  onEditEmbeddings?: () => void;
}

/**
 * What produced this collection.
 *
 * Stated rather than shown as controls, and read from the collection rather than
 * from any default: somebody looking at a set of answers needs to know what read
 * the documents behind them, and that question is asked far more often than the
 * settings are changed. The one control is the way to the form.
 *
 * The embedding model is the exception that proves the rule - it is here as a
 * fact and nowhere as a control, because it cannot be changed at all. Which
 * provider serves it can be, and is its own control: the line reads as one fact
 * and is two, one frozen by the vectors already stored and one not.
 */
export function IngestionPanel({ kb, onEdit, onEditEmbeddings }: IngestionPanelProps) {
  const t = useTranslations("kb");
  const config = kb.ingestion_config;

  return (
    // Named, so the facts inside are read as belonging to it rather than to the
    // page - and so a spec can ask this panel what it says.
    <section
      aria-labelledby="kb-ingestion-heading"
      className="border-border bg-card min-h-0 flex-1 rounded-xl border"
    >
      <div className="flex items-center justify-between gap-2 border-b px-4 py-3">
        <h2 id="kb-ingestion-heading" className="text-foreground text-sm font-semibold">
          {t("howDocumentsAreRead")}
        </h2>
        {onEdit && (
          <Button variant="outline" size="sm" onClick={onEdit}>
            <SlidersHorizontal className="h-4 w-4" />
            {t("edit")}
          </Button>
        )}
      </div>

      <dl className="divide-border divide-y">
        <Fact term={t("pdfParser")}>
          {labelOf(PDF_PARSERS, config.pdf_parser, t)}
          {config.pdf_parser === "llamaparse" &&
            ` · ${labelOf(LLAMAPARSE_TIERS, config.llamaparse_tier, t)}`}
          {config.pdf_parser === "liteparse" && ` · ${config.ocr_language.trim()}`}
          {config.pdf_parser === "docling" &&
            config.docling_ocr_languages.length > 0 &&
            ` · ${config.docling_ocr_languages.join("+")}`}
        </Fact>

        <Fact term={t("scannedPages")}>{config.ocr ? t("readAsImages") : t("notRead")}</Fact>

        <Fact term={t("chunking")}>
          {t("chunkingSummary", {
            size: config.chunk_size,
            overlap: config.chunk_overlap,
            strategy: labelOf(CHUNKING_STRATEGIES, config.chunking_strategy, t),
          })}
        </Fact>

        <Fact term={t("images")}>
          {config.describe_images ? t("describedByModelIndexed") : t("notDescribedPictureTable")}
        </Fact>

        {/*
          Last, and marked, because it is the only line here that no form can
          change. `PgVectorStore` writes `embedding vector(N)` once when the
          collection is made; two models of the same width write into different
          spaces that search would go on comparing and go on answering from.
        */}
        <Fact term={t("embeddings")} note={t("ingestionRecordedNote")}>
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="inline-flex items-center gap-1.5">
              <Lock className="text-muted-foreground h-3 w-3 shrink-0" aria-hidden />
              <span className="font-mono text-xs">{kb.embedding_model}</span>
              <span className="text-muted-foreground">
                {t("embeddingDimensions", { count: kb.embedding_dim })}
              </span>
            </span>
            <span className="text-muted-foreground text-xs">
              {t("servedBy", { provider: kb.embedding_provider })}
            </span>
            {onEditEmbeddings && (
              <Button
                variant="ghost"
                size="sm"
                className="h-6 px-2 text-xs"
                onClick={onEditEmbeddings}
              >
                {t("changeProvider")}
              </Button>
            )}
          </span>
        </Fact>
      </dl>
    </section>
  );
}

function Fact({ term, note, children }: { term: string; note?: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 px-4 py-3 sm:grid-cols-[10rem_1fr] sm:gap-4">
      {/* The note waits behind the term's mark: two lines of explanation under
          one fact outweighed every other row of the panel. */}
      <dt className="text-muted-foreground flex items-start gap-1 text-xs">
        {term}
        {note && (
          <span className="-my-1">
            <ContextHelp>{note}</ContextHelp>
          </span>
        )}
      </dt>
      <dd className="text-foreground min-w-0 text-sm">{children}</dd>
    </div>
  );
}
