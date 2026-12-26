"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { FileText, Library } from "lucide-react";

import { AddToAgent } from "@/components/agents/add-to-agent";
import { Badge, Button } from "@/components/ui";
import { useKnowledgeResult } from "@/hooks/use-knowledge-result";
import { ROUTES } from "@/lib/constants";
import {
  ResultCard,
  ResultFooter,
  ResultHeader,
  ResultMark,
  ResultRow,
  ResultRows,
} from "./result-card";
import { ResultGate } from "./result-gate";
import { UsedBy } from "./used-by";

/** A knowledge base the turn made or filled, with how far each file has been read. */
export function KnowledgeResult({ id, title }: { id: string; title: string | null }) {
  const t = useTranslations("chat.resultCards");
  const filesText = useTranslations("chat.files");
  const { base, files, total, isLoading, error, refetch, filesFailed, refetchFiles } =
    useKnowledgeResult(id);
  return (
    <ResultGate
      data={base}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={title}
      href={ROUTES.RAG_DETAIL(id)}
    >
      {(kb) => (
        <ResultCard label={kb.name}>
          <ResultHeader
            mark={<ResultMark icon={Library} />}
            title={kb.name}
            subtitle={filesFailed ? undefined : t("knowledge.files", { count: total })}
            action={
              <Button asChild size="sm" variant="secondary">
                <Link href={ROUTES.RAG_DETAIL(kb.id)}>{t("knowledge.open")}</Link>
              </Button>
            }
          />
          {filesFailed && (
            <ResultRows>
              <ResultRow className="text-muted-foreground">
                <span className="min-w-0 flex-1">{filesText("loadFailed")}</span>
                <Button size="sm" variant="ghost" onClick={() => void refetchFiles()}>
                  {t("retry")}
                </Button>
              </ResultRow>
            </ResultRows>
          )}
          {files.length > 0 && (
            <ResultRows>
              {files.map((file) => (
                <ResultRow key={file.id}>
                  <FileText className="text-muted-foreground size-4 shrink-0" aria-hidden />
                  <span className="min-w-0 flex-1 truncate" title={file.filename}>
                    {file.filename}
                  </span>
                  <FileState status={file.status} />
                </ResultRow>
              ))}
              {total > files.length && (
                <ResultRow className="text-muted-foreground min-h-0 text-[13px]">
                  {t("knowledge.more", { count: total - files.length })}
                </ResultRow>
              )}
            </ResultRows>
          )}
          <ResultFooter>
            <span className="min-w-0 flex-1 max-sm:basis-full">
              <UsedBy agents={kb.used_by ?? []} />
            </span>
            <AddToAgent
              resource={{ kind: "collection", id: kb.id }}
              name={kb.name}
              has={kb.used_by?.map((agent) => agent.id)}
            />
          </ResultFooter>
        </ResultCard>
      )}
    </ResultGate>
  );
}

function FileState({ status }: { status: string }) {
  const t = useTranslations("ragStatus");
  if (status === "done") return <Badge variant="success">{t("done")}</Badge>;
  if (status === "error") return <Badge variant="destructive">{t("error")}</Badge>;
  if (status === "cancelled") return <Badge variant="outline">{t("cancelled")}</Badge>;
  if (status === "stored") return <Badge variant="outline">{t("stored")}</Badge>;
  return <Badge variant="secondary">{t("processing")}</Badge>;
}
