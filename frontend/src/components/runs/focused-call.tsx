"use client";

import type { ReactNode } from "react";
import Image from "next/image";
import { useLocale, useTranslations } from "next-intl";
import { CornerLeftUp, Database, X } from "lucide-react";

import { RunStatusBadge } from "@/components/agents/status-badge";
import { CopyButton } from "@/components/chat/copy-button";
import { useMoney } from "@/components/providers/currency-provider";
import { RunFact, RunFacts } from "@/components/runs/run-facts";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { JsonView } from "@/components/ui/json-view";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useRagDetail } from "@/hooks/use-rag-activity";
import { formatDateTime, formatElapsed, timeAgo } from "@/lib/utils";
import type { RagDetail } from "@/types/rag-activity";

/** More pieces of a document than this read better folded than one under another. */
const READABLE_PIECES = 5;

/** The words in a recorded exchange, or none when it is not words a person reads. */
function readable(value: unknown): string[] {
  if (typeof value === "string") return value.trim() ? [value] : [];
  if (Array.isArray(value))
    return value.length <= READABLE_PIECES && value.every((each) => typeof each === "string")
      ? value
      : [];
  if (typeof value !== "object" || value === null) return [];
  if ("input" in value) return readable(value.input);
  return "prompt" in value ? readable(value.prompt) : [];
}

/** The picture a call was sent, apart from the rest of what it was sent. */
function pictured(value: unknown): { image: string | null; rest: unknown } {
  if (
    value &&
    typeof value === "object" &&
    "image" in value &&
    typeof value.image === "string" &&
    /^data:image\/(png|jpeg|gif|webp);base64,/.test(value.image)
  ) {
    const { image, ...rest } = value;
    return { image, rest };
  }
  return { image: null, rest: value };
}

function Picture({ src, alt }: { src: string; alt: string }) {
  return (
    <Image
      src={src}
      unoptimized
      width={800}
      height={600}
      alt={alt}
      className="max-h-[45vh] w-full rounded-lg border object-contain"
    />
  );
}

function Recorded({ value, depth = 2 }: { value: unknown; depth?: number }) {
  return typeof value === "string" ? (
    <p className="text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{value}</p>
  ) : (
    <JsonView
      value={value}
      initialDepth={depth}
      className="bg-muted/40 min-w-0 overflow-auto rounded-lg border p-3"
    />
  );
}

/** One side of the exchange, drawn the way a run's timeline draws a turn. */
function Turn({ label, about, value }: { label: string; about: string; value: unknown }) {
  const { image, rest } = pictured(value);
  const words = readable(rest);
  return (
    <li className="border-primary space-y-2 border-l-2 pl-4">
      <p className="text-xs">
        <span className="font-medium">{label}</span>{" "}
        <span className="text-muted-foreground ml-1">{about}</span>
      </p>
      {image && <Picture src={image} alt={label} />}
      {words.length > 0 ? (
        words.map((text, at) => <Recorded key={at} value={text} />)
      ) : (
        // An embedding answers with thousands of numbers: folded until asked for.
        <Recorded value={rest} depth={Array.isArray(rest) ? 1 : 2} />
      )}
    </li>
  );
}

/**
 * One model call for retrieval or a summary, in the panel an agent's run opens in:
 * the same header, figures and tabs, so Activity reads one way whichever row is open.
 */
export function FocusedCall({
  callId,
  onFocusRun,
  onClose,
}: {
  callId: string;
  onFocusRun: (runId: string | null) => void;
  onClose: () => void;
}) {
  const t = useTranslations("pages.runs");
  const { data: call, isError, refetch } = useRagDetail(callId);
  if (call && !isError) return <Call call={call} onFocusRun={onFocusRun} onClose={onClose} />;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="border-border flex items-center justify-between border-b px-4 py-3">
        <h2 className="text-sm font-medium">{t("runDetail")}</h2>
        <CloseButton onClose={onClose} />
      </div>
      {isError ? (
        <ErrorState
          title={t("rag.loadError")}
          cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
        />
      ) : (
        <LoadingState variant="skeleton-table" columns={6} rows={2} />
      )}
    </div>
  );
}

function CloseButton({ onClose }: { onClose: () => void }) {
  const t = useTranslations("pages.runs");
  return (
    <Button variant="ghost" size="icon-sm" aria-label={t("closeRunDetail")} onClick={onClose}>
      <X className="size-4" aria-hidden />
    </Button>
  );
}

function Call({
  call,
  onFocusRun,
  onClose,
}: {
  call: RagDetail;
  onFocusRun: (runId: string | null) => void;
  onClose: () => void;
}) {
  const t = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const money = useMoney();
  const turns = [
    {
      label: t("standaloneRequest"),
      about: formatDateTime(call.started_at, locale),
      value: call.request,
    },
    { label: t("standaloneResponse"), about: call.model, value: call.response },
  ].filter((turn) => turn.value !== null);
  const sent = pictured(call.request);
  const count = (tokens: number | null): ReactNode => tokens?.toLocaleString(locale) ?? "-";
  return (
    <Tabs defaultValue="timeline" className="flex h-full min-h-0 flex-col gap-0">
      <div key={call.id} className="run-detail-in shrink-0 space-y-3 border-b px-4 pt-4 pb-0">
        <div className="flex items-start gap-2">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="flex items-center gap-2 text-sm font-medium">
              <span className="bg-muted text-muted-foreground grid size-6 place-items-center rounded-full">
                <Database className="size-3.5" aria-hidden />
              </span>
              {t(`rag.${call.operation}`)}
            </h2>
            <RunStatusBadge status={call.error ? "failed" : "completed"} />
            {call.document_name && (
              <span className="text-muted-foreground max-w-md truncate text-sm">
                {call.document_name}
              </span>
            )}
          </div>
          <CloseButton onClose={onClose} />
        </div>
        <div className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          <span>{t("rag.title")}</span>
          <span className="flex items-center gap-2">
            <ProviderIcon provider={call.provider} className="h-3.5 w-3.5" />
            {call.model}
          </span>
          <span title={formatDateTime(call.started_at, locale)}>
            {timeAgo(call.started_at, tTime, locale)}
          </span>
        </div>
        <RunFacts columns={call.input_tokens === null && call.output_tokens === null ? 2 : 3}>
          {(call.input_tokens !== null || call.output_tokens !== null) && (
            <RunFact label={t("tokens")}>
              {count(call.input_tokens)}
              <span className="text-muted-foreground"> → </span>
              {count(call.output_tokens)}
            </RunFact>
          )}
          <RunFact label={t("cost")}>
            {call.cost_usd === null ? "-" : money.format(call.cost_usd, locale)}
          </RunFact>
          <RunFact label={t("took")}>{formatElapsed(call.duration_ms, locale)}</RunFact>
        </RunFacts>
        {call.run_id !== null && (
          <Button
            variant="outline"
            size="sm"
            className="h-7 text-xs"
            onClick={() => onFocusRun(call.run_id)}
          >
            <CornerLeftUp className="h-3.5 w-3.5" aria-hidden />
            {t("openTheRunItCame")}
          </Button>
        )}
        <TabsList>
          <TabsTrigger value="timeline">{t("timeline")}</TabsTrigger>
          {call.request !== null && <TabsTrigger value="input">{t("whatWentIn")}</TabsTrigger>}
        </TabsList>
      </div>
      <div className="min-h-0 flex-1 scrollbar-thin space-y-6 overflow-y-auto px-4 py-4">
        {call.error && (
          <section
            aria-label={t("recordedFailure")}
            className="border-destructive-ink/40 space-y-1 border-l-2 pl-3"
          >
            <h3 className="text-sm font-medium">{t("recordedFailure")}</h3>
            <p className="text-muted-foreground text-sm break-words whitespace-pre-wrap">
              {call.error}
            </p>
          </section>
        )}
        {call.truncated && (
          <p role="status" className="text-muted-foreground text-xs">
            {t("rag.truncated")}
          </p>
        )}
        <TabsContent value="timeline">
          <ol className="space-y-4">
            {turns.map((turn) => (
              <Turn key={turn.label} {...turn} />
            ))}
          </ol>
        </TabsContent>
        <TabsContent value="input" className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-medium">{t("standaloneRequest")}</h3>
            <CopyButton
              className="opacity-100"
              label={t("standaloneRequest")}
              text={typeof call.request === "string" ? call.request : JSON.stringify(call.request)}
            />
          </div>
          {sent.image && <Picture src={sent.image} alt={t("standaloneRequest")} />}
          <Recorded value={sent.rest} />
        </TabsContent>
      </div>
    </Tabs>
  );
}
