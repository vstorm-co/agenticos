"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import {
  Pager,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { usePermissions } from "@/hooks";
import { HISTORY_PAGE_SIZE, useHousekeepingHistory } from "@/hooks/use-housekeeping-findings";
import { useMembers } from "@/hooks/use-members";
import { useTenantId } from "@/hooks/use-organizations";
import {
  ANY_HISTORY,
  type HousekeepingHistoryFilters,
  type HousekeepingHistoryItem,
  type HousekeepingParam,
  type HousekeepingResourceType,
  type HousekeepingSettingChange,
} from "@/lib/housekeeping-api";
import { type ScheduleCadence, scheduleText } from "@/lib/trigger-format";
import { timeAgo } from "@/lib/utils";
import { cadenceLabel } from "@/lib/watch-cadence";
import { useAuthStore } from "@/stores/auth-store";
import { Perm } from "@/types/permissions";
import { ARCHIVE_STOP_ORDER } from "@/components/agents/archive-impact";
import { useReasonLabel } from "./finding-badge";

const KEEP_REASONS = ["seasonal", "used_outside_platform", "other"];
const CALL_OFF_REASONS = ["kept", "paused", "policy_off", "used", "gone", "waiting"];
const WITHDRAWN_REASONS = ["kept", "used", "policy_off", "later"];
const TYPES: readonly HousekeepingResourceType[] = [
  "agent",
  "workflow",
  "routine",
  "watch",
  "knowledge_base",
  "skill",
  "skill_fork",
  "mcp_connection",
  "channel_bot",
  "api_key",
  "secret",
  "eval_suite",
  "model_profile",
];
const ANY = "any";

/**
 * What was decided and done about housekeeping, newest first, a page at a time, narrowed
 * to one type of resource and, for whoever reads all of it, to one person. Whoever manages
 * the organization's settings reads all of it unless `own` asks for their part; anyone
 * else reads what they did, and what the policy did on its own to their keys, routines
 * and knowledge bases.
 */
export function HousekeepingHistoryList({ own = false }: { own?: boolean }) {
  const t = useTranslations("teams.housekeeping.history");
  const tc = useTranslations("common");
  const { can } = usePermissions();
  const [page, setPage] = useState(0);
  const [filters, setFilters] = useState<HousekeepingHistoryFilters>(ANY_HISTORY);
  const history = useHousekeepingHistory(page, HISTORY_PAGE_SIZE, own, filters);
  const total = history.data?.total ?? 0;
  const narrow = (next: Partial<HousekeepingHistoryFilters>) => {
    setFilters({ ...filters, ...next });
    setPage(0);
  };

  let body;
  if (history.isLoading) body = <LoadingState variant="pending" />;
  else if (history.error || !history.data)
    body = (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void history.refetch() }}
      />
    );
  else if (history.data.items.length === 0)
    body = <p className="text-muted-foreground text-sm">{t("none")}</p>;
  else
    body = (
      <>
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
      </>
    );
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Select
          value={filters.type ?? ANY}
          onValueChange={(value) =>
            narrow({ type: value === ANY ? null : (value as HousekeepingResourceType) })
          }
        >
          <SelectTrigger className="w-48 max-w-full" aria-label={t("filterType")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ANY}>{t("anyType")}</SelectItem>
            {TYPES.map((type) => (
              <SelectItem key={type} value={type}>
                {t(`types.${type}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {can(Perm.orgSettings) && !own && (
          <PersonFilter actor={filters.actor} onChange={(actor) => narrow({ actor })} />
        )}
      </div>
      {body}
    </div>
  );
}

/** Who did it, among the organization's members, for whoever reads everyone's history. */
function PersonFilter({
  actor,
  onChange,
}: {
  actor: string | null;
  onChange: (actor: string | null) => void;
}) {
  const t = useTranslations("teams.housekeeping.history");
  const { members } = useMembers(useTenantId() ?? "");
  return (
    <Select value={actor ?? ANY} onValueChange={(value) => onChange(value === ANY ? null : value)}>
      <SelectTrigger className="w-56 max-w-full" aria-label={t("filterPerson")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ANY}>{t("anyone")}</SelectItem>
        {members.map((member) => (
          <SelectItem key={member.user_id} value={member.user_id}>
            {member.full_name ?? member.email}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function HistoryRow({ item }: { item: HousekeepingHistoryItem }) {
  const t = useTranslations("teams.housekeeping.history");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const me = useAuthStore((state) => state.user?.id);
  const why = useWhy()(item);
  const change = useChange()(item);
  const settings = useSettings()(item.settings);
  const stopped = useStopped()(item.stopped);
  const type = item.resource_type && t(`types.${item.resource_type}`);
  const via = item.via && t(`via.${item.via.kind}`, { label: item.via.label ?? "none" });
  const due =
    item.due_at &&
    t("dueOn", {
      date: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(item.due_at)),
    });
  const until =
    item.until &&
    t("until", {
      date: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(item.until)),
    });
  const again =
    item.suggested_again_at &&
    t("suggestedAgain", {
      date: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(
        new Date(item.suggested_again_at),
      ),
    });
  const who =
    item.actor_user_id === null
      ? t(item.system ? "bySystem" : "byPolicy")
      : item.actor_user_id === me
        ? t("byYou")
        : item.actor_name
          ? t("by", { name: item.actor_name })
          : t("byFormer");
  return (
    <li className="flex flex-col gap-0.5 px-3 py-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-medium">{settings.title ?? t(`kinds.${item.kind}`)}</span>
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
        {via && <span>{via}</span>}
        {change && <span>{change}</span>}
        {stopped && <span>{stopped}</span>}
        {due && <span>{due}</span>}
        {until && <span>{until}</span>}
        {again && <span>{again}</span>}
        {settings.lines.map((line) => (
          <span key={line}>{line}</span>
        ))}
        {why && <span>{item.kind === "resolved" ? t("resolvedWhy", { why }) : why}</span>}
      </div>
    </li>
  );
}

/** What an agent's archive switched off with it, e.g. "Also stopped 3 routines and 1 watch". */
function useStopped(): (stopped: Record<string, number>) => string | null {
  const t = useTranslations("teams.housekeeping.history");
  const tKinds = useTranslations("agents.archiveImpact");
  const locale = useLocale();
  return (stopped) => {
    const parts = ARCHIVE_STOP_ORDER.flatMap((kind) => {
      const count = stopped[kind] ?? 0;
      return count > 0 ? [tKinds(kind, { count })] : [];
    });
    return parts.length === 0
      ? null
      : t("alsoStopped", { list: new Intl.ListFormat(locale).format(parts) });
  };
}

/** A settings change in words: the master switch as its title, every other value moved. */
function useSettings(): (changes: HousekeepingSettingChange[]) => {
  title: string | null;
  lines: string[];
} {
  const t = useTranslations("teams.housekeeping.history");
  const tRules = useTranslations("teams.housekeeping.rules");
  return (changes) => {
    const master = changes.find(({ setting }) => setting === "enabled");
    return {
      title: master ? t(master.after ? "switchedOn" : "switchedOff") : null,
      lines: changes
        .filter((change) => change !== master)
        .map(({ setting, value, before, after }) =>
          value === "days"
            ? t("setting.days", {
                rule: tRules(setting),
                before: Number(before),
                after: Number(after),
              })
            : t("setting.switch", {
                rule: tRules(setting),
                before: String(before),
                after: String(after),
              }),
        ),
    };
  };
}

const CHANGES = ["paused", "resumed", "published", "deployed"];

/** What a person changed that settled a suggestion, from the value before to the value after. */
function useChange(): (item: HousekeepingHistoryItem) => string | null {
  const t = useTranslations("teams.housekeeping.history.change");
  const tCadence = useTranslations("watches.cadence");
  const tTriggers = useTranslations("triggers");
  const minutes = (value: HousekeepingParam) =>
    typeof value === "number" && value > 0 ? cadenceLabel(value, tCadence) : t("byHand");
  const schedule = (value: HousekeepingParam) => {
    const cadence = asCadence(value);
    return cadence === null ? t("unknown") : scheduleText(cadence, tTriggers);
  };
  const named = (value: HousekeepingParam) => (typeof value === "string" ? value : t("unknown"));
  return ({ kind, change, before, after }) => {
    if (kind !== "resolved" || change === null) return null;
    if (change === "model") return t("model", { before: named(before), after: named(after) });
    if (change === "sync_schedule")
      return t("syncSchedule", { before: minutes(before), after: minutes(after) });
    if (change === "schedule")
      return t("schedule", { before: schedule(before), after: schedule(after) });
    if (change === "source_removed") return t("sourceRemoved", { name: named(before) });
    return CHANGES.includes(change) ? t(change) : t("other");
  };
}

/** A routine's schedule as its History entry recorded it; null when it is not one. */
function asCadence(value: HousekeepingParam): ScheduleCadence | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const kind = value.schedule_kind;
  if (kind !== "interval" && kind !== "cron") return null;
  return {
    schedule_kind: kind,
    interval_seconds: typeof value.interval_seconds === "number" ? value.interval_seconds : null,
    cron_expression: typeof value.cron_expression === "string" ? value.cron_expression : null,
    time_zone: typeof value.time_zone === "string" ? value.time_zone : null,
  };
}

/** Why it happened, in the words the rest of housekeeping uses for it; null when unsaid. */
function useWhy(): (item: HousekeepingHistoryItem) => string | null {
  const t = useTranslations("teams.housekeeping.history");
  const tKeep = useTranslations("housekeeping.keep");
  const tReasons = useTranslations("housekeeping.reasons");
  const reasonLabel = useReasonLabel();
  const locale = useLocale();
  return (item) => {
    const { kind, reason, days } = item;
    if (kind === "kept" || kind === "keep_withdrawn" || kind === "keep_expired")
      return reason && KEEP_REASONS.includes(reason) ? tKeep(`reasons.${reason}`) : null;
    if (kind === "pause_called_off")
      return reason && CALL_OFF_REASONS.includes(reason) ? t(`calledOff.${reason}`) : null;
    if (kind === "pause_failed" || kind === "revoke_failed") return t("retrying");
    if (kind === "revocation_withdrawn")
      return reason && WITHDRAWN_REASONS.includes(reason)
        ? t(`revocationWithdrawn.${reason}`)
        : null;
    if (
      kind === "paused_by_policy" ||
      kind === "revoked_by_policy" ||
      kind === "pause_planned" ||
      kind === "revocation_planned"
    )
      return days === null ? null : tReasons("unused", { days });
    if (kind === "settings_updated" || reason === null) return null;
    if (reason === "paused_by_housekeeping") return t("pausedByHousekeeping");
    if (reason === "pause_planned")
      return t("pausePlannedFor", {
        date: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(
          new Date(String(item.params.due_at)),
        ),
      });
    return reasonLabel({ reason_key: reason, params: item.params });
  };
}
