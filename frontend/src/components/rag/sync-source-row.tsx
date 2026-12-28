"use client";

import { ExternalLink, Pencil, Play, RotateCw, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { PausedByHousekeeping } from "@/components/housekeeping";
import { Badge, Button } from "@/components/ui";
import { ConnectorIcon } from "@/components/rag/connector-icon";
import { SyncSourceLogs } from "@/components/rag/sync-source-logs";
import { RagStatusBadge } from "@/components/rag/rag-status-badge";
import type { SyncSourceRead } from "@/lib/rag-api";
import { ROUTES } from "@/lib/constants";
import { formatDateTime } from "@/lib/utils";

export function SyncSourceRow({
  source,
  kbId,
  onEdit,
  onTrigger,
  onResume,
  onDelete,
  pausedByHousekeepingAt,
}: {
  source: SyncSourceRead;
  kbId: string;
  /** When housekeeping paused this source, while that pause is still in effect. */
  pausedByHousekeepingAt?: string;
  /** Absent when the caller may not write - the buttons are then not drawn. */
  onEdit?: () => void;
  onTrigger?: () => void;
  onResume?: () => void;
  /** Asks for the disconnection; the page owns the confirmation and the call. */
  onDelete?: () => void;
}) {
  const t = useTranslations("pages.kb");
  const locale = useLocale();
  // The newest run, so a run under way reads as running rather than as the
  // previous run's result; the last finished one when no run is recorded.
  // The reason is that run's own: `last_error` is an older run's when the
  // newest was refused before it started, or is still running.
  const status = source.last_run_status ?? source.last_sync_status;
  const reason = source.last_run_status ? (source.last_run_error ?? null) : source.last_error;
  const lastSync = source.last_sync_at ? formatDateTime(source.last_sync_at, locale) : t("never");
  return (
    <li className="overflow-hidden">
      <div className="hover:bg-accent flex items-center gap-3 px-4 py-3 transition-colors">
        <ConnectorIcon type={source.connector_type} size="sm" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="text-foreground truncate text-sm font-medium">{source.name}</p>
            {pausedByHousekeepingAt ? (
              <PausedByHousekeeping at={pausedByHousekeepingAt} />
            ) : (
              !source.is_active && (
                <Badge variant="secondary">
                  {source.paused_at
                    ? t("pausedSince", { date: formatDateTime(source.paused_at, locale) })
                    : t("paused")}
                </Badge>
              )
            )}
          </div>
          <div className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-x-2 text-xs">
            <span>{t("lastSyncAt", { when: lastSync })}</span>
            {source.schedule_minutes && source.schedule_minutes > 0 && (
              <>
                <span>·</span>
                <span>{t("everyMinutes", { minutes: source.schedule_minutes })}</span>
              </>
            )}
          </div>
          {source.credential_refused_at && (
            <p className="text-destructive mt-1 text-xs">
              {source.secret_hint
                ? t("credentialRefused", {
                    hint: source.secret_hint,
                    date: formatDateTime(source.credential_refused_at, locale),
                  })
                : t("credentialRefusedNoHint", {
                    date: formatDateTime(source.credential_refused_at, locale),
                  })}{" "}
              <a
                href={ROUTES.VAULT}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 underline underline-offset-2"
              >
                {t("credentialRefusedVault")}
                <ExternalLink className="h-3 w-3" />
              </a>
            </p>
          )}
        </div>
        {status && (
          <RagStatusBadge
            status={status}
            message={status === "error" ? reason : null}
            className="shrink-0"
          />
        )}
        {onEdit && (
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:text-foreground h-8 w-8 p-0"
            onClick={onEdit}
            title={t("editSource")}
            aria-label={t("editSource")}
          >
            <Pencil className="h-3.5 w-3.5" />
          </Button>
        )}
        {onResume && !source.is_active && (
          <Button variant="outline" size="sm" className="h-8" onClick={onResume}>
            <Play className="h-3.5 w-3.5" />
            {t("resumeSource")}
          </Button>
        )}
        {onTrigger && (
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:text-foreground h-8 w-8 p-0"
            onClick={onTrigger}
            disabled={!source.is_active}
            title={source.is_active ? t("triggerSyncNow") : t("sourcePaused")}
            aria-label={t("triggerSyncNow2")}
          >
            <RotateCw className="h-3.5 w-3.5" />
          </Button>
        )}
        {onDelete && (
          <Button
            variant="destructive-ghost"
            size="sm"
            className="h-8 w-8 p-0"
            onClick={onDelete}
            title={t("removeSource")}
            aria-label={t("removeSource2")}
          >
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        )}
      </div>
      <SyncSourceLogs kbId={kbId} sourceId={source.id} />
    </li>
  );
}
