"use client";

import { Spinner } from "@/components/ui/spinner";
import { useEffect, useState } from "react";
import { ArrowUpRight, Check, Clock, Download, RefreshCw, ShieldCheck } from "lucide-react";
import { CopyIcon } from "@/components/ui/copy-icon";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { SETTINGS_ROWS, SettingsRow } from "@/components/settings/settings-section";
import { ServiceCard } from "@/components/settings/service-card";
import { ContextHelp } from "@/components/ui/context-help";
import { version } from "../../../package.json";
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
} from "@/components/ui";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { useDeploymentUpdates } from "@/hooks/use-deployment-updates";
import { useReleaseUpdate } from "@/hooks/use-release-update";
import { ApiError } from "@/lib/api-error";
import { isNewerRelease } from "@/lib/releases";
import { cn } from "@/lib/utils";

const STEPS = ["prepare", "backup", "apply", "check"] as const;
const RUNNING = new Set(["preparing", "draining", "backing_up", "applying", "checking"]);
/** The updater's refusal codes with their own sentence; any other code is shown as is. */
const REASONS = new Set([
  "insufficient_disk",
  "checkout_modified",
  "checkout_changed",
  "not_newer",
  "invalid_release",
  "unsupported_release",
  "unsupported_docker_version",
  "unsupported_configuration",
  "proxy_mismatch",
  "multi_host_requires_pipeline",
  "custom_media_requires_pipeline",
  "external_storage_requires_pipeline",
  "infrastructure_change_requires_pipeline",
  "removed_services_require_pipeline",
  "drain_timeout",
  "backup_failed",
  "health_failed",
  "interrupted",
  "manual_recovery_required",
  "operation_active",
  "cannot_cancel",
  "invalid_schedule",
  "command_failed",
  "operation_failed",
]);
/* i18n-exempt: shell commands and an environment line, identical in every locale */
const INSTALL_COMMAND =
  "sudo /usr/bin/python3 deploy/updater/install.py \\\n  --app-dir /opt/agenticos --backend-project agenticos --proxy nginx";
const CHECK_COMMANDS = "systemctl status agenticos-updater\njournalctl -u agenticos-updater -n 50";
const ENV_LINE = "UPDATE_STATE_DIR=/run/agenticos-updater";
const GUIDE = "https://github.com/vstorm-co/agenticos/tree/main/deploy/updater";

type Method = "updater" | "offline" | "desktop" | "pipeline" | "none";

function Command({ value }: { value: string }) {
  const common = useTranslations("common");
  const { copy, copied } = useCopyToClipboard();
  return (
    <div className="bg-muted/50 relative rounded-md">
      <pre className="overflow-x-auto py-3 pr-11 pl-3 font-mono text-xs leading-5 whitespace-pre select-all">
        {value}
      </pre>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="absolute top-1 right-1 size-8"
        aria-label={copied ? common("copied") : common("copy")}
        onClick={async () => {
          if (!(await copy(value))) toast.error(common("copyFailed"));
        }}
      >
        <CopyIcon copied={copied} className="size-3.5" />
      </Button>
    </div>
  );
}

export function DeploymentUpdatesCard() {
  const t = useTranslations("pages.adminUpdates");
  const locale = useLocale();
  const { status, action } = useDeploymentUpdates();
  const release = useReleaseUpdate();
  const [schedule, setSchedule] = useState("");
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 30_000);
    return () => clearInterval(timer);
  }, []);
  const [confirm, setConfirm] = useState<"now" | "schedule" | null>(null);
  const state = status.data,
    operation = state?.operation;
  const latest = release.data?.latest;
  const available = latest && isNewerRelease(version, latest.version) ? latest : null;
  const running = !!operation && RUNNING.has(operation.phase);
  const busy =
    running || action.isPending || operation?.phase === "scheduled" || operation?.phase === "ready";
  const when = new Date(schedule).getTime() / 1000;
  const validSchedule = Number.isFinite(when) && when > now && when < now + 7 * 86400;
  const method: Method | null = !state
    ? null
    : state.configured
      ? state.reachable
        ? "updater"
        : "offline"
      : state.managed_by === "desktop"
        ? "desktop"
        : state.pipeline_url
          ? "pipeline"
          : "none";
  const stage =
    operation?.phase === "succeeded"
      ? 4
      : operation?.phase === "checking"
        ? 3
        : ["applying", "draining", "backing_up", "scheduled", "ready"].includes(
              operation?.phase ?? "",
            )
          ? 2
          : 0;
  const reason = (code: string) => (REASONS.has(code) ? t(`reasons.${code}`) : code);
  const refusal =
    action.error instanceof ApiError && typeof action.error.details?.reason === "string"
      ? action.error.details.reason
      : null;
  const pipelineLink = state?.pipeline_url ? (
    <Button type="button" variant="outline" size="sm" asChild>
      <a href={state.pipeline_url} target="_blank" rel="noreferrer">
        {t("pipeline")}
        <ArrowUpRight className="size-3.5" />
      </a>
    </Button>
  ) : null;
  return (
    <ServiceCard
      title={t("title")}
      description={t("hint")}
      action={null}
      status={
        <ContextHelp>
          <div className="space-y-2">
            <p>{t("requirements")}</p>
            <p>{t("downtime")}</p>
          </div>
        </ContextHelp>
      }
    >
      <div className={SETTINGS_ROWS}>
        <SettingsRow
          label={t("installedLabel")}
          description={
            available ? (
              <span className="text-foreground">
                {t("available", { version: available.version })}
                {" · "}
                <a
                  className="inline-flex items-center gap-0.5 underline underline-offset-4"
                  href={available.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {t("changelog")}
                  <ArrowUpRight className="size-3" />
                </a>
              </span>
            ) : release.isPending ? (
              t("loading")
            ) : release.isError ? (
              t("releaseUnavailable")
            ) : (
              t("latestInstalled")
            )
          }
          control={
            <>
              <span className="font-mono text-sm tabular-nums">{version}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-8"
                aria-label={t("refresh")}
                onClick={() => {
                  void status.refetch();
                  void release.refetch();
                }}
              >
                <RefreshCw className={cn("size-4", status.isFetching && "animate-spin")} />
              </Button>
            </>
          }
        />
        {status.isError ? (
          <p role="status" className="text-sm">
            {running ? t("reconnecting") : t("statusUnavailable")}
          </p>
        ) : null}
        {method ? (
          <SettingsRow
            label={t(`methods.${method}.title`)}
            description={t(`methods.${method}.hint`)}
            control={
              method === "updater" ? (
                <Badge variant="success">{t("connected")}</Badge>
              ) : method === "offline" ? (
                <Badge variant="destructive">{t("notResponding")}</Badge>
              ) : method === "pipeline" ? (
                pipelineLink
              ) : method === "none" ? (
                <Badge variant="secondary">{t("notConnected")}</Badge>
              ) : null
            }
          >
            {method === "offline" ? (
              <Command value={CHECK_COMMANDS} />
            ) : method === "none" ? (
              <div className="space-y-3 text-sm">
                <p className="text-muted-foreground">{t("setupInstall")}</p>
                <Command value={INSTALL_COMMAND} />
                <p className="text-muted-foreground">{t("setupConnect")}</p>
                <Command value={ENV_LINE} />
                <a
                  className="inline-flex items-center gap-1 underline underline-offset-4"
                  target="_blank"
                  rel="noreferrer"
                  href={GUIDE}
                >
                  {t("setupGuide")}
                  <ArrowUpRight className="size-3.5" />
                </a>
              </div>
            ) : null}
          </SettingsRow>
        ) : null}
        {operation ? (
          <SettingsRow
            label={
              <span className="flex items-center gap-2">
                {running ? (
                  <Spinner className="size-4" />
                ) : operation.phase === "succeeded" ? (
                  <ShieldCheck className="size-4" />
                ) : (
                  <Clock className="size-4" />
                )}
                {operation.version} · {t(`phases.${operation.phase}`)}
              </span>
            }
            description={
              operation.scheduled_for && operation.phase === "scheduled"
                ? t("scheduledFor", {
                    time: new Date(operation.scheduled_for * 1000).toLocaleString(locale, {
                      dateStyle: "medium",
                      timeStyle: "short",
                    }),
                  })
                : undefined
            }
          >
            <div className="space-y-3 text-sm" aria-live="polite">
              <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {STEPS.map((step, index) => (
                  <li key={step} className="flex items-center gap-2">
                    <span
                      className={cn(
                        "flex size-6 shrink-0 items-center justify-center rounded-full text-xs",
                        stage > index ? "bg-foreground text-background" : "bg-muted",
                      )}
                    >
                      {stage > index ? <Check className="size-3.5" /> : index + 1}
                    </span>
                    {t(`steps.${step}`)}
                  </li>
                ))}
              </ol>
              {operation.reason ? (
                <p role="alert" className="text-destructive">
                  {t("failure", { reason: reason(operation.reason) })}
                </p>
              ) : null}
              {operation.phase === "failed" ? (
                <p className="text-muted-foreground">{t("recovery")}</p>
              ) : null}
              {operation.backup_id ? (
                <p className="text-muted-foreground">
                  {t("backupSaved")} <code className="text-xs">{operation.backup_id}</code>
                </p>
              ) : null}
            </div>
          </SettingsRow>
        ) : null}
        {method === "updater" && (available || operation) ? (
          <div className="space-y-3">
            {action.isError ? (
              <p role="alert" className="text-destructive text-sm">
                {refusal ? t("refused", { reason: reason(refusal) }) : t("actionFailed")}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              {available && !busy ? (
                <Button
                  type="button"
                  disabled={action.isPending}
                  onClick={() =>
                    action.mutate({
                      kind: "prepare",
                      payload: { version: available.version.replace(/^v/, "") },
                    })
                  }
                >
                  <Download className="size-4" />
                  {t("prepare")}
                </Button>
              ) : null}
              {operation?.phase === "ready" ? (
                <>
                  <Button
                    type="button"
                    disabled={action.isPending}
                    onClick={() => setConfirm("now")}
                  >
                    {t("updateNow")}
                  </Button>
                  <Input
                    type="datetime-local"
                    aria-label={t("scheduleTime")}
                    value={schedule}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") event.preventDefault();
                    }}
                    onChange={(event) => setSchedule(event.target.value)}
                    className="w-auto"
                  />
                  <Button
                    type="button"
                    variant="outline"
                    disabled={!validSchedule || action.isPending}
                    onClick={() => setConfirm("schedule")}
                  >
                    <Clock className="size-4" />
                    {t("schedule")}
                  </Button>
                </>
              ) : null}
              {operation && ["ready", "scheduled"].includes(operation.phase) ? (
                <Button
                  type="button"
                  variant="ghost"
                  disabled={action.isPending}
                  onClick={() => action.mutate({ kind: "cancel", payload: { id: operation.id } })}
                >
                  {t("cancel")}
                </Button>
              ) : null}
              {pipelineLink}
            </div>
          </div>
        ) : null}
        <Dialog
          open={confirm !== null}
          onOpenChange={(open) => {
            if (!open) setConfirm(null);
          }}
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("confirmTitle")}</DialogTitle>
              <DialogDescription>{t("confirmHint")}</DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setConfirm(null)}>
                {t("cancel")}
              </Button>
              <Button
                type="button"
                disabled={
                  !operation || action.isPending || (confirm === "schedule" && !validSchedule)
                }
                onClick={() => {
                  if (!operation) return;
                  action.mutate({
                    kind: "apply",
                    payload: {
                      id: operation.id,
                      scheduled_for: confirm === "schedule" ? when : null,
                    },
                  });
                  setConfirm(null);
                }}
              >
                {confirm === "schedule" ? t("schedule") : t("updateNow")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </ServiceCard>
  );
}
