"use client";

import { useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { FlaskConical, Lock } from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { EvalRunRow } from "@/components/evals/run-row";
import { SUITE_TYPES, SuitesReview } from "@/components/evals/suites/suites-review";
import { HousekeepingBanner } from "@/components/housekeeping";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import {
  ListCard,
  ListCardEmpty,
  Pager,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useAgents, usePermissions } from "@/hooks";
import { useRecentEvalRuns } from "@/hooks/use-eval-runs";
import { useUrlState } from "@/hooks/use-url-state";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

/** A page of runs: the API reads at most fifty at once. */
const PAGE = 20;

type Shown = "runs" | "review";

/**
 * Every eval run the reader may see, across agents, newest first - where the
 * dashboard's Eval runs card goes on "See all". Each row opens the run; an agent's
 * Evals tab and a dataset's hold the same runs narrowed to one of them. To review
 * (`?show=review`) lists instead the scheduled suites housekeeping suggests
 * running on change only.
 */
export default function EvalRunsPage() {
  const t = useTranslations("evals.all");
  const tEvals = useTranslations("evals");
  const tNav = useTranslations("nav");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const {
    can,
    isLoading: isLoadingPermissions,
    error: permissionsError,
    refetch: retryPermissions,
  } = usePermissions();
  const [page, setPage] = useState(0);
  const mayRead = can(Perm.runsView);
  const [shownParam, setShownParam] = useUrlState("show");
  const reviewing = shownParam === "review";
  const setShown = (next: Shown) => setShownParam(next === "runs" ? null : next);
  const { runs, total, isLoading, error, refetch } = useRecentEvalRuns(PAGE, {
    skip: page * PAGE,
    enabled: mayRead,
  });
  // A page the total no longer reaches - another organization, runs gone out of
  // reach - has no pager to leave it by, so the reader is taken to the last one.
  const lastPage = Math.max(0, Math.ceil(total / PAGE) - 1);
  if (!isLoading && !error && page > lastPage) setPage(lastPage);
  // Names need agents:view; without it a row starts at what was tested.
  const { agents } = useAgents({ enabled: can(Perm.agentsView) });
  const names = new Map(agents.map((agent) => [agent.id, agent.name]));

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumbs={[{ label: tNav("dashboard"), href: ROUTES.DASHBOARD }, { label: t("title") }]}
    />
  );

  if (permissionsError)
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-4">
        {header}
        <ErrorState
          description={getErrorMessage(permissionsError, tErrors)}
          cta={{ label: tc("retry"), onClick: () => void retryPermissions() }}
        />
      </div>
    );

  if (!isLoadingPermissions && !mayRead) {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-4">
        {header}
        <EmptyState icon={Lock} title={t("noAccess")} description={t("noAccessBody")} />
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {header}
      {mayRead && (
        <HousekeepingBanner
          list="evals"
          resourceTypes={SUITE_TYPES}
          onReview={() => setShown("review")}
        />
      )}
      <ListCard
        fill
        headerTour="evals-all"
        namedByPage
        title={t("title")}
        counted={reviewing || error || isLoading ? null : tEvals("runCount", { count: total })}
        empty={!reviewing && !isLoading && !isLoadingPermissions && !error && total === 0}
        controls={
          mayRead && (
            <Select
              value={reviewing ? "review" : "runs"}
              onValueChange={(v) => setShown(v as Shown)}
            >
              <SelectTrigger size="sm" className="w-36" aria-label={t("showLabel")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="runs">{t("showRunsOption")}</SelectItem>
                <SelectItem value="review">{t("showReview")}</SelectItem>
              </SelectContent>
            </Select>
          )
        }
      >
        {reviewing && !isLoadingPermissions ? (
          <SuitesReview agentNames={names} onShowRuns={() => setShown("runs")} />
        ) : isLoading || isLoadingPermissions ? (
          <LoadingState variant="skeleton-list" rows={4} />
        ) : error ? (
          <ErrorState
            description={getErrorMessage(error, tErrors)}
            cta={{ label: tc("retry"), onClick: () => void refetch() }}
          />
        ) : total === 0 ? (
          <ListCardEmpty
            icon={FlaskConical}
            title={t("empty.title")}
            description={t("empty.body")}
            cta={
              can(Perm.datasetsView)
                ? { label: t("empty.cta"), onClick: () => router.push(ROUTES.DATASETS) }
                : undefined
            }
          />
        ) : (
          <div className="flex min-h-0 flex-1 flex-col gap-4">
            <ul className="divide-border min-h-0 flex-1 divide-y overflow-auto">
              {runs.map((run) => (
                <EvalRunRow key={run.id} run={run} agentName={names.get(run.agent_id)} />
              ))}
            </ul>
            <Pager
              showSinglePage
              page={page}
              pageCount={Math.max(1, Math.ceil(total / PAGE))}
              matched={total}
              total={total}
              onPage={setPage}
              counted={tEvals("runCount", { count: total })}
            />
          </div>
        )}
      </ListCard>
    </div>
  );
}
