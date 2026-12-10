"use client";

import { useState } from "react";
import { History } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useReasonLabel } from "@/components/housekeeping";
import { SectionCard } from "@/components/settings/settings-section";
import { ErrorState, LoadingState } from "@/components/states";
import { Pager } from "@/components/ui";
import { usePermissions } from "@/hooks";
import { HISTORY_PAGE_SIZE, useHousekeepingHistory } from "@/hooks/use-housekeeping-findings";
import type { HousekeepingHistoryItem } from "@/lib/housekeeping-api";
import { timeAgo } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { Perm } from "@/types/permissions";

const KEEP_REASONS = ["seasonal", "used_outside_platform", "other"];
const CALL_OFF_REASONS = ["kept", "paused", "policy_off"];

/**
 * What was decided and done about housekeeping, newest first. Whoever manages the
 * organization's settings reads all of it; anyone else reads what they did, and
 * what the policy did on its own to their keys, routines and knowledge bases.
 */
export function HousekeepingHistory() {
  const t = useTranslations("teams.housekeeping.history");
  const { can } = usePermissions();
  return (
    <SectionCard
      icon={History}
      tour="org-housekeeping-history"
      title={t("title")}
      description={t(can(Perm.orgSettings) ? "description" : "descriptionOwn")}
    >
      <HousekeepingHistoryList />
    </SectionCard>
  );
}

/** The history's entries a page at a time; `own` lists the reader's part whoever they are. */
export function HousekeepingHistoryList({ own = false }: { own?: boolean }) {
  const t = useTranslations("teams.housekeeping.history");
  const tc = useTranslations("common");
  const [page, setPage] = useState(0);
  const history = useHousekeepingHistory(page, HISTORY_PAGE_SIZE, own);
  const total = history.data?.total ?? 0;

  if (history.isLoading) return <LoadingState variant="pending" />;
  if (history.error || !history.data)
    return (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void history.refetch() }}
      />
    );
  if (history.data.items.length === 0)
    return <p className="text-muted-foreground text-sm">{t("none")}</p>;
  return (
    <div className="space-y-3">
      <ul className="divide-border divide-y rounded-lg border text-sm">
        {history.data.items.map((item) => (
          <HistoryRow key={item.id} item={item} />
        ))}
      </ul>
      <Pager
        page={page}
        pageCount={Math.max(1, Math.ceil(total / HISTORY_PAGE_SIZE))}
        matched={total}
        total={total}
        onPage={setPage}
        counted={t("count", { count: total })}
        isLoading={history.isFetching}
      />
    </div>
  );
}

function HistoryRow({ item }: { item: HousekeepingHistoryItem }) {
  const t = useTranslations("teams.housekeeping.history");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const me = useAuthStore((state) => state.user?.id);
  const why = useWhy()(item);
  const type = item.resource_type && t(`types.${item.resource_type}`);
  const who =
    item.actor_user_id === null
      ? t("byPolicy")
      : item.actor_user_id === me
        ? t("byYou")
        : item.actor_name
          ? t("by", { name: item.actor_name })
          : t("byFormer");
  return (
    <li className="flex flex-col gap-0.5 px-3 py-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-medium">{t(`kinds.${item.kind}`)}</span>
        {item.resource_name ? (
          <>
            <span className="min-w-0 wrap-anywhere">{item.resource_name}</span>
            <span className="text-muted-foreground text-xs">{type}</span>
          </>
        ) : (
          type && <span>{type}</span>
        )}
        <span className="text-muted-foreground ml-auto text-xs">
          {timeAgo(item.at, tTime, locale)}
        </span>
      </div>
      <div className="text-muted-foreground flex flex-wrap gap-x-2 text-xs">
        <span>{who}</span>
        {why && <span>{why}</span>}
      </div>
    </li>
  );
}

/** Why it happened, in the words the rest of housekeeping uses for it; null when unsaid. */
function useWhy(): (item: HousekeepingHistoryItem) => string | null {
  const t = useTranslations("teams.housekeeping.history");
  const tKeep = useTranslations("housekeeping.keep");
  const tReasons = useTranslations("housekeeping.reasons");
  const reasonLabel = useReasonLabel();
  return (item) => {
    const { kind, reason, days } = item;
    if (kind === "kept" || kind === "keep_withdrawn")
      return reason && KEEP_REASONS.includes(reason) ? tKeep(`reasons.${reason}`) : null;
    if (kind === "pause_called_off")
      return reason && CALL_OFF_REASONS.includes(reason) ? t(`calledOff.${reason}`) : null;
    if (kind === "paused_by_policy" || kind === "revoked_by_policy")
      return days === null ? null : tReasons("unused", { days });
    if (kind === "settings_updated" || reason === null) return null;
    return reasonLabel({ reason_key: reason, params: item.params });
  };
}
