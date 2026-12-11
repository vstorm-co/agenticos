"use client";

import { useTranslations } from "next-intl";

import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { useSuiteReview } from "@/hooks/use-eval-suites";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";

/**
 * What a scheduled suite's Review menu offers: run it only when something it
 * checks changes, or pause it.
 */
export function useSuiteReviewActions(agentId: string) {
  const t = useTranslations("housekeeping.actions");
  const { runOnChange, pause } = useSuiteReview();
  return (finding: HousekeepingFinding): FindingAction[] => {
    const target = { agentId, suiteId: finding.resource_id };
    return [
      {
        key: "onChangeOnly",
        label: t("runOnChangeOnly"),
        onSelect: () => runOnChange.mutate(target),
      },
      { key: "pause", label: t("pause"), onSelect: () => pause.mutate(target) },
    ];
  };
}

/** Why housekeeping suggests a scheduled suite, with its Review menu. */
export function SuiteReview({
  agentId,
  finding,
}: {
  agentId: string;
  finding: HousekeepingFinding;
}) {
  const actions = useSuiteReviewActions(agentId);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <FindingBadge finding={finding} />
      <FindingActions finding={finding} actions={actions(finding)} />
    </div>
  );
}
