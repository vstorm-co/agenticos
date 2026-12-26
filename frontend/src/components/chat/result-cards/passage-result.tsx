"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { FileIcon } from "@/components/files/file-icon";
import { usePageImage, useNear } from "@/components/kb/preview-pages";
import { SourceViewer } from "@/components/kb/source-viewer";
import { Button } from "@/components/ui";
import { useKnowledgeBaseFor } from "@/hooks/use-knowledge-bases";
import type { SourceItem } from "@/lib/chat-sources";
import { qk } from "@/lib/query-keys";
import { findKBDocument } from "@/lib/rag-api";
import type { KnowledgeBase } from "@/types/knowledge-base";
import { MarkdownContent } from "../markdown-content";
import { ResultCard, ResultFooter, ResultHeader } from "./result-card";

/** The passage an answer rests on, beside the page it stands on. */
export function PassageResult({ source }: { source: SourceItem }) {
  // A base the reader may not open has no file to show them: the sources stay a list.
  const base = useKnowledgeBaseFor()(source.collection);
  return base ? <PassageCard source={source} base={base} /> : null;
}

function PassageCard({ source, base }: { source: SourceItem; base: KnowledgeBase }) {
  const t = useTranslations("chat.resultCards");
  const [open, setOpen] = useState(false);
  const page = source.page ?? null;
  return (
    <ResultCard label={source.title}>
      <ResultHeader
        mark={
          <span className="bg-muted text-foreground/70 grid size-9 shrink-0 place-items-center rounded-lg">
            <FileIcon name={source.title} className="size-4.5" />
          </span>
        }
        title={source.title}
        subtitle={page === null ? base.name : t("passage.where", { page, base: base.name })}
      />
      <div className="flex gap-4 border-t p-4">
        {page !== null && <PagePicture kbId={base.id} filename={source.title} page={page} />}
        <blockquote className="border-warning min-w-0 flex-1 self-start border-l-2 pl-3 text-sm leading-relaxed">
          <div className="line-clamp-6 [&_h1]:text-sm [&_h2]:text-sm [&_h3]:text-sm [&_p]:mb-1.5">
            <MarkdownContent content={source.content ?? ""} bareCode inertImages />
          </div>
        </blockquote>
      </div>
      <ResultFooter>
        <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
          {t("passage.open")}
        </Button>
      </ResultFooter>
      {open && (
        <SourceViewer
          cited={{ kbId: base.id, filename: source.title, page: source.page }}
          onClose={() => setOpen(false)}
        />
      )}
    </ResultCard>
  );
}

/** Drawn only for a PDF whose original is stored; any other file is its words alone. */
function PagePicture({ kbId, filename, page }: { kbId: string; filename: string; page: number }) {
  const t = useTranslations("kb");
  const ref = useRef<HTMLDivElement>(null);
  const near = useNear(ref);
  const { data: document } = useQuery({
    queryKey: qk.kb.documentNamed(kbId, filename),
    queryFn: () => findKBDocument(kbId, filename),
    enabled: near,
    retry: false,
  });
  const drawable = document?.has_file === true && document.filetype === "pdf";
  const url = usePageImage(kbId, document?.id ?? "", page, drawable);
  return (
    <div ref={ref} className={url ? "w-28 shrink-0 max-sm:w-20" : "w-0"}>
      {url && (
        // eslint-disable-next-line @next/next/no-img-element -- a blob address, already the drawn size
        <img
          src={url}
          alt={t("previewPageImage", { number: page })}
          className="w-full rounded-md border bg-white"
        />
      )}
    </div>
  );
}
