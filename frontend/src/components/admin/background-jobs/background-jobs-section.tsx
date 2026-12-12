"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { ActivityCards } from "@/components/admin/background-jobs/activity-cards";
import { JobCounts } from "@/components/admin/background-jobs/job-counts";
import { JobsTable } from "@/components/admin/background-jobs/jobs-table";
import { PausedKinds } from "@/components/admin/background-jobs/paused-kinds";
import { WorkersAndSchedules } from "@/components/admin/background-jobs/workers-and-schedules";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useUrlState } from "@/hooks/use-url-state";
import { ErrorState } from "@/components/states";
import { useBackgroundJobActions, useBackgroundJobsOverview } from "@/hooks/use-background-jobs";
import type { JobPool, JobStatus } from "@/types/background-jobs";

/**
 * The deployment's job queue, for its owner (#2219): what is waiting, what died
 * and why, which kinds the circuit breaker paused, and who is serving it.
 *
 * A section of System (#3959) rather than a tab of its own: the scheduler check
 * there says whether work runs, this says which work, and the two were read
 * together anyway.
 */
export function BackgroundJobsSection() {
  const nav = useTranslations("nav");
  const t = useTranslations("pages.backgroundJobs");
  const tc = useTranslations("common");
  const ts = useTranslations("states");
  const [requestedView, setView] = useUrlState("view");
  const view = requestedView === "workers" || requestedView === "paused" ? requestedView : "jobs";
  const [status, setStatus] = useState<JobStatus | undefined>();
  const [pool, setPool] = useState<JobPool | undefined>();
  const overview = useBackgroundJobsOverview();
  const { resume } = useBackgroundJobActions();

  if (overview.error || (!overview.isPending && !overview.data)) {
    return (
      <ErrorState
        title={t("couldNotRead")}
        description={t("couldNotReadBody")}
        cta={{ label: tc("retry"), onClick: () => void overview.refetch() }}
      />
    );
  }
  const { counts, kinds, workers, schedules } = overview.data ?? {};
  return (
    <section
      id="jobs"
      aria-labelledby="admin-jobs-heading"
      className="flex min-w-0 scroll-mt-4 flex-col gap-4"
      aria-busy={overview.isPending}
    >
      <h2 id="admin-jobs-heading" className="console-section-title">
        {nav("backgroundJobs")}
      </h2>
      {overview.isPending && (
        <span role="status" className="sr-only">
          {ts("loading")}
        </span>
      )}
      <Tabs
        value={view}
        onValueChange={(next) => setView(next === "jobs" ? null : next)}
        className="min-w-0 space-y-4"
      >
        <TabsList aria-label={nav("backgroundJobs")}>
          <TabsTrigger value="jobs">{t("jobs")}</TabsTrigger>
          <TabsTrigger value="workers">{t("workersAndSchedules")}</TabsTrigger>
          <TabsTrigger value="paused">{t("pausedKinds")}</TabsTrigger>
        </TabsList>
        <TabsContent
          value="jobs"
          forceMount
          hidden={view !== "jobs"}
          className="mt-0 space-y-4 data-[state=inactive]:hidden"
        >
          <JobCounts counts={counts} selected={status} onSelect={setStatus} />
          <JobsTable status={status} pool={pool} onPool={setPool} />
          <ActivityCards />
        </TabsContent>
        <TabsContent value="workers" className="@container/jobs mt-0">
          <div className="grid gap-4 @min-[46rem]/jobs:grid-cols-2">
            <WorkersAndSchedules workers={workers} schedules={schedules} />
          </div>
        </TabsContent>
        <TabsContent value="paused" className="mt-0">
          {kinds?.some((kind) => kind.paused_at !== null) ? (
            <PausedKinds
              kinds={kinds}
              onResume={(kind) => resume.mutate(kind)}
              resuming={resume.isPending ? (resume.variables ?? null) : null}
            />
          ) : (
            !overview.isPending && (
              <p className="bg-card text-muted-foreground rounded-xl border p-4 text-sm">
                {t("noPausedKinds")}
              </p>
            )
          )}
        </TabsContent>
      </Tabs>
    </section>
  );
}
