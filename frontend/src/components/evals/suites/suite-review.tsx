"use client";

import { useTranslations } from "next-intl";

import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { useSuiteReview } from "@/hooks/use-eval-suites";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";

/**
 * Why housekeeping suggests a scheduled suite, and what to do about it: run it
 * only when something it checks changes, or pause it.
 */
export function SuiteReview({
  agentId,
  finding,
}: {
  agentId: string;
  finding: HousekeepingFinding;
}) {
  const t = useTranslations("housekeeping.actions");
  const { runOnChange, pause } = useSuiteReview();
  const target = { agentId, suiteId: finding.resource_id };
  const actions: FindingAction[] = [
    {
      key: "onChangeOnly",
      label: t("runOnChangeOnly"),
      onSelect: () => runOnChange.mutate(target),
    },
    { key: "pause", label: t("pause"), onSelect: () => pause.mutate(target) },
  ];
  return (
    <div className="flex flex-wrap items-center gap-2">
      <FindingBadge finding={finding} />
      <FindingActions finding={finding} actions={actions} />
    </div>
  );
}
