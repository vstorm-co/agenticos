"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, CheckCircle, XCircle, Loader2, Clock } from "lucide-react";
import { Spinner } from "@/components/ui";
import type { RAGSyncLog, RAGSyncLogList } from "@/lib/rag-api";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { SYNC_POLL_MS } from "@/lib/rag-status";
import { cn, timeAgo } from "@/lib/utils";
import { useLocale, useTranslations } from "next-intl";

interface SyncSourceLogsProps {
  kbId: string;
  sourceId: string;
}

const STATUS_ICON = {
  done: <CheckCircle className="text-success h-3.5 w-3.5" />,
  error: <XCircle className="text-destructive h-3.5 w-3.5" />,
  running: <Loader2 className="text-brand h-3.5 w-3.5 animate-spin" />,
  pending: <Clock className="text-muted-foreground h-3.5 w-3.5" />,
} as const;

function statusIcon(status: string) {
  return STATUS_ICON[status as keyof typeof STATUS_ICON] ?? STATUS_ICON.pending;
}

function duration(log: RAGSyncLog): string {
  if (!log.started_at) return "-";
  const end = log.completed_at ? new Date(log.completed_at) : new Date();
  const ms = end.getTime() - new Date(log.started_at).getTime();
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60000) return `${Math.round(ms / 1000)}s`;
  return `${Math.round(ms / 60000)}m`;
}

function LogRow({ log }: { log: RAGSyncLog }) {
  const t = useTranslations("rag");
  const tTime = useTranslations("time");
  const locale = useLocale();
  // Only the counts that happened, joined: a run that only removed documents
  // must read as that, not as a separator glued to "no files processed".
  const counts = [
    log.ingested > 0 && t("ingestedCount", { count: log.ingested }),
    log.updated > 0 && t("updatedCount", { count: log.updated }),
    log.skipped > 0 && t("skippedCount", { count: log.skipped }),
    log.removed > 0 && t("removedCount", { count: log.removed }),
    log.failed > 0 && t("failedCount", { count: log.failed }),
  ].filter((count) => count !== false);
  const outcome = counts.length > 0 ? counts : [t("noFilesProcessed")];
  return (
    <div className="border-foreground/8 flex items-start gap-3 border-b py-2.5 last:border-0">
      <div className="mt-0.5 shrink-0">{statusIcon(log.status)}</div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
          <span className="text-foreground text-xs font-medium capitalize">{log.status}</span>
          <span className="text-muted-foreground font-mono text-xs tracking-wide uppercase">
            {log.mode}
          </span>
          {log.started_at && (
            <span className="text-muted-foreground text-xs">
              {timeAgo(log.started_at, tTime, locale)}
            </span>
          )}
          <span className="text-muted-foreground text-xs">{duration(log)}</span>
        </div>
        {log.status !== "running" && log.status !== "pending" && (
          <p className="text-muted-foreground mt-0.5 text-xs">{outcome.join(" · ")}</p>
        )}
        {log.error_message && (
          <p className="text-destructive mt-0.5 text-xs leading-snug">{log.error_message}</p>
        )}
      </div>
    </div>
  );
}

export function SyncSourceLogs({ kbId, sourceId }: SyncSourceLogsProps) {
  const t = useTranslations("rag");
  const [open, setOpen] = useState(false);
  // Through the query cache rather than local state: a history read once kept a
  // `running` run running until the page was reloaded, out of reach of the
  // page's Refresh. Read while open, again on every open, and polled while a run
  // in it is under way.
  const query = useQuery({
    queryKey: qk.kb.syncLogs(kbId, sourceId),
    queryFn: () => apiClient.get<RAGSyncLogList>(`/kb/${kbId}/sync-sources/${sourceId}/logs`),
    enabled: open,
    retry: false,
    // `live` is the server's: a run under way, never a log nothing settled. Not
    // after a failed read either, whose last answer would keep it polling.
    refetchInterval: (current) =>
      current.state.status !== "error" && current.state.data?.items.some((log) => log.live)
        ? SYNC_POLL_MS
        : false,
  });
  // A failed read shows the empty state, as the history always has.
  const logs = query.isError ? [] : (query.data?.items ?? []);
  const loaded = query.isError || query.data !== undefined;
  const loading = open && query.isPending;

  const toggle = () => {
    if (!open && query.data !== undefined) void query.refetch();
    setOpen((v) => !v);
  };

  return (
    <div className="border-foreground/8 border-t">
      <button
        type="button"
        onClick={toggle}
        className={cn(
          "text-muted-foreground hover:text-foreground flex w-full items-center gap-1.5 px-4 py-2 text-xs font-medium transition-colors",
        )}
      >
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        {t("syncHistory")}
        {loaded && logs.length > 0 && (
          <span className="text-muted-foreground ml-1">({logs.length})</span>
        )}
      </button>

      {open && (
        <div className="px-4 pb-3">
          {loading ? (
            <div className="flex items-center gap-2 py-2">
              <Spinner className="h-3.5 w-3.5" />
              <span className="text-muted-foreground text-xs">{t("loading")}</span>
            </div>
          ) : logs.length === 0 ? (
            <p className="text-muted-foreground py-2 text-xs">{t("noSyncRunsYet")}</p>
          ) : (
            logs.map((log) => <LogRow key={log.id} log={log} />)
          )}
        </div>
      )}
    </div>
  );
}
