"use client";

import { useState } from "react";
import { Flag, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PersonFace } from "@/components/chat/person-face";
import { ErrorState, LoadingState } from "@/components/states";
import { ContextHelp } from "@/components/ui/context-help";
import {
  Badge,
  Button,
  ConfirmDialog,
  ListCard,
  ListCardEmpty,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useContentReports, useDecideReport } from "@/hooks/use-moderation";
import { getErrorMessage } from "@/lib/api-error";
import { timeAgo } from "@/lib/utils";
import type { ContentReport, ReportStatus } from "@/types/moderation";

const STATUSES: readonly ReportStatus[] = ["open", "dismissed", "content_removed"];

/** Reported messages, for the people who manage members to dismiss or remove. */
export function ContentReportsSection() {
  const t = useTranslations("moderation");
  const [status, setStatus] = useState<ReportStatus>("open");
  const reports = useContentReports(status, true);
  const items = reports.data?.pages.flatMap((page) => page.items) ?? [];
  const total = reports.data?.pages[0]?.total ?? 0;
  return (
    <ListCard
      fill
      headerTour="org-reports"
      title={t("reportsTitle")}
      counted={reports.data ? t("reportCount", { count: total }) : null}
      controls={
        <div className="flex items-center gap-2">
          <ContextHelp>{t("reportsDescription")}</ContextHelp>
          <Select value={status} onValueChange={(next) => setStatus(next as ReportStatus)}>
            <SelectTrigger className="w-36" aria-label={t("statusLabel")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {STATUSES.map((value) => (
                <SelectItem key={value} value={value}>
                  {t(`status.${value}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      }
      contentClassName="p-0"
    >
      {reports.isError ? (
        <div className="p-(--card-pad)">
          <ErrorState
            title={t("failedLoad")}
            cta={{ label: t("retry"), onClick: () => void reports.refetch() }}
          />
        </div>
      ) : !reports.data ? (
        <div className="p-(--card-pad)">
          <LoadingState variant="skeleton-list" rows={3} />
        </div>
      ) : items.length === 0 ? (
        <ListCardEmpty icon={Flag} title={t(`empty.${status}`)} description={t("emptyHint")} />
      ) : (
        <>
          <ul className="divide-border divide-y">
            {items.map((report) => (
              <ReportRow key={report.id} report={report} />
            ))}
          </ul>
          {reports.hasNextPage && (
            <div className="border-t p-3 sm:px-6">
              <Button
                variant="outline"
                size="sm"
                className="touch:min-h-11"
                disabled={reports.isFetchingNextPage}
                onClick={() => void reports.fetchNextPage()}
              >
                {t("loadMore")}
              </Button>
            </div>
          )}
        </>
      )}
    </ListCard>
  );
}

function Author({ report }: { report: ContentReport }) {
  const t = useTranslations("moderation");
  if (report.agent)
    return (
      <>
        <AgentAvatar
          agentId={report.agent.id}
          slug={report.agent.slug}
          hasAvatar={report.agent.has_avatar}
          colorSlot={report.agent.avatar_color ?? null}
          size="sm"
        />
        <span className="truncate">{report.agent.name}</span>
      </>
    );
  if (report.reported_user)
    return (
      <>
        <PersonFace person={report.reported_user} className="size-7 shrink-0 text-xs" />
        <span className="truncate">{report.reported_user.name}</span>
      </>
    );
  return (
    <>
      <span className="bg-muted text-muted-foreground grid size-7 shrink-0 place-items-center rounded-full">
        <UserRound className="size-3.5" aria-hidden />
      </span>
      <span className="truncate">
        {report.message_role === "assistant" ? t("anAgent") : t("formerMember")}
      </span>
    </>
  );
}

function ReportRow({ report }: { report: ContentReport }) {
  const t = useTranslations("moderation");
  const tTime = useTranslations("time");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { dismiss, remove } = useDecideReport();
  const [confirming, setConfirming] = useState(false);
  const busy = dismiss.isPending || remove.isPending;

  const decide = async (action: "dismiss" | "remove") => {
    try {
      await (action === "dismiss" ? dismiss : remove).mutateAsync(report.id);
      toast.success(t(action === "dismiss" ? "dismissed" : "removed"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors, t("decideFailed")));
    }
  };

  return (
    <li className="flex flex-col gap-3 px-(--card-pad) py-3 sm:flex-row sm:items-start">
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium">
          <Author report={report} />
          <Badge variant="outline">{t(`reasons.${report.reason}`)}</Badge>
          {report.blocked_author && <Badge variant="secondary">{t("authorBlocked")}</Badge>}
        </div>
        <p className="text-foreground/90 line-clamp-3 text-sm break-words whitespace-pre-line">
          {report.excerpt}
        </p>
        <p className="text-muted-foreground text-xs">
          {t("reportedBy", {
            name: report.reporter.name,
            ago: timeAgo(report.created_at, tTime, locale),
          })}
          {report.note && <> · {t("noteQuoted", { note: report.note })}</>}
        </p>
      </div>
      {report.status === "open" && (
        <div className="flex shrink-0 items-center gap-1 max-sm:-ms-2.5">
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => void decide("dismiss")}>
            {t("dismiss")}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:text-destructive"
            disabled={busy || report.message_id === null}
            onClick={() => setConfirming(true)}
          >
            {t("removeMessage")}
          </Button>
        </div>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("removeTitle")}
        description={t("removeDescription")}
        confirmLabel={t("removeMessage")}
        destructive
        loading={remove.isPending}
        onConfirm={() => decide("remove")}
      />
    </li>
  );
}
