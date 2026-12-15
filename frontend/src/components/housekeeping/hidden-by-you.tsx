"use client";

import { EyeOff } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui";
import { useHiddenByYou, useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingResourceType } from "@/lib/housekeeping-api";
import { formatDate } from "@/lib/utils";
import { FindingBadge } from "./finding-badge";
import { HousekeepingNotice, HousekeepingNoticeRow } from "./housekeeping-notice";

/** The value of every list's Hidden by you view, in its URL and in its To review control. */
export const HIDDEN = "hidden";

/**
 * What the caller hid from a list's suggestions: each snoozed suggestion with the day
 * it returns and Remind me now, then each resource they chose never to be reminded
 * about, with Undo. Theirs alone; nobody else's view changes.
 */
export function HiddenByYou({
  resourceTypes,
}: {
  resourceTypes: readonly HousekeepingResourceType[];
}) {
  const t = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const locale = useLocale();
  const { snoozed, muted, isLoading, error, refetch } = useHiddenByYou(resourceTypes);
  const { unsnooze, unmute } = useHousekeepingDecisions();

  async function remind(remembering: Promise<void>) {
    try {
      await remembering;
      toast.success(t("unmuted"));
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }

  if (isLoading) return <LoadingState variant="skeleton-list" rows={3} />;
  if (error)
    return (
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{ label: tc("retry"), onClick: refetch }}
      />
    );
  if (snoozed.length === 0 && muted.length === 0)
    return <EmptyState icon={EyeOff} title={t("hidden.empty")} />;
  return (
    <HousekeepingNotice
      role="region"
      aria-label={t("filter.hidden")}
      tone="neutral"
      icon={EyeOff}
      title={t("filter.hidden")}
    >
      <div className="mt-2 space-y-3">
        {snoozed.map((finding) => (
          <HousekeepingNoticeRow
            key={finding.id}
            actions={
              <Button
                variant="outline"
                size="sm"
                onClick={() => void remind(unsnooze.mutateAsync(finding.id))}
              >
                {t("hidden.remindNow")}
              </Button>
            }
          >
            <span className="font-medium [overflow-wrap:anywhere]">{finding.resource_name}</span>
            <FindingBadge finding={finding} />
            <span className="text-muted-foreground text-xs">
              {t("hidden.until", { date: formatDate(finding.snoozed_until, locale) })}
            </span>
          </HousekeepingNoticeRow>
        ))}
        {muted.map((mute) => (
          <HousekeepingNoticeRow
            key={`${mute.resource_type}:${mute.resource_id}`}
            actions={
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  void remind(
                    unmute.mutateAsync({
                      resourceType: mute.resource_type,
                      resourceId: mute.resource_id,
                    }),
                  )
                }
              >
                {t("usage.unmute")}
              </Button>
            }
          >
            <span className="font-medium [overflow-wrap:anywhere]">{mute.resource_name}</span>
            <span className="text-muted-foreground text-xs">{t("usage.muted")}</span>
          </HousekeepingNoticeRow>
        ))}
      </div>
    </HousekeepingNotice>
  );
}
