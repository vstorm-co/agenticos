"use client";

import { useState } from "react";
import { Bot, Flag, Loader2, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { SectionCard } from "@/components/settings/settings-section";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useContentReports, useDecideReport } from "@/hooks/use-moderation";
import { getErrorMessage } from "@/lib/api-error";
import { formatDate } from "@/lib/utils";
import type { ContentReport, ReportStatus } from "@/types/moderation";

const STATUSES: readonly ReportStatus[] = ["open", "dismissed", "content_removed"];

/** Reported messages, for the people who manage members to dismiss or remove. */
export function ContentReportsSection() {
  const t = useTranslations("moderation");
  const [status, setStatus] = useState<ReportStatus>("open");
  const reports = useContentReports(status, true);
  return (
    <SectionCard
      title={t("reportsTitle")}
      description={t("reportsDescription")}
      action={
        <ChoiceGroup
          labelledBy="content-report-status"
          compact
          value={status}
          options={STATUSES.map((value) => ({ value, label: t(`status.${value}`) }))}
          onChange={setStatus}
        />
      }
    >
      <span id="content-report-status" className="sr-only">
        {t("statusLabel")}
      </span>
      {reports.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {t("failedLoad")}
        </p>
      ) : reports.data && reports.data.items.length === 0 ? (
        <p className="text-muted-foreground flex items-center gap-2 py-6 text-sm">
          <Flag className="size-4" aria-hidden />
          {t(`empty.${status}`)}
        </p>
      ) : (
        <ul className="divide-border divide-y">
          {reports.data?.items.map((report) => (
            <ReportRow key={report.id} report={report} />
          ))}
        </ul>
      )}
    </SectionCard>
  );
}

function ReportRow({ report }: { report: ContentReport }) {
  const t = useTranslations("moderation");
  const tErrors = useTranslations("errors");
  const { dismiss, remove } = useDecideReport();
  const locale = useLocale();
  const [confirming, setConfirming] = useState(false);
  const busy = dismiss.isPending || remove.isPending;
  const agentAnswer = report.message_role === "assistant";
  const author = agentAnswer
    ? (report.agent_name ?? t("anAgent"))
    : (report.reported_user_name ?? t("formerMember"));

  const decide = async (action: "dismiss" | "remove") => {
    try {
      await (action === "dismiss" ? dismiss : remove).mutateAsync(report.id);
      toast.success(t(action === "dismiss" ? "dismissed" : "removed"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors, t("decideFailed")));
    }
  };

  return (
    <li className="flex flex-col gap-2 py-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {agentAnswer ? (
          <Bot className="text-muted-foreground size-4" aria-hidden />
        ) : (
          <UserRound className="text-muted-foreground size-4" aria-hidden />
        )}
        <span className="font-medium">{author}</span>
        <Badge variant="outline">{t(`reasons.${report.reason}`)}</Badge>
        {report.blocked_author && <Badge variant="secondary">{t("authorBlocked")}</Badge>}
        <span className="text-muted-foreground ms-auto text-xs">
          {t("reportedBy", {
            name: report.reporter_name,
            date: formatDate(report.created_at, locale),
          })}
        </span>
      </div>
      <blockquote className="bg-muted/50 rounded-md px-3 py-2 text-sm whitespace-pre-wrap">
        {report.excerpt}
      </blockquote>
      {report.note && <p className="text-muted-foreground text-sm">{report.note}</p>}
      {report.status === "open" && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void decide("dismiss")}
          >
            {dismiss.isPending && <Loader2 className="animate-spin" aria-hidden />}
            {t("dismiss")}
          </Button>
          <Button
            variant="destructive"
            size="sm"
            disabled={busy || report.message_id === null}
            onClick={() => setConfirming(true)}
          >
            {remove.isPending && <Loader2 className="animate-spin" aria-hidden />}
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
