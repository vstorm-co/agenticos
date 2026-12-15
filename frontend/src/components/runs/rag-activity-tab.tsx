"use client";

import Image from "next/image";
import { useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { CircleCheck, CircleAlert, Database } from "lucide-react";

import { ExportMenu } from "@/components/runs/export-menu";
import { Perm } from "@/types/permissions";
import { CopyButton } from "@/components/chat/copy-button";
import { useMoney } from "@/components/providers/currency-provider";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  DataTable,
  type Column,
  ListCardEmpty,
  ListCardFootRow,
  PaginationBar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetClose,
} from "@/components/ui";
import { DetailList, DetailRow } from "@/components/ui/detail-sheet";
import { JsonView } from "@/components/ui/json-view";
import { useRagActivity, useRagDetail, RAG_PAGE_SIZE } from "@/hooks/use-rag-activity";
import { formatDateTimeSeconds } from "@/lib/utils";
import { ragOperations, type RagCall, type RagOperation } from "@/types/rag-activity";

function ExchangePart({
  title,
  value,
  vectors = false,
}: {
  title: string;
  value: unknown;
  vectors?: boolean;
}) {
  let picture: string | null = null;
  let content = value;
  if (
    value &&
    typeof value === "object" &&
    "image" in value &&
    typeof value.image === "string" &&
    /^data:image\/(png|jpeg|gif|webp);base64,/.test(value.image)
  ) {
    const { image, ...rest } = value;
    picture = image;
    content = rest;
  }
  return (
    <section className="min-w-0">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{title}</h3>
        <CopyButton
          text={typeof value === "string" ? value : JSON.stringify(value)}
          label={title}
        />
      </div>
      {picture && (
        <Image
          src={picture}
          unoptimized
          width={800}
          height={600}
          alt={title}
          className="mb-3 max-h-[45vh] w-full rounded-lg border object-contain"
        />
      )}
      {typeof content === "string" ? (
        <p className="text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">
          {content}
        </p>
      ) : (
        <JsonView
          value={content}
          initialDepth={vectors ? 1 : 2}
          className="bg-muted/40 min-w-0 overflow-auto rounded-lg border p-3"
        />
      )}
    </section>
  );
}

function RagCallSheet({ id, close }: { id: string; close: () => void }) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();
  const { data: call, isError, refetch } = useRagDetail(id);
  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <SheetContent side="right" className="w-full sm:w-[42rem]">
        <SheetHeader>
          <SheetTitle>{call ? t(`rag.${call.operation}`) : t("rag.title")}</SheetTitle>
          <SheetClose onClick={close} />
        </SheetHeader>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4 sm:p-5">
          {isError ? (
            <ErrorState
              title={t("rag.loadError")}
              cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
            />
          ) : !call ? (
            <LoadingState variant="skeleton-table" rows={4} columns={2} />
          ) : (
            <>
              <div className="min-w-0">
                <p className="text-sm font-semibold break-words">{call.model}</p>
                <p className="text-muted-foreground text-xs">
                  {call.provider} · {formatDateTimeSeconds(call.started_at, locale)}
                </p>
                {call.document_name && (
                  <p className="mt-2 text-sm break-words">{call.document_name}</p>
                )}
              </div>
              <DetailList>
                <DetailRow label={t("status")}>
                  {call.error ? (
                    <span className="text-destructive">{call.error}</span>
                  ) : (
                    t("rag.success")
                  )}
                </DetailRow>
                <DetailRow label={t("took")}>
                  {call.duration_ms.toLocaleString(locale)} ms
                </DetailRow>
                <DetailRow label={t("inputTokenInput")}>
                  {call.input_tokens?.toLocaleString(locale) ?? "—"}
                </DetailRow>
                <DetailRow label={t("inputTokenOutput")}>
                  {call.output_tokens?.toLocaleString(locale) ?? "—"}
                </DetailRow>
                <DetailRow label={t("cost")}>
                  {call.cost_usd === null ? "—" : money.format(call.cost_usd, locale)}
                </DetailRow>
              </DetailList>
              {call.truncated && (
                <p role="status" className="text-muted-foreground text-xs">
                  {t("rag.truncated")}
                </p>
              )}
              {call.request !== null && (
                <ExchangePart title={t("standaloneRequest")} value={call.request} />
              )}
              {call.response !== null && (
                <ExchangePart
                  title={t("standaloneResponse")}
                  value={call.response}
                  vectors={Array.isArray(call.response)}
                />
              )}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

export function RagActivityTab({
  periodControl,
  from,
  to,
}: {
  periodControl: ReactNode;
  from: string;
  to: string;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();
  const [operation, setOperation] = useState<RagOperation | "all">("all");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const { data, isLoading, isError, refetch } = useRagActivity(from, to, operation, page);
  const columns: Column<RagCall>[] = [
    {
      key: "operation",
      header: t("rag.operation"),
      cell: (row) => (
        <div className="flex min-w-0 items-center gap-2.5">
          {row.error ? (
            <CircleAlert aria-label={row.error} className="text-destructive size-4 shrink-0" />
          ) : (
            <CircleCheck aria-label={t("rag.success")} className="text-success size-4 shrink-0" />
          )}
          <div className="min-w-0">
            <p className="truncate font-medium">
              {t(`rag.${row.operation}`)}
              {row.input_count > 1 && (
                <span className="text-muted-foreground ms-2 text-xs tabular-nums">
                  ×{row.input_count}
                </span>
              )}
            </p>
            {row.document_name && (
              <p
                className="text-muted-foreground max-w-64 truncate text-xs"
                title={row.document_name}
              >
                {row.document_name}
              </p>
            )}
            <p className="text-muted-foreground truncate text-xs sm:hidden">{row.model}</p>
          </div>
        </div>
      ),
    },
    {
      key: "model",
      header: t("model"),
      hideBelow: "sm",
      cell: (row) => (
        <div className="max-w-60">
          <p className="truncate" title={row.model}>
            {row.model}
          </p>
          <p className="text-muted-foreground truncate text-xs">{row.provider}</p>
        </div>
      ),
    },
    {
      key: "started",
      header: t("started"),
      cell: (row) => (
        <time className="text-muted-foreground text-xs tabular-nums" dateTime={row.started_at}>
          {formatDateTimeSeconds(row.started_at, locale)}
        </time>
      ),
    },
    {
      key: "duration",
      header: t("took"),
      align: "right",
      hideBelow: "md",
      cell: (row) => (
        <span className="whitespace-nowrap tabular-nums">
          {row.duration_ms.toLocaleString(locale)} ms
        </span>
      ),
    },
    {
      key: "tokens",
      header: t("tokens"),
      align: "right",
      hideBelow: "lg",
      cell: (row) =>
        row.input_tokens === null && row.output_tokens === null
          ? "—"
          : ((row.input_tokens ?? 0) + (row.output_tokens ?? 0)).toLocaleString(locale),
    },
    {
      key: "cost",
      header: t("cost"),
      align: "right",
      hideBelow: "md",
      cell: (row) => (row.cost_usd === null ? "—" : money.format(row.cost_usd, locale)),
    },
  ];
  return (
    <Card className="flex min-h-0 flex-1 flex-col">
      <CardHeader className="shrink-0 flex-row flex-wrap items-center gap-2 space-y-0 border-b px-4 py-3 sm:px-5">
        <CardTitle className="sr-only">{t("rag.title")}</CardTitle>
        {periodControl}
        <Select
          value={operation}
          onValueChange={(value) => {
            setOperation(ragOperations.find((op) => op === value) ?? "all");
            setPage(0);
          }}
        >
          <SelectTrigger size="sm" className="w-auto" aria-label={t("rag.operation")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">{t("rag.all")}</SelectItem>
            {ragOperations.map((op) => (
              <SelectItem key={op} value={op}>
                {t(`rag.${op}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <ExportMenu
          permission={Perm.runsView}
          endpoint="/runs/rag/export"
          kind="model_calls"
          params={operation === "all" ? undefined : { operation }}
          rangeParams={{ from: "started_from", to: "started_to" }}
          range={{ from, to }}
        />
        <p className="text-muted-foreground w-full text-xs">{t("rag.accounting")}</p>
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col p-0">
        {isError ? (
          <ErrorState
            title={t("rag.loadError")}
            cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
            className="m-5"
          />
        ) : isLoading || !data ? (
          <LoadingState variant="skeleton-table" rows={6} columns={6} className="m-5" />
        ) : data.total === 0 ? (
          <ListCardEmpty icon={Database} title={t("rag.empty")} description={t("rag.hint")} />
        ) : (
          <>
            <DataTable<RagCall>
              rows={data.items}
              columns={columns}
              getRowKey={(row) => row.id}
              onRowClick={(row) => setSelected(row.id)}
              isRowActive={(row) => selected === row.id}
              fillHeight
              className="rounded-none border-0 bg-transparent max-sm:[&_table]:table-fixed"
            />
            <ListCardFootRow className="shrink-0">
              <PaginationBar
                page={page}
                pageSize={RAG_PAGE_SIZE}
                total={data.total}
                onPage={setPage}
              />
            </ListCardFootRow>
          </>
        )}
      </CardContent>
      {selected && <RagCallSheet id={selected} close={() => setSelected(null)} />}
    </Card>
  );
}
