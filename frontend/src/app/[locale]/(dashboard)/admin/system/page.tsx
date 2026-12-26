"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CircleAlert,
  CalendarClock,
  CheckCircle2,
  Cpu,
  Database,
  HardDrive,
  MapPinned,
  Zap,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { ErrorState } from "@/components/states";
import { Skeleton } from "@/components/ui/skeleton";
import { BackgroundJobsSection } from "@/components/admin/background-jobs/background-jobs-section";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import type { CheckStatus, SystemHealth } from "@/types/admin";
import { useTranslations } from "next-intl";

const REFRESH_INTERVAL_MS = 30_000;

/** Each service's words live in the catalog; `words` names the key. */
const META: Record<string, { words: string; icon: LucideIcon }> = {
  database: { words: "serviceDatabase", icon: Database },
  redis: { words: "serviceRedis", icon: Zap },
  vector_store: { words: "serviceVectorStore", icon: HardDrive },
  model_access: { words: "serviceModelAccess", icon: Cpu },
  scheduler: { words: "serviceScheduler", icon: CalendarClock },
  map_tiles: { words: "serviceMapTiles", icon: MapPinned },
};

const STATUS_DOT: Record<CheckStatus, string> = {
  healthy: "bg-success",
  unhealthy: "bg-destructive",
  unconfigured: "bg-muted-foreground",
  not_checked: "bg-muted-foreground",
};

/** The catalog key for each state, not the word: the word is in `messages/en.json`. */
const STATUS_WORDS: Record<CheckStatus, string> = {
  healthy: "stateHealthy",
  unhealthy: "stateUnhealthy",
  unconfigured: "stateUnconfigured",
  not_checked: "stateNotChecked",
};

const STATUS_TEXT: Record<CheckStatus, string> = {
  healthy: "text-foreground",
  unhealthy: "text-destructive-ink",
  unconfigured: "text-muted-foreground",
  not_checked: "text-muted-foreground",
};

export default function SystemHealthPage() {
  const tErrors = useTranslations("errors");
  const ts = useTranslations("states");
  const t = useTranslations("pages.admin");
  const tc = useTranslations("common");
  const [auto, setAuto] = useState(true);

  // Through the query layer, where server data belongs. `refetchInterval` is
  // the auto-refresh the second effect hand-rolled with `setInterval`, and it
  // stops while the tab is hidden - which the interval did not, so a backgrounded
  // dashboard was polling the health endpoint every thirty seconds all day.
  const {
    data: health = null,
    isPending: loading,
    error,
    refetch,
  } = useQuery({
    queryKey: qk.admin.system(),
    queryFn: () => apiClient.get<SystemHealth>("/admin/system"),
    refetchInterval: auto ? REFRESH_INTERVAL_MS : false,
  });

  const load = () => void refetch();

  const checks = health?.checks ?? [];

  const summary = useMemo(() => {
    if (!checks.length) return null;
    const failing = checks.filter((check) => check.status === "unhealthy");
    if (failing.length) {
      const names = failing.map((check) =>
        META[check.key] ? t(META[check.key]!.words) : check.key,
      );
      return { tone: "bad" as const, label: t("failingServices", { names: names.join(", ") }) };
    }
    const unconfigured = checks.filter((check) => check.status !== "healthy");
    if (unconfigured.length) {
      return {
        tone: "mixed" as const,
        label: t("someUnconfigured", { count: unconfigured.length }),
      };
    }
    return { tone: "good" as const, label: t("everyCheckPassed") };
  }, [checks]);

  return (
    <div className="flex flex-1 flex-col gap-4" aria-busy={loading && !health}>
      {loading && !health && (
        <span role="status" className="sr-only">
          {ts("loading")}
        </span>
      )}
      {loading && !health ? (
        <section
          className="border-border bg-card flex flex-wrap items-center justify-between gap-4 rounded-xl border p-5"
          aria-hidden
        >
          <div className="flex items-center gap-3">
            <Skeleton className="h-10 w-10 rounded-lg" />
            <div className="space-y-2">
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-6 w-48" />
            </div>
          </div>
          <div className="flex gap-2">
            <Skeleton className="h-8 w-28" />
            <Skeleton className="h-8 w-24" />
          </div>
        </section>
      ) : (
        summary && (
          <section className="border-border bg-card rounded-xl border p-5">
            {/* The controls live on this card rather than floating above it: they
              are about the reading it holds - when it was taken and whether it
              refreshes itself - and a strip of buttons over an empty page had
              nothing to belong to. */}
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <span className="bg-muted text-foreground inline-flex h-10 w-10 items-center justify-center rounded-lg">
                  {summary.tone === "bad" ? (
                    <CircleAlert className="h-5 w-5" />
                  ) : (
                    <CheckCircle2 className="h-5 w-5" />
                  )}
                </span>
                <div>
                  <p className="text-muted-foreground text-xs">{t("overallStatus")}</p>
                  <div className="mt-1 flex items-center gap-2">
                    <span
                      aria-hidden
                      className={cn(
                        "h-2 w-2 rounded-full",
                        summary.tone === "bad"
                          ? "bg-destructive"
                          : summary.tone === "good"
                            ? "bg-success"
                            : "bg-warning",
                      )}
                    />
                    <p className="text-foreground text-base font-semibold">{summary.label}</p>
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {health && (
                  <span className="text-muted-foreground mr-1 text-xs">
                    {t("checkedAt", { time: new Date(health.checked_at).toLocaleTimeString() })}
                  </span>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setAuto((a) => !a)}
                  aria-pressed={auto}
                  className={cn(auto && "bg-muted")}
                >
                  <span
                    aria-hidden
                    className={cn(
                      "h-1.5 w-1.5 rounded-full",
                      auto ? "bg-success" : "bg-muted-foreground",
                    )}
                  />
                  {t(auto ? "autoRefreshOn" : "autoRefreshOff")}
                </Button>
              </div>
            </div>
          </section>
        )
      )}

      {error ? (
        <ErrorState
          title={t("couldnAposTFetch")}
          description={getErrorMessage(error, tErrors, t("failedFetchHealth"))}
          cta={{ label: tc("retry"), onClick: load }}
        />
      ) : (
        <section aria-labelledby="admin-services-heading" className="space-y-3">
          <h2 id="admin-services-heading" className="console-section-title">
            {t("services")}
          </h2>
          {/* Tiles rather than a list: six short readings scan across the width,
              and the one that is not green stands out by its own colour. */}
          <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {loading &&
              !health &&
              Object.keys(META).map((key) => (
                <li key={key} className="bg-card rounded-xl border p-4" aria-hidden>
                  <Skeleton className="h-5 w-2/3" />
                  <Skeleton className="mt-3 h-4 w-full" />
                </li>
              ))}
            {checks.map((check) => {
              const meta = META[check.key];
              const Icon = meta?.icon ?? Database;
              return (
                <li
                  key={check.key}
                  className={cn(
                    "bg-card flex min-w-0 flex-col gap-2 rounded-xl border p-4",
                    check.status === "unhealthy" && "border-destructive/40",
                  )}
                >
                  <div className="flex items-center gap-2">
                    <Icon aria-hidden className="text-muted-foreground size-4 shrink-0" />
                    <p className="text-foreground min-w-0 flex-1 truncate text-sm font-medium">
                      {meta ? t(meta.words) : check.key}
                    </p>
                    <span
                      className={cn(
                        "inline-flex shrink-0 items-center gap-1.5 text-xs font-medium whitespace-nowrap",
                        STATUS_TEXT[check.status],
                      )}
                    >
                      <span
                        aria-hidden
                        className={cn("size-2 rounded-full", STATUS_DOT[check.status])}
                      />
                      {t(STATUS_WORDS[check.status])}
                    </span>
                  </div>
                  {meta && (
                    <p className="text-muted-foreground text-xs">{t(`${meta.words}Detail`)}</p>
                  )}
                  <p className="text-muted-foreground text-xs">{check.detail}</p>
                  {check.latency_ms !== null && (
                    <span className="text-muted-foreground mt-auto text-xs tabular-nums">
                      {t("latencyMs", { ms: check.latency_ms })}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <BackgroundJobsSection />
    </div>
  );
}
