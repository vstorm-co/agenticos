"use client";

import { Broom } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Badge } from "@/components/ui";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";

const REASONS = [
  "output_unread",
  "paused_long",
  "fires_more_than_read",
  "same_answer",
  "archived_long",
  "never_published",
  "not_searched",
  "synced_more_than_searched",
  "syncs_change_nothing",
  "no_real_run",
  "not_loaded",
  "fork_unused",
  "not_called",
  "personal_not_called",
  "no_message",
  "deactivated_long",
  "unused",
  "never_used",
  "unreferenced",
  "schedule_unchanged",
  "no_run",
  "model_never_used",
  "expensive_model",
  "archived_bindings",
  "member_inactive",
] as const;

type Reason = (typeof REASONS)[number];

function knownReason(finding: Pick<HousekeepingFinding, "reason_key">): Reason | null {
  return (REASONS as readonly string[]).includes(finding.reason_key)
    ? (finding.reason_key as Reason)
    : null;
}

function count(value: unknown): number {
  return typeof value === "number" ? value : 0;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** Where the costly-model suggestion's cheaper model comes from, as the copy selects on. */
function modelSource(params: HousekeepingFinding["params"]): string {
  if (typeof params.cheaper_model === "string") return "add";
  if (params.same_provider === true) return "own";
  if (params.same_provider === false) return "elsewhere";
  return "unknown";
}

/** The schedules the sync form offers, as the copy names them. */
const SCHEDULES: Record<number, string> = {
  60: "hourly",
  360: "sixHours",
  1440: "daily",
  10080: "weekly",
};

/** A sync schedule in minutes as the word the copy selects on. */
export function scheduleName(minutes: unknown): string {
  return (typeof minutes === "number" && SCHEDULES[minutes]) || "other";
}

/** Words a suggestion's reason, from its key and its own figures. */
export function useReasonLabel(): (
  finding: Pick<HousekeepingFinding, "reason_key" | "params">,
) => string {
  const t = useTranslations("housekeeping.reasons");
  return (finding) => {
    const reason = knownReason(finding);
    return reason === null
      ? t("other")
      : t(reason, {
          days: count(finding.params.days),
          runs: count(finding.params.runs),
          changed: count(finding.params.changed),
          count: count(finding.params.count),
        });
  };
}

/** Why a resource is suggested for review, in a few words. */
export function FindingBadge({ finding }: { finding: HousekeepingFinding }) {
  const label = useReasonLabel()(finding);
  return (
    <Badge
      variant="outline"
      className="border-warning/40 bg-warning/5 max-w-full min-w-0 gap-1"
      title={label}
    >
      <Broom aria-hidden className="h-3 w-3 shrink-0" />
      <span className="truncate">{label}</span>
    </Badge>
  );
}

/**
 * A card header's line for its suggestion, under the line saying who may use the
 * resource: a long reason shortens itself here and never pushes that line aside.
 */
export function FindingSlot({ finding }: { finding: HousekeepingFinding }) {
  return (
    <div className="flex h-5 min-w-0 items-center">
      <FindingBadge finding={finding} />
    </div>
  );
}

/**
 * The evidence behind a suggestion, in one sentence from its own figures: "Ran 120
 * times in 30 days; its results are read about every 10 days." Nothing for a reason
 * this console does not know yet.
 */
export function FindingEvidence({
  finding,
  className,
}: {
  finding: Pick<HousekeepingFinding, "reason_key" | "params">;
  className?: string;
}) {
  const t = useTranslations("housekeeping.details");
  const money = useMoney();
  const locale = useLocale();
  const reason = knownReason(finding);
  if (reason === null) return null;
  const { params } = finding;
  // "none" selects the copy without an amount, for a reader who may not see spending.
  const amount = (value: unknown) =>
    typeof value === "string" ? money.format(value, locale) : "none";
  return (
    <span className={className}>
      {t(reason, {
        days: count(params.days),
        runs: count(params.runs),
        fires: count(params.fires),
        readEvery: count(params.read_every_days),
        syncs: count(params.syncs),
        searchDays: count(params.search_days),
        unchanged: count(params.unchanged),
        avoided: count(params.syncs_avoided),
        proposed: scheduleName(params.proposed_schedule_minutes),
        checks: count(params.checks_per_day),
        alerts: count(params.outage_alerts),
        changed: count(params.changed),
        count: count(params.count),
        owned: count(params.owned),
        profile: text(params.profile),
        cheaper: text(params.cheaper_profile),
        source: modelSource(params),
        perRun: amount(params.per_run_usd),
        cheaperPerRun: amount(params.cheaper_per_run_usd),
      })}
    </span>
  );
}

/** The evidence behind a suggestion and what acting on it would save, for the review menu. */
export function FindingDetail({
  finding,
  wide = false,
}: {
  finding: HousekeepingFinding;
  /** Fill the container, for a notice with room, rather than the review menu's narrow column. */
  wide?: boolean;
}) {
  const tHousekeeping = useTranslations("housekeeping");
  const money = useMoney();
  const locale = useLocale();
  const reason = knownReason(finding);
  return (
    <span
      className={cn("flex flex-col gap-0.5 font-normal", wide ? "text-sm" : "max-w-72 text-xs")}
    >
      <FindingEvidence finding={finding} />
      {finding.estimated_monthly_usd !== null && (
        <span className="text-muted-foreground">
          {tHousekeeping(
            reason === "output_unread" || reason === "not_searched" ? "spends" : "saving",
            {
              amount: money.format(finding.estimated_monthly_usd, locale),
            },
          )}
        </span>
      )}
    </span>
  );
}
