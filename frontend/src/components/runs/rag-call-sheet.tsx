"use client";

import Image from "next/image";
import { useLocale, useTranslations } from "next-intl";

import { CopyButton } from "@/components/chat/copy-button";
import { useMoney } from "@/components/providers/currency-provider";
import { ErrorState, LoadingState } from "@/components/states";
import { Sheet, SheetClose, SheetContent, SheetHeader, SheetTitle } from "@/components/ui";
import { DetailList, DetailRow } from "@/components/ui/detail-sheet";
import { JsonView } from "@/components/ui/json-view";
import { useRagDetail } from "@/hooks/use-rag-activity";
import { formatDateTimeSeconds } from "@/lib/utils";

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

/** One model call for retrieval or a summary: what it was sent and what it answered. */
export function RagCallSheet({ id, close }: { id: string; close: () => void }) {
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
