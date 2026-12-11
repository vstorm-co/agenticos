"use client";

import { Broom, CalendarClock } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { SEGMENTED_CLASS, segment } from "@/components/dashboard/segmented";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { useAllFindings, useComingUp } from "@/hooks/use-housekeeping-findings";
import { useUrlState } from "@/hooks/use-url-state";
import { formatDate } from "@/lib/utils";
import { HousekeepingNotice } from "../housekeeping-notice";
import { GroupCard } from "./group-card";
import { GROUP_BYS, groupFindings, parseGroupBy } from "./sections";

/**
 * The To review tab: what falls due this week above the list, then every open
 * suggestion the caller may act on in cards, by type unless `?group=` asks for owner
 * or rule. A suggestion they snoozed is under Hidden and kept instead.
 */
export function ReviewTab({
  moneyVisible,
  onSeeComingUp,
}: {
  moneyVisible: boolean;
  onSeeComingUp: () => void;
}) {
  const t = useTranslations("housekeeping.page.review");
  const tc = useTranslations("common");
  const findings = useAllFindings();
  const [groupParam, setGroup] = useUrlState("group");
  const by = parseGroupBy(groupParam);

  if (findings.isLoading) return <LoadingState variant="skeleton-list" rows={4} />;
  if (findings.error)
    return (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void findings.refetch() }}
      />
    );
  const open = (findings.data ?? []).filter((finding) => finding.snoozed_until === null);
  if (open.length === 0)
    return <EmptyState icon={Broom} title={t("empty")} description={t("emptyHint")} />;
  return (
    <div className="flex flex-col gap-4">
      <ComingUpStrip onSee={onSeeComingUp} />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted-foreground" id="housekeeping-group-by">
          {t("groupBy")}
        </span>
        <div className={SEGMENTED_CLASS} role="group" aria-labelledby="housekeeping-group-by">
          {GROUP_BYS.map((option) => (
            <button
              key={option}
              type="button"
              aria-pressed={by === option}
              className={segment(by === option)}
              onClick={() => setGroup(option === "type" ? null : option)}
            >
              {t(`group.${option}`)}
            </button>
          ))}
        </div>
      </div>
      {groupFindings(open, by).map((group) => (
        <GroupCard key={`${by}:${group.key}`} group={group} moneyVisible={moneyVisible} />
      ))}
    </div>
  );
}

/** This week's planned pauses and revocations, by name; nothing when none falls due. */
function ComingUpStrip({ onSee }: { onSee: () => void }) {
  const t = useTranslations("housekeeping.page.review");
  const locale = useLocale();
  const { thisWeek } = useComingUp();
  if (thisWeek.length === 0) return null;
  const names = thisWeek.map((action) =>
    t(action.kind === "revoke" ? "revokes" : "pauses", {
      name: action.resource_name || t("unnamed"),
      date: formatDate(action.due_at, locale),
    }),
  );
  return (
    <HousekeepingNotice
      icon={CalendarClock}
      title={t("comingUp", { count: thisWeek.length })}
      actions={
        <button type="button" className="text-primary text-sm underline" onClick={onSee}>
          {t("seeComingUp")}
        </button>
      }
    >
      {names.join(" · ")}
    </HousekeepingNotice>
  );
}
