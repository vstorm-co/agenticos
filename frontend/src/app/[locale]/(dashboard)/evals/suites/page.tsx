"use client";

import { Lock } from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { SUITE_TYPES, SuitesReview, suitesToReview } from "@/components/evals/suites/suites-review";
import { REVIEW, ReviewFilter } from "@/components/housekeeping";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { ListCard } from "@/components/ui";
import { useAgents, usePermissions } from "@/hooks";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingResourceType } from "@/lib/housekeeping-api";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

const NO_TYPES: readonly HousekeepingResourceType[] = [];

/**
 * The scheduled eval suites housekeeping suggests running on change only, across
 * agents: where the Eval runs page's banner and To review lead, so that page keeps
 * listing runs. Each suite opens on its agent's Evals tab.
 */
export default function EvalSuitesToReviewPage() {
  const t = useTranslations("evals.all");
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
  const mayRead = can(Perm.runsView);
  const suggestions = useHousekeepingFindings(mayRead ? SUITE_TYPES : NO_TYPES);
  const { agents } = useAgents({ enabled: can(Perm.agentsView) });
  const names = new Map(agents.map((agent) => [agent.id, agent.name]));
  const showRuns = () => router.push(ROUTES.EVALS);

  const header = (
    <PageHeader
      title={t("suitesTitle")}
      description={t("suitesDescription")}
      breadcrumbs={[
        { label: tNav("dashboard"), href: ROUTES.DASHBOARD },
        { label: t("title"), href: ROUTES.EVALS },
        { label: t("suitesTitle") },
      ]}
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
      <ListCard
        fill
        headerTour="evals-suites"
        namedByPage
        title={t("suitesTitle")}
        counted={
          suggestions.error
            ? undefined
            : isLoadingPermissions || suggestions.isLoading
              ? null
              : t("suiteCount", { count: suitesToReview(suggestions.findings).length })
        }
        controls={
          <ReviewFilter
            value={REVIEW}
            onValueChange={(v) => v !== REVIEW && showRuns()}
            options={[{ value: "runs", label: t("showRunsOption") }]}
            resourceTypes={SUITE_TYPES}
            aria-label={t("showLabel")}
          />
        }
      >
        {isLoadingPermissions ? (
          <LoadingState variant="skeleton-list" rows={4} />
        ) : (
          <SuitesReview agentNames={names} onShowRuns={showRuns} />
        )}
      </ListCard>
    </div>
  );
}
