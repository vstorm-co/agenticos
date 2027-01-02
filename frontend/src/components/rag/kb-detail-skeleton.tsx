"use client";

import { PageLoading } from "@/components/states/page-loading";
import { ROUTES } from "@/lib/constants";
import { useTranslations } from "next-intl";
import { Skeleton } from "@/components/ui";
import { DocumentsTable } from "./documents-table";

const pending = () => {};

/** Reserve the collection header, tabs and the actual responsive document table. */
export function KBDetailSkeleton({
  tab = "documents",
  showGaps = false,
}: {
  tab?: "documents" | "search" | "sync" | "gaps";
  showGaps?: boolean;
}) {
  const t = useTranslations("pages.kb");
  return (
    <PageLoading
      section={{ label: t("knowledgeBases"), href: ROUTES.RAG }}
      actions={4}
      tabs={showGaps ? 4 : 3}
      className="flex min-w-0 flex-1 flex-col gap-4"
    >
      {tab === "documents" ? (
        <DocumentsTable
          kbId=""
          documents={[]}
          documentsTotal={0}
          page={0}
          pageSize={20}
          isLoading
          mayEdit={false}
          onPage={pending}
          onPreview={pending}
          onRemove={pending}
          onParse={async () => []}
          onRetry={() => Promise.resolve()}
          onChooseFiles={pending}
        />
      ) : (
        <div
          aria-hidden="true"
          className="border-border bg-card flex-1 space-y-6 rounded-xl border p-6"
        >
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-4 w-full max-w-lg" />
          <Skeleton className="h-32 w-full rounded-lg" />
        </div>
      )}
    </PageLoading>
  );
}
