"use client";

import Link from "next/link";
import { ListChecks } from "lucide-react";
import { useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import { ListCardEmpty } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { ROUTES } from "@/lib/constants";
import { SuiteReview } from "./suite-review";

export const SUITE_TYPES = ["eval_suite"] as const;

/** The suggestions about suites that name their agent, each with it. */
export function suitesToReview(
  findings: readonly HousekeepingFinding[],
): { finding: HousekeepingFinding; agentId: string }[] {
  return findings.flatMap((finding) =>
    typeof finding.params.agent_id === "string"
      ? [{ finding, agentId: finding.params.agent_id }]
      : [],
  );
}

/**
 * The scheduled eval suites housekeeping suggests running on change only, read
 * from the suggestions themselves, each linked to its agent's Evals tab.
 */
export function SuitesReview({
  agentNames,
  onShowRuns,
}: {
  agentNames: ReadonlyMap<string, string>;
  onShowRuns: () => void;
}) {
  const t = useTranslations("evals.all");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const suggestions = useHousekeepingFindings(SUITE_TYPES);

  if (suggestions.isLoading) return <LoadingState variant="skeleton-list" rows={4} />;
  if (suggestions.error) {
    return (
      <ErrorState
        description={getErrorMessage(suggestions.error, tErrors)}
        cta={{ label: tc("retry"), onClick: suggestions.refetch }}
      />
    );
  }
  const listed = suitesToReview(suggestions.findings);
  if (listed.length === 0) {
    return (
      <ListCardEmpty
        icon={ListChecks}
        title={t("nothingToReview")}
        description={t("nothingToReviewDescription")}
        cta={{ label: t("showRuns"), onClick: onShowRuns }}
      />
    );
  }

  return (
    <ul className="divide-border min-h-0 flex-1 divide-y overflow-auto">
      {listed.map(({ finding, agentId }) => {
        const agentName = agentNames.get(agentId);
        return (
          <li
            key={finding.id}
            className="flex flex-wrap items-center justify-between gap-2 px-4 py-2"
          >
            <span className="flex min-w-0 flex-col">
              <Link
                href={`${ROUTES.AGENT_DETAIL(agentId)}?tab=evals`}
                className="truncate text-sm font-medium hover:underline"
              >
                {finding.resource_name}
              </Link>
              {agentName && (
                <span className="text-muted-foreground truncate text-xs">{agentName}</span>
              )}
            </span>
            <SuiteReview agentId={agentId} finding={finding} />
          </li>
        );
      })}
    </ul>
  );
}
