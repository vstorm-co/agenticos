"use client";

import { useMemo, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { ErrorState } from "@/components/states";
import {
  Button,
  DataTable,
  ListCardFootRow,
  StatusText,
  type Column,
  type StatusTone,
} from "@/components/ui";
import { useChanged } from "@/hooks/use-changed";
import { PageNavigation } from "@/components/ui/pagination-bar";
import { QueueSection } from "./queue-section";
import { useBackgroundJobActions, useBackgroundJobs } from "@/hooks/use-background-jobs";
import { timeAgo } from "@/lib/utils";
import type { BackgroundJob, JobPool, JobStatus } from "@/types/background-jobs";

const POOLS: readonly JobPool[] = ["agent", "eval", "ingest", "system", "workflow"];

const TONE: Record<JobStatus, StatusTone> = {
  queued: "neutral",
  running: "running",
  succeeded: "success",
  dead: "destructive",
  cancelled: "neutral",
};

/** The queue, newest first: filter by pool, retry what died, withdraw what has not started. */
export function JobsTable({
  status,
  pool,
  onPool,
}: {
  status: JobStatus | undefined;
  pool: JobPool | undefined;
  onPool: (pool: JobPool | undefined) => void;
}) {
  const t = useTranslations("pages.backgroundJobs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const jobs = useBackgroundJobs({ status, pool });
  const { retry, cancel } = useBackgroundJobActions();
  const filterKey = JSON.stringify([status, pool]);
  const [position, setPosition] = useState({ filterKey, index: 0 });
  if (useChanged(filterKey)) setPosition({ filterKey, index: 0 });
  const setPage = (index: number) =>
    setPosition((current) => (current.filterKey === filterKey ? { filterKey, index } : current));
  const pages = jobs.data?.pages ?? [];
  const page = Math.min(position.index, Math.max(0, pages.length - 1));
  const rows = pages[page]?.items ?? [];
  const hasNext = page < pages.length - 1 || jobs.hasNextPage === true;

  const navigate = async (next: number) => {
    if (next < pages.length) {
      setPage(next);
      return;
    }
    const result = await jobs.fetchNextPage();
    if ((result.data?.pages.length ?? 0) > next) setPage(next);
  };

  const columns = useMemo<Column<BackgroundJob>[]>(
    () => [
      {
        key: "kind",
        kind: "text",
        className: "w-full max-w-0 sm:w-auto sm:max-w-none",
        header: t("kind"),
        cell: (job) => (
          <div className="min-w-0">
            <p className="font-mono text-xs font-medium break-all">{job.kind}</p>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs sm:hidden">
              <StatusText tone={TONE[job.status]}>{t(`status.${job.status}`)}</StatusText>
              <span className="text-muted-foreground">
                {t("attemptsOf", { attempts: job.attempts, max: job.max_attempts })}
              </span>
            </div>
            {job.last_error && (
              <p className="text-muted-foreground mt-1 line-clamp-2 text-xs" title={job.last_error}>
                {job.last_error}
              </p>
            )}
          </div>
        ),
      },
      {
        key: "status",
        kind: "status",
        hideBelow: "sm",
        header: t("statusColumn"),
        cell: (job) => <StatusText tone={TONE[job.status]}>{t(`status.${job.status}`)}</StatusText>,
      },
      {
        key: "attempts",
        kind: "number",
        hideBelow: "sm",
        header: t("attempts"),
        align: "right",
        cell: (job) => (
          <span className="tabular-nums">
            {t("attemptsOf", { attempts: job.attempts, max: job.max_attempts })}
          </span>
        ),
      },
      {
        key: "pool",
        kind: "choice",
        header: t("pool"),
        hideBelow: "md",
        cell: (job) => t(`pools.${job.pool}`),
        filter: {
          options: POOLS.map((value) => ({ value, label: t(`pools.${value}`) })),
          value: pool ? [pool] : [],
          onChange: ([next]) => onPool(next as JobPool | undefined),
        },
      },
      {
        key: "created_at",
        kind: "date",
        header: t("queued"),
        align: "right",
        hideBelow: "sm",
        cell: (job) => (
          <span className="text-muted-foreground text-xs">
            {timeAgo(job.created_at, tTime, locale)}
          </span>
        ),
      },
      {
        key: "actions",
        header: <span className="sr-only">{t("actions")}</span>,
        align: "right",
        className: "w-0 pr-3 sm:pr-(--card-pad)",
        cell: (job) =>
          job.status === "dead" && job.retry_refusal ? (
            <span className="text-muted-foreground max-w-64 text-xs">{job.retry_refusal}</span>
          ) : job.status === "dead" ? (
            <Button size="sm" variant="outline" onClick={() => retry.mutate(job)}>
              {t("retry")}
            </Button>
          ) : job.status === "queued" ? (
            <Button size="sm" variant="ghost" onClick={() => cancel.mutate(job)}>
              {t("cancel")}
            </Button>
          ) : null,
      },
    ],
    [t, tTime, locale, retry, cancel, pool, onPool],
  );

  return (
    <QueueSection title={t("jobs")} count={t("newestFirst")}>
      <DataTable<BackgroundJob>
        columns={columns}
        rows={rows}
        getRowKey={(job) => job.id}
        loading={jobs.isPending}
        skeletonRows={5}
        error={
          jobs.error ? <ErrorState description={t("jobsCouldNotBeRead")} className="m-6" /> : null
        }
        empty={t("noJobs")}
        className="[&_table]:min-w-0 sm:[&_table]:min-w-[40rem]"
      />
      {!jobs.error && (
        <ListCardFootRow>
          <PageNavigation
            page={page}
            pageCount={jobs.hasNextPage ? undefined : Math.max(1, pages.length)}
            hasNext={hasNext}
            isLoading={jobs.isFetchingNextPage}
            onPage={(next) => void navigate(next)}
          />
        </ListCardFootRow>
      )}
    </QueueSection>
  );
}
